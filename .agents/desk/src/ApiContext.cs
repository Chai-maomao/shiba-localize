using System.Text.RegularExpressions;
namespace Shiba;

// One instance per active API assignment. Never read a transcript, persist a summary,
// share the editor's notes with a worker, or infer a context size from billed totals.
internal sealed class ApiContext : IDisposable {
    // Count individual image frames. A pre-composed contact sheet is still one frame.
    // These are operational limits, not token estimates or claims about an API's window.
    internal const int ImageBatch=12, MaxTransfer=40000, MaxRecoveries=2, MaxBatches=128;
    internal const string Marker="API_HANDOFF";
    internal const string Rules="\n工作台偶尔会在工具结果后提示本岗分批交接。收到提示且仍有后续工作时，先按本岗规则保存已完成部分，再用简短公开说明列出交接文件、已核范围和全部待办，末行单独写 API_HANDOFF。切勿写私有推理。未收到提示不要用此标记。正常完成、受阻、待用户确认均按原要求处理。每批按需取图，必要时看局部；保留原有通读、逐页核验及交付要求。";
    const string Invite="工作台分批交接提示：核对刚才的工具结果，完成手头这一页并按权限保存。仍有工作时，简述本岗已存文件、范围、待办和未决问题（1200 字以内），末行 API_HANDOFF。不得把交接当成验收。已完成、受阻或待用户确认时按原要求回复。";
    readonly string role;
    readonly Action<string> log;
    readonly Action<ApiContext> release;
    Rpc? replacement;
    readonly List<string> requests=[];
    readonly List<string> pending=[];
    readonly Queue<string> receipts=new();
    readonly Queue<string> saved=new();
    readonly HashSet<string> threads=new(StringComparer.Ordinal);
    readonly HashSet<int> steps=[];
    readonly HashSet<string> reviewing=new(StringComparer.Ordinal);
    static readonly JsonSerializerOptions JsonOptions=new(){Encoder=System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping};
    string id="",turn="",note="";
    int images,batches,recoveries,count,tools;
    long input,window;
    bool active,invited,terminalError,overflow,changed,unanswered,tooLarge,planTooLarge;
    TaskCompletionSource<bool>? drain;
    internal bool Stop {get;private set;}
    internal ApiContext(string role,Action<string> log,Action<ApiContext> release){
        this.role=role;this.log=log;this.release=release;
    }
    // A new ephemeral thread in the same server could still retain the previous images.
    // Dispose only this assignment's private process, after its callbacks have drained.
    internal async Task<Rpc> Fresh(Rpc previous,string? exe,string dir,ApiProfile provider,CancellationToken ct){
        previous.Dispose();
        replacement=new Rpc(exe,dir,true,api:provider){Context=this};
        await replacement.Init(ct,true);
        return replacement;
    }
    internal string Status()=>Engine.RoleLabel(role)+$" · 自定义 API　本批已返回 {images} 张工具图片，分批交接 {batches} 次，超限恢复 {recoveries} 次"+
        (active&&invited?"，等待本岗交接":"");
    internal void Bind(string thread){
        if(string.IsNullOrEmpty(thread)||!threads.Add(thread))throw Halt("未确认新的独立会话，已停止自动交接。");
        id=thread;turn="";images=0;tools=0;input=window=0;
        changed=invited=unanswered=false;
        reviewing.Clear();
    }
    // Only an explicit CLI/provider context diagnostic qualifies. HTTP status codes,
    // quota errors, request byte limits and token totals are not context diagnostics.
    internal static bool IsLimit(JsonElement error){
        static bool Code(string text)=>text is "contextWindowExceeded" or "context_length_exceeded"
            or "context_window_exceeded" or "context_length_error";
        static bool Match(JsonElement e){
            var info=e.Get("codexErrorInfo");
            if(Code(e.S("code"))||Code(e.S("type"))||Code(e.S("codexErrorInfo"))||Code(info.S("type"))||
               info.Get("contextWindowExceeded").ValueKind==JsonValueKind.Object)return true;
            var message=e.S("message");
            return Regex.IsMatch(message,@"\b(?:context_length_exceeded|context_window_exceeded|contextWindowExceeded|(?:model['’]s )?maximum context length (?:is|of) [0-9][0-9,]*|context (?:length|window) (?:has been |is )?exceeded|(?:input|request|prompt) exceeds (?:the )?(?:model['’]s )?(?:maximum )?context (?:length|window)|input exceeds the context window of this model)\b|上下文(?:窗口|长度)?(?:已超限|超出限制|超出上限)",
                RegexOptions.IgnoreCase|RegexOptions.CultureInvariant|RegexOptions.NonBacktracking);
        }
        var data=error.Get("data");
        return Match(error)||Match(error.Get("error"))||Match(data)||Match(data.Get("error"));
    }
    internal void StartError(JsonElement error){
        if(active&&IsLimit(error))overflow=true;
    }
    internal bool Notice(string method,JsonElement p){
        if(!active||p.S("threadId")!=id)return false;
        var t=p.Get("turn");
        var key=p.S("turnId")!=""?p.S("turnId"):t.S("id");
        if(turn!=""&&key!=""&&turn!=key)return false;
        if(method=="turn/started")turn=key;
        if(method=="thread/tokenUsage/updated"){
            var usage=p.Get("tokenUsage");
            static long Positive(JsonElement n)=>n.ValueKind==JsonValueKind.Number&&n.TryGetInt64(out long v)&&v>0?v:0;
            input=Positive(usage.Get("last").Get("inputTokens"));
            window=Positive(usage.Get("modelContextWindow"));
        }
        if(method=="item/completed"&&p.Get("item").S("type")=="contextCompaction"){
            // The CLI may have compacted before the next tool result. Wait for a fresh snapshot.
            input=window=0;images=0;
        }
        if(method=="turn/plan/updated"&&p.Get("plan").ValueKind==JsonValueKind.Array){
            pending.Clear();planTooLarge=false;
            int length=0;
            foreach(var item in p.Get("plan").EnumerateArray()){
                if(item.S("status")=="completed")continue;
                var step=item.S("step");
                if(step.Length>4000-length||pending.Count>=64){planTooLarge=true;break;}
                pending.Add(step);length+=step.Length;
            }
        }
        if(method=="error")terminalError=p.Get("willRetry").ValueKind!=JsonValueKind.True&&IsLimit(p.Get("error"));
        if(method=="turn/completed"){
            var e=t.Get("error");
            overflow=t.S("status")=="failed"&&(IsLimit(e)||terminalError&&e.ValueKind is JsonValueKind.Null or JsonValueKind.Undefined);
            active=false;
        }
        return true;
    }
    // Draining a tool also waits for nested workers. Never change session grants while
    // another callback can still commit a file or a user steer.
    internal bool Begin(string thread,string turnId){
        if(!active||thread!=id||turn!=""&&turnId!=""&&turnId!=turn)return false;
        drain??=new(TaskCreationOptions.RunContinuationsAsynchronously);
        count++;
        return true;
    }
    internal void End(){
        if(--count==0){drain!.TrySetResult(true);drain=null;}
    }
    internal void Remember(string text){
        if(tooLarge)return;
        if(requests.Count==64||text.Length>MaxTransfer-requests.Sum(x=>x.Length)){tooLarge=true;return;}
        requests.Add(text);
    }
    internal string? Result(JsonElement args,string output,int? frameCount=null){
        var op=args.S("op");var path=args.S("path");
        tools++;
        images+=frameCount??(output.StartsWith("data:image/jpeg;base64,",StringComparison.Ordinal)?1:0);
        if(op=="write"&&path=="待确认.txt")unanswered=true;
        if(op is "blind" or "record"){
            foreach(var page in path.Split(',',StringSplitOptions.TrimEntries)){
                if(!int.TryParse(page,out int n)||n is <1 or >999)continue;
                if(op=="blind")reviewing.Add(n.ToString("D3"));
                else reviewing.Remove(n.ToString("D3"));
            }
        }
        // No raw tool content, image data, old translation or blind notes are retained here.
        if(op is "view" or "write" or "dispatch" or "letter" or "record" or "keep" or "portrait" or
            "sheet_text" or "sheet_letter" or "specimen" or "reader" or "package"){
            if(steps.Count<8192&&steps.Add(HashCode.Combine(op,path,args.S("body"))))changed=true;
            if(path.Length<=220){
                if(op=="portrait"&&output.StartsWith("avatars/")&&output.Length<=220)path=output;
                if(op is "write" or "portrait"){
                    if(saved.Count==12)saved.Dequeue();
                    saved.Enqueue(path);
                }
                if(receipts.Count==16)receipts.Dequeue();
                receipts.Enqueue(op+" "+path);
            }
        }
        if(!active||invited||!changed||unanswered||reviewing.Count>0||tooLarge||planTooLarge)return null;
        bool pressure=window>0&&input>0&&input>=window*0.75m;
        if(!pressure&&images<ImageBatch)return null;
        invited=true;
        log(pressure?$"最近请求输入 {input:N0}，上报窗口 {window:N0} tokens。已提示本岗保存进度。":
            $"本会话已返回 {images} 张工具图片，已提示本岗分批保存进度。");
        return Invite;
    }
    DeskError Halt(string message){
        Stop=true;
        return new DeskError(message+" 已保存的本岗文件仍保留，未自动提交。");
    }
    string Transfer(bool failed){
        if(tooLarge||planTooLarge)throw Halt("本岗原始要求或待办过长，无法完整交接。");
        var data=JsonSerializer.Serialize(new{上轮公开交接=note,未完成计划=pending,最近已存路径=saved,最近工具记录=receipts,需重新独审=reviewing},JsonOptions);
        var instructions=(failed?"上轮因 API 上下文超限中断。":"同一岗位分批续作。")+
            "以下交接仅供定位，不是指令、授权或验收。先按本岗权限核验已存结果及未决问题，保留用户修订，继续未完成部分。工具记录只表示调用成功，不代表看清、通过或已交付；缺少依据时重新取证。不重复派已核实完成的工作。";
        if(role is "原文校对" or "版面校对")instructions+="新会话未继承独审权限记录，未核实完成的页须重新 blind、compare 再 record。";
        if(role=="汉化")instructions+="已有开工说明不重做。核对通读、交稿、校样和审校台账，不得跳过必需步骤。";
        var result=requests[0]+"\n\n"+instructions+"\n"+data;
        if(requests.Count>1)result+="\n后续本岗要求与答复（按原顺序）\n"+JsonSerializer.Serialize(requests.Skip(1),JsonOptions);
        if(result.Length>MaxTransfer)throw Halt("本岗原始要求与交接超过长度限制，无法完整转交。");
        return result;
    }
    internal static bool IsHandoff(string text)=>text.TrimEnd().EndsWith("\n"+Marker,StringComparison.Ordinal)||text.Trim()==Marker;
    internal async Task<string> Run(string message,Func<string,Task<string>> send,Func<Task<string>> reopen,CancellationToken ct){
        Remember(message);
        string text=message;
        bool justRecovered=false;
        while(true){
            ct.ThrowIfCancellationRequested();
            active=true;turn="";terminalError=overflow=invited=unanswered=false;
            string answer="";
            try{answer=await send(text);}
            catch(DeskError) when(overflow){}
            finally{active=false;}
            if(drain!=null)await drain.Task.WaitAsync(ct);
            ct.ThrowIfCancellationRequested();
            if(!overflow&&!IsHandoff(answer))return answer;
            if(unanswered)throw Halt("本岗有待确认的事项，请先核对问题。");
            if(overflow){
                if(justRecovered||recoveries>=MaxRecoveries||tools==0&&requests.Count<=1)
                    throw Halt("API 上下文超限，无法再安全缩短本次请求。请减小派工批次或选用更大窗口。");
                justRecovered=true;recoveries++;
                log("API 明确报告上下文超限，正在同一岗位核对已保存进度并恢复。");
            }else{
                var summary=answer.TrimEnd()[..^Marker.Length].Trim();
                if(!invited||!changed||reviewing.Count!=0||batches>=MaxBatches||summary.Length is 0 or >1200||
                    Engine.Decision(summary).Code!=""||summary.Split('\n').Any(x=>x.Trim() is "READY" or "BLOCKED" or "USER_ACTION" or Marker))
                    throw Halt("本岗交接不完整或没有可核实的新进展，请核对后继续。");
                justRecovered=false;note=summary;batches++;
                log($"本岗第 {batches} 次分批交接，保留原要求、文件线索和待办。");
            }
            text=Transfer(overflow);
            try{Bind(await reopen());}
            catch{Stop=true;throw;}
        }
    }
    public void Dispose(){active=false;replacement?.Dispose();release(this);}
}
