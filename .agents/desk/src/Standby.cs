namespace Shiba;
internal sealed partial class Engine {
    TaskCompletionSource<string>? pendingInput;
    internal Action<Job,bool>? StandbyChanged;
    internal string StandbyNotice{get;private set;}="";
    string lastVisibleQuestion="";
    internal bool WaitingForHtml{get;private set;}
    internal bool WaitingFor(Job j)=>owner==j&&pendingInput!=null;
    internal bool Wake(Job j,string message){
        if(!WaitingFor(j)||string.IsNullOrWhiteSpace(message)||Job.Read(j.Dir)!=j)return false;
        return pendingInput!.TrySetResult(message);
    }
    static string Marker(string value)=>value.Trim().Trim('「','」','。','！','!', '.', '“','”','"',' ','*','`');
    internal static bool ScopeAccepted(string value)=>System.Text.RegularExpressions.Regex.IsMatch(Marker(value),
        @"^(?:我)?(?:已(?:阅读并|通读并)?确认|已理解|明白)(?:调度规则|调度职责|基座职责)?(?:[，,。]\s*(?:可以开始(?:调度)?|会遵守岗位分工|将按规则调度))?$");
    internal static bool Ready(string value,string phase=""){
        string s=value.TrimEnd();
        int line=s.LastIndexOf('\n')+1;
        string last=s[line..].Trim();
        if(Marker(last).Equals("READY",StringComparison.OrdinalIgnoreCase))return true;
        // Only a stand-alone final declaration starts the existing verifier.
        // Partial progress, quoted dialogue and other roles' approvals never do.
        last=last.Trim('。','！','!','.', ' ','*');
        if(s.Contains("USER_ACTION")||s.Contains("BLOCKED")||line>0&&Decision(s[..line]).Code!="")return false;
        return phase switch{
            "READ"=>last is "人物稿已完成" or "人物稿已提交" or "人物稿已交稿" or "已交稿",
            "DESIGN"=>last is "校样已通过" or "附页核对通过" or "校样核对通过" or "日文附页已通过",
            "LOCALIZE"=>last is "本书已验收" or "本书验收通过" or "主编验收通过" or "已验收交稿",
            _=>false};
    }
    internal static (string Code,string Message) Decision(string raw)=>Decision(raw,out _);
    internal static (string Code,string Message) Decision(string raw,out bool question){
        question=false;
        string s=raw.Trim();
        if(s.StartsWith("```")&&s.EndsWith("```")&&s.IndexOf('\n') is int i&&i>=0&&i<s.Length-3)
            s=s[(i+1)..^3].Trim();
        if(s.StartsWith("{")){
            try{
                using var doc=JsonDocument.Parse(s);
                var root=doc.RootElement;
                foreach(var tag in new[]{"USER_ACTION","BLOCKED"}){
                    var val=root.Get(tag);
                    if(val.ValueKind==JsonValueKind.Undefined&&root.S("status")!=tag)continue;
                    var text=val.ValueKind==JsonValueKind.String?val.GetString()!:val.S("question");
                    if(text=="")text=val.S("message");
                    if(text=="")text=root.S("question");
                    if(text=="")text=root.S("message");
                    question=text!=""&&(tag=="USER_ACTION"||val.S("question")!=""||root.S("question")!="");
                    return (tag,Fields.Brief(text,10000));
                }
            }catch(JsonException){}
            return ("","");
        }
        int line=s.LastIndexOf('\n')+1;
        string last=Marker(s[line..]);
        foreach(var tag in new[]{"USER_ACTION","BLOCKED"}){
            if(last.Equals(tag,StringComparison.OrdinalIgnoreCase))return(tag,Fields.Brief(s[..line],10000));
            if(s.StartsWith(tag+"：")||s.StartsWith(tag+":")||s.StartsWith(tag+"\n"))
                return(tag,Fields.Brief(s[(tag.Length+1)..],10000));
        }
        // An isolated question mark may be dialogue or a progress note. Native
        // questions are explicit. Retain a fallback for conversational choices.
        if((s.EndsWith('？')||s.EndsWith('?'))&&System.Text.RegularExpressions.Regex.IsMatch(s,
            @"(?:请(?:你|您)?(?:选|确认|决定|告诉|指定|回复|提供|补充|看|打开)|(?:你|您)(?:想|希望|要|选|觉得|同意| prefer)|是否同意|还是|可以吗|能否|which (?:one|option)|would you|do you prefer)"))
            return ("USER_ACTION",Fields.Brief(s,10000));
        return ("","");
    }
    static string VisibleMessage(string raw,bool design){
        var decision=Decision(raw);
        if(decision.Code!="")return decision.Message;
        return design&&raw.TrimStart().StartsWith("{")?"已提交日文版式和插页清单，等待本地检查。":raw;
    }
    internal bool WaitingForAnswer{get;private set;}
    internal sealed record Question(string Text,string Key,long Written,bool Optional){
        internal bool ForChief=>Optional&&Text!="";
    }
    static string AnswerMarker(Job j)=>Combine(j.Dir,".desk-answered-"+j.Phase);
    static bool QuestionStage(Job j){
        if(j.AtEnd||j.Phase is not ("READ" or "DESIGN" or "SPLIT" or "LOCALIZE" or "MERGE"))return false;
        for(string? part=j.Stage;part!=GetDirectoryName(j.Dir);part=GetDirectoryName(part!))
            if(part==null||!Desk.Regular(part,true,true))return false;
        return Desk.Regular(Combine(j.Dir,"status.json"),false)&&Job.Read(j.Dir)==j;
    }
    static string QuestionText(string raw,out bool direct){
        direct=false;
        string s=raw.Trim();
        if(s==""||s.Contains('\0'))return "";
        var decision=Decision(s,out direct);
        if(decision.Code=="USER_ACTION"&&decision.Message!="")direct=true;
        if(decision.Code!="")s=decision.Message;
        return Fields.Brief(s,32000);
    }
    // Old workbenches left upload requests in 待确认.txt. They are not decisions
    // about the manuscript. Preserve the file and any reply, but don't gate resume on it.
    internal static bool RequestsCastImage(Job job,string text){
        if(job.Phase is not ("READ" or "DESIGN")||string.IsNullOrWhiteSpace(text))return false;
        return System.Text.RegularExpressions.Regex.IsMatch(text,
            @"(?:请|麻烦|需要你|需要您|可以|能否|能不能|希望你)[^。？！\n]{0,25}(?:上传|提供|补充|另给|给我|发来|发送|告知|指出|指定|告诉|提交|发一)[^。？！\n]{0,75}(?:头像|照片|插图|图片|图像|截图|原图|正脸|脸部|清晰照|来源页|原稿页码|图源|图档|素材图|人物表|一张图)|(?:请|麻烦|需要你|能否)[^。？！\n]{0,20}(?:补图|传图|发图)|(?:please|could you|can you)\s+(?:send|supply|upload|provide)\b[^\n.?!]{0,65}\b(?:images?|pictures?|photos?|portraits?|avatars?|screenshots?)\b",
            System.Text.RegularExpressions.RegexOptions.IgnoreCase|System.Text.RegularExpressions.RegexOptions.NonBacktracking);
    }
    // A single message may also contain a real editorial question. Keep that
    // decision visible even when an old prompt also asks for a portrait.
    static string EditorialQuestion(Job j,string text){
        if(!RequestsCastImage(j,text))return text;
        var parts=System.Text.RegularExpressions.Regex.Split(text,@"(?<=[。！？!?；;])|\r?\n");
        return string.Join("\n",parts.Select(s=>s.Trim()).Where(s=>
            !RequestsCastImage(j,s)&&System.Text.RegularExpressions.Regex.IsMatch(s,@"[?？]|请确认|请决定|请选|请核对|请指定|请说明|请告诉我")));
    }
    internal static Question? PendingQuestion(Job j,bool includeOptional=false){
        try{
            if(!QuestionStage(j))return null;
            var file=Combine(j.Stage,"待确认.txt");
            string text="";long written=0;bool direct=false;
            if(Desk.Regular(file,false,true)){
                if(new FileInfo(file).Length>131072)return null;
                written=File.GetLastWriteTimeUtc(file).Ticks;
                text=QuestionText(File.ReadAllText(file,new UTF8Encoding(false,true)),out direct);
            }
            if(text==""&&j.Phase=="DESIGN")text=LegacyDesignQuestion(j);
            if(text=="")return null;
            var decision=EditorialQuestion(j,text);
            bool optional=decision==""||j.Phase=="LOCALIZE"&&j.DeskTools&&!direct&&!Desk.PendingProof(j)&&Corrections.ProductionIssue(decision);
            if(optional&&!includeOptional)return null;
            string fingerprint=$"{j.Phase}/{j.Version}/{j.Epoch}/{written}\n{text}";
            var key=Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(Encoding.UTF8.GetBytes(fingerprint)));
            var marker=AnswerMarker(j);
            if(Desk.Regular(marker,false,true)&&new FileInfo(marker).Length==64&&File.ReadAllText(marker)==key)return null;
            return new(decision,key,written,optional);
        }catch{return null;}
    }
    internal static string DesignQuestion(Job j)=>j.Phase=="DESIGN"?PendingQuestion(j)?.Text??"":"";
    internal static string? SavedReply(Job j,Question question){
        try{
            var file=Combine(j.Stage,"答复.txt");
            if(!QuestionStage(j)||!Desk.Regular(file,false,true)||new FileInfo(file).Length>65536||
               question.Written<=0||File.GetLastWriteTimeUtc(file).Ticks<question.Written)return null;
            var answer=Fields.Clean(File.ReadAllText(file,new UTF8Encoding(false,true)).Trim());
            return answer.Length is >0 and <=16000?answer:null;
        }catch{return null;}
    }
    void RecordAnswer(Job j,string key){
        try{
            if(!QuestionStage(j))return;
            var marker=AnswerMarker(j);
            Desk.Regular(marker,false,true);
            var tmp=marker+"-"+Guid.NewGuid().ToString("N");
            using(var f=new FileStream(tmp,FileMode.CreateNew,FileAccess.Write,FileShare.None))f.Write(Encoding.ASCII.GetBytes(key));
            File.Move(tmp,marker,true);
        }catch{Activity?.Invoke(j,"提示","回复已发送，但未能保存确认状态。重新打开时可能仍显示这条问题。");}
    }
    static string LegacyDesignQuestion(Job j){
        try{
            // Older builds rendered structured questions in an error report.
            var folder=Combine(j.Stage,"工作台校样");
            if(!Directory.Exists(folder)||File.GetAttributes(folder).HasFlag(FileAttributes.ReparsePoint))return "";
            var last=Directory.EnumerateFiles(folder,"试排-*.html").OrderByDescending(x=>x).FirstOrDefault();
            if(last==null||!Desk.Regular(last,false)||new FileInfo(last).Length>100000)return "";
            if(File.GetLastWriteTimeUtc(Combine(j.Stage,"proof.html"))>File.GetLastWriteTimeUtc(last))return "";
            var page=File.ReadAllText(last);
            if(!page.Contains("仅供检查 · LAYOUT"))return "";
            var start=page.IndexOf("<pre>",StringComparison.Ordinal);
            var end=page.IndexOf("</pre>",StringComparison.Ordinal);
            if(start<0||end<=start+5)return "";
            var old=Decision(System.Net.WebUtility.HtmlDecode(page[(start+5)..end]));
            return old.Code=="USER_ACTION"?old.Message:"";
        }catch{return "";}
    }
    static void SaveQuestion(Job j,string question){
        if(question==""||!QuestionStage(j))return;
        // Persist a real user decision as such, including when its text
        // mentions a production problem. Old plain-text files still work.
        if(j.Phase=="LOCALIZE"&&Corrections.ProductionIssue(question))question+="\nUSER_ACTION";
        Desk.Regular(Combine(j.Stage,"待确认.txt"),false,true);
        var tmp=Combine(j.Stage,"question-"+Guid.NewGuid().ToString("N")+".tmp");
        using(var f=new FileStream(tmp,FileMode.CreateNew,FileAccess.Write,FileShare.None))f.Write(Encoding.UTF8.GetBytes(question));
        File.Move(tmp,Combine(j.Stage,"待确认.txt"),true);
    }
    async Task<string> Park(Job j,string notice,bool html,CancellationToken ct,bool question=false){
        turn="";
        if(html&&active?.Team?.TakeReceipt(notice)==true){
            File.Delete(WaitMarker(j));
            Activity?.Invoke(j,"反馈","已收到这份校样的回执，继续原会话。");
            return ReceiptNotice;
        }
        var wait=new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
        pendingInput=wait;StandbyNotice=notice;WaitingForHtml=html;WaitingForAnswer=question&&!html;
        try{
            Activity?.Invoke(j,"待机",notice==lastVisibleQuestion?"已保留原会话，等待回复。":notice);
            if(html)Activity?.Invoke(j,"交接文件","校样");
            StandbyChanged?.Invoke(j,true);
            var message=await wait.Task.WaitAsync(ct);
            ct.ThrowIfCancellationRequested();
            if(Job.Read(j.Dir)!=j)throw new DeskError("任务版本已变化，已结束旧对话。");
            if(html)File.Delete(WaitMarker(j));
            return message;
        }finally{
            pendingInput=null;WaitingForHtml=WaitingForAnswer=false;StandbyNotice="";
            StandbyChanged?.Invoke(j,false);
        }
    }
}

