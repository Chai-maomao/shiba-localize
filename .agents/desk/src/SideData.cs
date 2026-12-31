using System.Text.RegularExpressions;
namespace Shiba;

// A side question never acquires a production thread ID, dynamic tools or manuscript content.
internal sealed partial class Engine {
    internal async Task<string> SideAnswer(Job job,string stats,string question,string[] prior,Action<string> partial,CancellationToken ct){
        if(!job.DeskTools||ApiBroken)throw new DeskError("当前无法使用旁栏模型。");
        const string rules="你是工作台的侧边问答助手。只回答这里的问题，不派工，不修改任务，不向用户索要原稿。你看不到漫画、工具结果或制作对话。当前状态只以本轮工作台提供的数字和阶段为准，历史问答仅供理解追问。区分已输出、已收到校对记录和已通过验收。不要编造进展、剩余时间或原因。用简短中文回答。";
        var profile=ActiveApi;
        using var rpc=new Rpc(codex,Empty,true,api:profile);
        var (model,effort,auto,route)=await ForSession(rpc,"调度",ct);
        if(ActiveApi!=profile)throw new DeskError("模型服务已切换，请重新提问。");
        var done=new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
        rpc.Lost+=_=>done.TrySetException(new DeskError("旁栏连接已断开。可重新提问，主任务不受影响。"));
        var id=await OpenIsolated(rpc,job,Empty,"旁栏",rules,[],model,effort,auto,ct,route=="岗位指定");
        rpc.Tool=null;
        string delta="",answer="";
        rpc.Notice+=(method,p)=>{
            if(p.S("threadId")!=""&&p.S("threadId")!=id)return;
            if(method=="item/agentMessage/delta"){
                if(delta.Length<6000)delta+=p.S("delta");
                partial(Fields.Brief(delta,6000));
            }
            if(method=="item/completed"&&p.Get("item").S("type")=="agentMessage"){
                answer=Fields.Brief(p.Get("item").S("text"),6000);
                if(answer=="")answer=Fields.Brief(delta,6000);
                delta="";
            }
            if(method=="turn/completed"){
                if(answer=="")answer=Fields.Brief(delta,6000);
                if(p.Get("turn").S("status")=="completed"&&answer!="")done.TrySetResult(answer);
                else done.TrySetException(new DeskError("旁栏未收到完整回答，请重试。"));
            }
        };
        var content=JsonSerializer.Serialize(new{progress=stats,previous=prior,question},
            new JsonSerializerOptions{Encoder=System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping});
        await rpc.Ask("turn/start",new{threadId=id,input=Input(content),model,effort=ApiProfile.WireEffort(effort)},ct);
        return await done.Task.WaitAsync(ct);
    }
}

internal partial class Desk {
    internal sealed record Signoffs(int Clear,int Pending,int Stale,int Missing,string Pages){
        public string OneLine=>$"通过 {Clear} · 待修 {Pending} · 未审 {Missing}"+(Stale>0?$" · 重审 {Stale}":"");
    }
    internal sealed record SideCounts(int? Total,int Exported,int Source,int Layout,int Inserts,int Drafts,int Printed,bool Stripped,
                                      Signoffs? Copy=null,Signoffs? Art=null);
    // The summary contains stamps and counts only. The actual submission gate verifies the full content hashes again.
    static Signoffs? SignoffCounts(Job j,string role,int total,int receipts){
        if(!j.DeskTools||total<1||total>999)return null;
        var root=Combine(j.Workspace,"校对台账");
        var folder=Combine(root,"进度",role);
        if(!Regular(root,true,true)||!Regular(Combine(root,"进度"),true,true)||!Regular(folder,true,true))
            return receipts==0?new(0,0,0,total,""):null;
        var pending=new List<string>();int valid=0;
        foreach(var file in new DirectoryInfo(folder).EnumerateFiles("*.json").Take(1000)){
            if(!Regex.IsMatch(file.Name,@"^[0-9]{3}\.json$"))continue;
            var p=file.Name[..3];
            try{
                if(int.Parse(p)<1||int.Parse(p)>total||!Regular(file.FullName,false,true)||file.Length>2048)continue;
                using var meta=JsonDocument.Parse(File.ReadAllBytes(file.FullName));
                var z=meta.RootElement;var source=z.S("raw");
                if(z.S("page")!=p||z.S("role")!=role||!Regex.IsMatch(source,@"^[0-9]{3}\.[A-Za-z]{3,5}$")||
                   !z.Get("pending").TryGetInt32(out var issues)||issues is <0 or >50)continue;
                var stamps=z.Get("stamps");
                if(stamps.ValueKind!=JsonValueKind.Array||stamps.GetArrayLength() is not (3 or 5))continue;
                List<string[]> expected=[["校对台账",role,p+".json"],["原稿",source],["交付","zh-cn",p+".jpg"]];
                if(stamps.GetArrayLength()==5){expected.Add(["工程",p+"-clean.png"]);expected.Add(["工程",p+".json"]);}
                bool unchanged=true;
                for(int idx=0;idx<expected.Count;idx++){
                    var where=j.Workspace;
                    var parts=expected[idx];
                    for(int h=0;h<parts.Length;h++){
                        where=Combine(where,parts[h]);if(!Regular(where,h+1<parts.Length,true)){unchanged=false;break;}
                    }
                    if(!unchanged)break;
                    var data=new FileInfo(where);
                    var stamp=stamps[idx];
                    if(stamp[0].GetInt64()!=data.Length||stamp[1].GetInt64()!=data.LastWriteTimeUtc.Ticks-DateTime.UnixEpoch.Ticks){
                        unchanged=false;break;
                    }
                }
                if(!unchanged)continue;
                if(issues>0)pending.Add(p);else valid++;
            }catch{continue;}
        }
        int stale=Math.Max(0,receipts-valid-pending.Count);
        pending.Sort(StringComparer.Ordinal);
        string detail=string.Join("、",pending.Take(8))+(pending.Count>8?" 等":"");
        return new(valid,pending.Count,stale,Math.Max(0,total-valid-pending.Count-stale),detail);
    }
    // Count numbered outputs, never open an image, transcript or editorial file.
    internal static SideCounts? SideNumbers(Job j){
        if(j.ModelLed||j.SplitEditors)return null;
        if(j.Phase is not ("LOCALIZE" or "DONE")||j.Mode is not ("full" or "localize"))return null;
        try{
            if(!Regular(j.Dir,true)||!Regular(j.Edition,true)||!Regular(Combine(j.PartDir,"C"),true)
               ||!Regular(Combine(j.PartDir,"C","临时"),true)||!Regular(j.Workspace,true))return null;
            int Count(string[] folders,string mask){
                string path=j.Workspace;
                foreach(var part in folders){
                    path=Combine(path,part);if(!Regular(path,true,true))return 0;
                }
                return new DirectoryInfo(path).EnumerateFiles().Where(f=>!f.Attributes.HasFlag(FileAttributes.ReparsePoint)&&Regex.IsMatch(f.Name,mask)).Take(1000).Count();
            }
            var file=Combine(j.Dir,"status.json");
            if(!Regular(file,false)||new FileInfo(file).Length>512*1024)return null;
            using var doc=JsonDocument.Parse(File.ReadAllBytes(file));
            var state=doc.RootElement;
            if(!state.Get("version").TryGetInt32(out var v)||v!=j.Version)return null;
            int? total=state.Get("body_count") is {ValueKind:JsonValueKind.Number} body&&body.TryGetInt32(out var n)&&n>0?n:null;
            if(total==null&&j.Mode=="localize"){
                int sources=Count(["原稿"],@"^[0-9]{3}\.[a-zA-Z]+$");
                if(sources>0)total=sources;
            }
            var inserts=state.Get("handoff").Get("inserted");
            int sheets=j.StudySheets&&inserts.ValueKind==JsonValueKind.Array?inserts.GetArrayLength():0;
            bool stripped=state.Get("stripped").ValueKind==JsonValueKind.True;
            int source=Count(["校对台账","原文校对"],@"^[0-9]{3}\.json$");
            int layout=Count(["校对台账","版面校对"],@"^[0-9]{3}\.json$");
            return new(total,Count(["交付","zh-cn"],@"^[0-9]{3}\.jpg$"),source,layout,
                sheets,sheets==0||stripped?0:Count(["临时","资料附页"],@"^S[0-9]{3}\.json$"),
                sheets==0||stripped?0:Count(["临时","资料附页"],@"^S[0-9]{3}\.jpg$"),stripped,
                SignoffCounts(j,"原文校对",total??0,source),SignoffCounts(j,"版面校对",total??0,layout));
        }catch{return null;}
    }
    sealed record SideSignal(string Progress,DateTime At);
    readonly Dictionary<string,SideSignal> sideSignals=new();
    static readonly Dictionary<string,string> WorkNames=new(){
        {"read","核对资料"},{"list","查找任务文件"},{"view","查看页面"},{"size","核对尺寸"},{"write","整理文件"},
        {"portrait","整理头像"},{"reading","核对合刊读序"},{"sheet_text","翻译资料附页"},{"sheet_letter","嵌入附页译文"},
        {"sheets","核对资料页"},{"specimen","制作选字校样"},{"keep","保留原图"},{"pages","核对正文页序"},
        {"blind","独立初读"},{"compare","对照检查"},{"signals","检查排版"},{"spot","复核局部"},{"record","提交校对记录"},
        {"reviews","汇总校对记录"},{"measure","试排量字"},{"letter","制作嵌字"},{"reader","生成对照校样"},{"package","生成阅读包"}
    };
    void SideEvent(Job j,string label,string msg){
        if(!j.DeskTools||label is not ("派工" or "工具" or "工具提示" or "启动"))return;
        string key=DraftKey(j);
        if(label=="启动"){sideSignals.Remove(key);return;}
        var role=Engine.JobsByRole.FirstOrDefault(r=>msg.StartsWith(r+"　",StringComparison.Ordinal)||msg.StartsWith(r+" · ",StringComparison.Ordinal));
        if(role==null)return;
        string? info=null;
        if(label=="派工")info="已派给"+Engine.RoleLabel(role);
        else{
            var op=msg[(role.Length)..].TrimStart(' ','·').Split('　',2)[0];
            if(WorkNames.TryGetValue(op,out var word))
                info=Engine.RoleLabel(role)+"  "+word+(label=="工具提示"?"遇到提示":"");
        }
        if(info!=null)sideSignals[key]=new(info,DateTime.Now);
    }
    string StageState(Job j){
        if(j.AtEnd)return "已到节点末尾";
        if(j.Phase=="DONE")return "制作完成";
        if(j.Phase=="REVIEW")return "等你确认人物稿";
        if(engine.WaitingFor(j))return engine.WaitingForHtml?"等你保存 HTML 校样":engine.WaitingForAnswer?"等你回复":"会话待机";
        if(busy&&running==j)return "运行中";
        if(PendingProof(j))return "等你保存 HTML 校样";
        return "未运行";
    }
    string SideFacts(Job j,SideCounts? data){
        var lines=new List<string>{j.Progress+"　"+StageState(j)};
        if(data!=null){
            var total=data.Total is int n?"/"+n:"";
            lines.Add($"正文已输出 {data.Exported}{total} 页（含保留页）");
            string State(string name,Signoffs? counts,int received)=>name+" "+(counts==null?$"有 {received} 页回执，未核定通过数":counts.OneLine+(counts.Pages!=""?"，待修页 "+counts.Pages:""));
            lines.Add(State("原文校对",data.Copy,data.Source));
            lines.Add(State("版面校对",data.Art,data.Layout));
            if(data.Inserts>0)lines.Add(data.Stripped?"内部附页已移除":$"资料共 {data.Inserts} 页，已译 {data.Drafts} 页，已出图 {data.Printed} 页");
        }
        if(running==j&&counts.TryGetValue(j.Dir,out var count)&&reportUnit!="")
            lines.Add($"模型自报 {count.count}/{count.total}"+(reportUnit=="pages"?" 页":" 步"));
        if(sideSignals.TryGetValue(DraftKey(j),out var last))lines.Add($"最近活动 {last.At:HH:mm:ss}  {last.Progress}");
        if(busy&&running==j)lines.Add(Duration());
        lines.Add(UsageBook.Summary(j.Dir));
        return string.Join("\n",lines);
    }
    string ModelFacts(Job j){
        var result=new List<string>{"按当前设置，下次启动各岗将使用以下模型。"};
        foreach(var role in Engine.JobsByRole){
            if(!j.SplitEditors&&role is ("分段" or "收尾")||j.Mode=="localize"&&role is "整理" or "制页"||j.Mode=="md"&&role is not ("调度" or "整理")||
               j.Mode=="ja"&&role is not ("调度" or "整理" or "制页"))continue;
            try{
                var pick=engine.RoleModels.GetValueOrDefault(role)??engine.DefaultFor(role);
                result.Add($"{Engine.RoleLabel(role)}　{pick.Model}  {pick.Effort}");
            }catch(DeskError){result.Add(Engine.RoleLabel(role)+"　待确认");}
        }
        return string.Join("\n",result);
    }
}
