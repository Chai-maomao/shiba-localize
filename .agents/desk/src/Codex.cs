using System.Text.RegularExpressions;
namespace Shiba;

internal static class Fields {
    public static JsonElement Get(this JsonElement o,string key)=>o.ValueKind==JsonValueKind.Object&&o.TryGetProperty(key,out var p)?p:default;
    public static string S(this JsonElement o,string key)=>o.Get(key).ValueKind==JsonValueKind.String?o.Get(key).GetString()!:"";
    public static string Clean(string s){
        s=Regex.Replace(s,@"(?i)(bearer +|\bsk-|access_token[=: ]+|api[_-]?key[=: ]+|refresh_token[=: ]+)\S+","[凭据已隐藏]");
        return Regex.Replace(s,@"(?i)(https?://[^\s?]+)\?\S+","$1");
    }
    public static string Brief(string s,int len=500){var t=Clean(s.Trim());return t.Length>len?t[..len]+"…":t;}
}
internal sealed record ModelInfo(string Id,string Default,string[] Levels,bool Preferred);
internal sealed partial class Rpc : IDisposable {
    readonly Process proc;
    internal readonly MessageMeter Meter=new();
    internal ApiContext? Context;
    int contextStart;
    internal static string? TestFile;
    readonly Dictionary<int,TaskCompletionSource<JsonElement>> waits=new();
    public event Action<string,JsonElement>? Notice;
    public event Action<string>? Lost;
    int id;
    string issue="";
    bool closed;
    readonly ApiProfile? profile;
    internal string ErrorText(string text)=>profile==null?Fields.Brief(text):ApiProfile.Failure(text);
    public Rpc(string? exe,string dir,bool scope,bool chief=false,ApiProfile? api=null,bool probe=false,bool setup=false){
        profile=api;
        if(exe==null)throw new DeskError("未找到 Codex CLI。");
        var si=new ProcessStartInfo(exe){WorkingDirectory=dir,UseShellExecute=false,CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardInput=true,RedirectStandardError=true,StandardInputEncoding=new UTF8Encoding(false),StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8};
        if(setup&&(chief||api!=null||!scope||probe))throw new DeskError("环境准备只能使用独立的基座会话。");
        foreach(var s in new[]{"app-server","--stdio","--disable","memories","-c","project_doc_max_bytes=0","-c",setup?"web_search=\"live\"":"web_search=\"disabled\""})si.ArgumentList.Add(s);
        if(!chief){si.ArgumentList.Add("--disable");si.ArgumentList.Add("multi_agent");}
        else foreach(var f in new[]{"hooks","computer_use","image_generation","goals"}){
            si.ArgumentList.Add("--disable");si.ArgumentList.Add(f);
        }
        if(scope)foreach(var f in chief||setup?new[]{"apps","plugins"}:new[]{"shell_tool","apps","plugins"}){si.ArgumentList.Add("--disable");si.ArgumentList.Add(f);}
        api?.Configure(si,probe);
        if(TestFile!=null&&File.Exists(Combine(AppContext.BaseDirectory,"dev-tests.enabled"))){
            si.FileName=@"C:\Python314\python.exe";si.ArgumentList.Clear();si.ArgumentList.Add("-X");si.ArgumentList.Add("utf8");si.ArgumentList.Add(TestFile);
        }
        proc=Process.Start(si)??throw new DeskError("无法启动 Codex CLI。");
        _=Errors();_=Pump();
    }
    async Task Errors(){
        try{while(await proc.StandardError.ReadLineAsync() is string line){
            if(line.StartsWith("error:",StringComparison.OrdinalIgnoreCase)||line.StartsWith("Error "))issue=profile==null?Fields.Brief(line,200):"请检查当前 CLI 是否支持自定义 API。";
        }}catch{}
    }
    void Send(object value){
        if(closed||proc.HasExited)throw new DeskError("Codex CLI 已退出。"+issue);
        proc.StandardInput.WriteLine(JsonSerializer.Serialize(value));
        proc.StandardInput.Flush();
    }
    public async Task<JsonElement> Ask(string method,object args,CancellationToken ct){
        if(disconnected)throw new DeskError("Codex 本地连接已关闭。");
        if(transport!=null){
            if(closed||transport.closed)throw new DeskError("本岗会话已关闭。");
            if(method is not ("account/read" or "account/rateLimits/read" or "thread/start" or "turn/start"))
                throw new DeskError("子会话不支持此操作。");
            if(method=="turn/start"&&(boundThread==""||JsonSerializer.SerializeToElement(args).S("threadId")!=boundThread))
                throw new DeskError("派工线程与接收线程不一致。");
            if(method is "account/read" or "account/rateLimits/read")return await transport.ReadTogether(method,args,ct);
            return await transport.Ask(method,args,ct);
        }
        var t=new TaskCompletionSource<JsonElement>(TaskCreationOptions.RunContinuationsAsynchronously);
        var n=++id;waits[n]=t;
        if(Context!=null&&method=="turn/start")contextStart=n;
        try{
            Send(new{id=n,method,@params=args});
            return await t.Task.WaitAsync(TimeSpan.FromSeconds(65),ct);
        }catch(TimeoutException){throw new DeskError("本机 Codex 请求超时（"+method+"）。"+issue);}
        finally{waits.Remove(n);if(contextStart==n)contextStart=0;}
    }
    public Func<JsonElement,Task<string>>? Tool;
    internal bool WorkerFailed;
    internal DeskError? LastToolError;
    async Task ReplyTool(JsonElement id,JsonElement args){
        var context=Context;
        bool allowed=context==null||context.Begin(args.S("threadId"),args.S("turnId"));
        string s;bool success=true;
        try{
            if(!allowed)throw new DeskError("该本岗会话已结束，未执行操作。");
            s=await Tool!(args);
            LastToolError=null;
        }
        catch(Exception e){LastToolError=e as DeskError;success=false;s=e is DeskError ? Fields.Brief(e.Message,3200) : "本次操作未完成，请核对参数和权限。";}
        try{
            var a=args.Get("arguments");
            var output=new List<object>();
            bool picture=success&&s.StartsWith("data:image/jpeg;base64,",StringComparison.Ordinal);
            if(picture){
                string[] frames=a.S("op") is "blind" or "compare"
                    ?s.Split('\n',StringSplitOptions.TrimEntries|StringSplitOptions.RemoveEmptyEntries):[s];
                foreach(var frame in frames)output.Add(new{type="inputImage",imageUrl=frame});
            }else output.Add(new{type="inputText",text=s});
            var hint=success?context?.Result(a,s,picture?output.Count:0):null;
            if(hint!=null)output.Add(new{type="inputText",text=hint});
            var contentItems=output.ToArray();
            Send(new{id,result=new{success,contentItems}});
        }catch{}
        finally{if(allowed)context?.End();}
    }
    async Task Pump(){
        try{
            while(!closed && await proc.StandardOutput.ReadLineAsync() is string line){
                if(profile?.Key is {Length:>=6} secret&&line.Contains(secret,StringComparison.Ordinal)){
                    issue="服务在响应中包含凭据，已停止并隐藏返回内容。";break;
                }
                using var doc=JsonDocument.Parse(line);
                var msg=doc.RootElement;var key=msg.Get("id");var method=msg.S("method");
                if(method!=""&&key.ValueKind!=JsonValueKind.Undefined){
                    var slot=Recipient(msg.Get("params"));
                    if(method=="item/tool/call"&&slot?.Tool!=null){_=slot.ReplyTool(key.Clone(),msg.Get("params").Clone());continue;}
                    if(method=="item/tool/requestUserInput"&&Team!=null){
                        if(slot==this&&msg.Get("params").S("threadId")==boundThread)
                            _=NativeInput(key.Clone(),msg.Get("params").Clone());
                        else Send(new{id=key,error=new{code=-32601,message="请将需用户决定的问题和相关文件路径交回委托你的会话，由它转给用户。"}});
                        continue;
                    }
                    if(method.EndsWith("requestApproval"))Send(new{id=key,result=new{decision="decline"}});
                    else Send(new{id=key,error=new{code=-32601,message="Unsupported client request. Ask the user in a normal message instead."}});
                    slot?.Notice?.Invoke("client/unsupported",default);continue;
                }
                if(method!=""){
                    var args=msg.Get("params");
                    Recipient(args)?.Deliver(method,args);
                    continue;
                }
                if(key.ValueKind==JsonValueKind.Number&&waits.TryGetValue(key.GetInt32(),out var t)){
                    if(msg.TryGetProperty("error",out var e)){
                        if(key.GetInt32()==contextStart)Context?.StartError(e);
                        t.TrySetException(new DeskError(ErrorText(e.S("message")),
                            e.Get("code").ToString() is "-32601" or "-32602"?"RPC_UNSUPPORTED":""));
                    }
                    else t.TrySetResult(msg.Get("result").Clone());
                }
            }
        }catch(Exception ex){if(!closed)issue=ErrorText(ex.Message);}
        finally{
            disconnected=true;
            var reason="Codex 本地连接已关闭。"+issue;
            foreach(var pending in waits.Values.ToArray())pending.TrySetException(new DeskError(reason));
            if(!closed){
                CloseChildren(reason);
                Lost?.Invoke(reason);
            }
        }
    }
    public async Task Init(CancellationToken ct,bool experimental=false){
        if(transport!=null)return;
        await Ask("initialize",new{capabilities=new{experimentalApi=experimental},clientInfo=new{name="shiba_desk",title="Shiba Desk",version="1.2.0"}},ct);
        Send(new{method="initialized"});
    }
    public void Dispose(){
        if(closed)return;
        Meter.Finish();closed=true;
        if(transport!=null){Detach();return;}
        CloseChildren("主会话已关闭。");
        try{proc.StandardInput.Close();if(!proc.HasExited)proc.Kill(true);}catch{}
        proc.Dispose();
    }
}
internal sealed partial class Engine {
    public static string? TestStorage;
    internal static string Storage=>TestStorage??Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"ShibaDesk");
    public static string Empty=>Directory.CreateDirectory(Combine(Storage,"empty")).FullName;
    public string? Model,Effort;
    public List<ModelInfo> Catalog=new();
    public Action<Job,string,string>? Activity;
    public Action<Job>? ReportedStage;
    public string LoginKind="";
    Rpc? active;
    string thread="",turn="";
    Job? owner;
    async Task Discover(string exe,CancellationToken ct){
        using var rpc=new Rpc(exe,Empty,true);
        await rpc.Init(ct);
        var account=await rpc.Ask("account/read",new{refreshToken=false},ct);
        LoginKind=account.Get("account").S("type");
        await UpdatePlan(rpc,account.Get("account"),ct);
        var result=await rpc.Ask("model/list",new{limit=100},ct);
        Catalog=result.Get("data").EnumerateArray().Where(x=>x.Get("hidden").ValueKind!=JsonValueKind.True)
            .Select(x=>new ModelInfo(x.S("model"),x.S("defaultReasoningEffort"),x.Get("supportedReasoningEfforts").EnumerateArray().Select(f=>f.S("reasoningEffort")).ToArray(),x.Get("isDefault").ValueKind==JsonValueKind.True)).ToList();
        if(Catalog.Count==0)throw new DeskError("当前 CLI 未列出可用模型。请检查登录和模型权限。");
        var item=Catalog.FirstOrDefault(m=>m.Id==Model)??Catalog.FirstOrDefault(m=>m.Preferred)??Catalog.First();
        Model=item.Id;
        if(!item.Levels.Contains(Effort))Effort=item.Default;
    }
    public async Task Login(CancellationToken ct){
        using var rpc=new Rpc(codex,Empty,true);
        await rpc.Init(ct);
        var wait=new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        rpc.Lost+=e=>wait.TrySetException(new DeskError(e));
        rpc.Notice+=(m,p)=>{
            if(m=="account/login/completed"){
                if(p.Get("success").ValueKind==JsonValueKind.True)wait.TrySetResult(true);
                else wait.TrySetException(new DeskError("登录未完成。"+Fields.Brief(p.S("error"))));
            }};
        var res=await rpc.Ask("account/login/start",new{type="chatgpt"},ct);
        if(!Uri.TryCreate(res.S("authUrl"),UriKind.Absolute,out var uri)||uri.Scheme!="https"||
           !(uri.Host=="auth.openai.com"||uri.Host=="chatgpt.com"||uri.Host.EndsWith(".openai.com",StringComparison.Ordinal)))
            throw new DeskError("CLI 没有返回可用的官方登录地址。");
        Process.Start(new ProcessStartInfo(uri.AbsoluteUri){UseShellExecute=true});
        await wait.Task.WaitAsync(TimeSpan.FromMinutes(5),ct);
    }
    static object[] Input(string text)=>[new{type="text",text,text_elements=Array.Empty<object>()}];
    public async Task Steer(Job job,string msg){
        if(WaitingFor(job)){
            if(!Wake(job,msg))throw new DeskError("当前会话正在恢复，请稍后再发。");
            Activity?.Invoke(job,"你",msg);return;
        }
        if(active==null||job!=owner||turn==""||job.Phase=="SCOPE"&&!job.ModelLed)throw new DeskError("当前没有可接收消息的执行轮次。请保留消息，稍后重试。");
        var context=active.Context;
        if(context!=null&&!context.Begin(thread,turn))throw new DeskError("本岗正在交接，请稍后再发。");
        try{
            var prepared=UserInput(job,msg);
            await active.Ask("turn/steer",new{threadId=thread,expectedTurnId=turn,input=prepared.Parts},CancellationToken.None);
            Release(prepared.Batch);
            context?.Remember(msg);
        }finally{context?.End();}
        Activity?.Invoke(job,"你",msg);
    }
    async Task<Job> ContinueCli(Job job,CancellationToken ct,string? reply){
        if(job.AtEnd||job.Phase is "REVIEW" or "DONE")return job;
        if(!UseNative(job))throw new DeskError("这是原生 CLI 任务。切回 Codex CLI 后可在原任务继续。");
        static string Ps(string s)=>"'"+s.Replace("'","''")+"'";
        string command="python -B -X utf8 "+Ps(Flow);
        string here=Ps(job.Dir);
        var guide=Combine(GetDirectoryName(GetDirectoryName(Flow))!,"references","cli-base.md");
        var prompt="加载工作流，你是基座模型。请用原生子智能体完成岗位协作，汉化主编按稿件安排并行翻嵌和独立校对。文件处理和质量核对由你们负责。\n"+
            (job.Phase=="SCOPE"?$"开工并取首张票：{command} declared {here} --version 0 --next\n":"")+
            $"接续或换阶段取票：{command} status {here} --next\n"+
            (string.IsNullOrWhiteSpace(reply)?"":"用户补充：\n"+reply);
        await Agent(job,prompt,ct,roleRules:File.ReadAllText(guide));
        var next=Job.Read(job.Dir);
        if(next.Phase=="DONE")Activity?.Invoke(next,"项目结算",UsageBook.Finish(next.Dir));
        return next;
    }
    public async Task<string> Agent(Job j,string prompt,CancellationToken ct,string? roleRules=null,Func<Task>? submit=null,string? answerKey=null){
        if(Simulator!=null)return await Simulator(j,prompt);
        bool led=j.ModelLed;
        bool scope=!led&&j.Phase=="SCOPE";
        // Select the policy for this session after the CLI confirms its account.
        bool design=!led&&j.Phase=="DESIGN";
        var dir=led?j.Dir:(scope||design)?Empty:j.Stage;
        var role=led?"调度":j.Phase switch{"SCOPE"=>"调度","DESIGN"=>"制页","READ"=>"整理","SPLIT"=>"分段","MERGE"=>"收尾",_=>"汉化"};
        void Log(string label,string text)=>Activity?.Invoke(j,label,text);
        int reported=0;
        if(led){
            Job.Read(j.Dir,out var past);
            reported=past.Length;
        }
        void ReportProgress(){
            if(!led||ct.IsCancellationRequested)return;
            try{
                var now=Job.Read(j.Dir,out var marks);
                if(now.Epoch!=j.Epoch||!now.ModelLed)return;
                void Show(Job next,string completed){
                    var old=completed is "对象一" or "对象二"?j with{Part=completed}:j;
                    owner=j=next;
                    ReportedStage?.Invoke(next);
                    Activity?.Invoke(old,"状态",old.Progress+" → "+next.Progress);
                    if(old.Phase is "READ" or "DESIGN" or "SPLIT" or "LOCALIZE" or "MERGE")
                        Activity?.Invoke(old,"交接文件",old.Phase switch{"READ"=>"整理","DESIGN"=>"制页","SPLIT"=>"分段","MERGE"=>"收尾",_=>"汉化"});
                }
                while(reported<marks.Length){
                    var mark=marks[reported++];
                    Show(now with{Phase=mark.Phase,Part=mark.Part},mark.Completed);
                }
                if(now!=j)Show(now,"");
            }catch(Exception e) when(e is IOException or UnauthorizedAccessException or JsonException or DeskError){}
        }
        var provider=ActiveApi;
        var useCliTeam=UseNative(j);
        using var first=new Rpc(codex,dir,true,chief:useCliTeam,api:provider);
        var rpc=first;
        using var context=j.DeskTools&&provider!=null&&j.Phase is "READ" or "LOCALIZE"?CreateContext(rpc,j,role):null;
        var (model,effort,auto,routing)=await ForSession(rpc,role,ct);
        Log("启动",StageNames[j.Phase]+"　"+model+"　"+effort+"　"+routing+"　"+SelectedCli?.Caption);
        var done=new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
        string last="",partial="",lastErr="";
        string disconnected="",lastPublic="";
        bool nativeQuestion=false;
        void Lost(string e){
            disconnected=e+" 当前会话已断开，请点击继续运行开启新会话。";
            done.TrySetException(new DeskError(disconnected));
            pendingInput?.TrySetException(new DeskError(disconnected));
        }
        void Notice(string method,JsonElement p){
            if(context!=null&&!context.Notice(method,p))return;
            if(p.S("threadId")!=""&&thread!=""&&p.S("threadId")!=thread)return;
            var item=p.Get("item");var type=item.S("type");
            if(led&&(method=="turn/completed"||method=="item/completed"&&type is "commandExecution" or "collabAgentToolCall" or "agentMessage"))ReportProgress();
            switch(method){
                case "turn/started":turn=p.Get("turn").S("id");Log("进度","已接收任务");break;
                case "client/unsupported":Log("权限","遇到无法自动批准的操作，已拒绝。");break;
                case "item/agentMessage/delta":
                    partial+=p.S("delta");if((!design||!partial.TrimStart().StartsWith("{"))&&!RequestsCastImage(j,partial))Log("流式",partial);break;
                case "item/started":
                    string what=type switch{
                        "commandExecution"=>"执行本地命令","fileChange"=>"写入工作文件","imageView"=>"查看图像",
                        "mcpToolCall"=>"调用 "+item.S("tool"),"collabAgentToolCall"=>"处理分工任务",
                        "plan"=>"更新计划","contextCompaction"=>"整理上下文",_=>""};
                    if(what!="")Log("活动",what); break;
                case "item/completed":
                    if(type=="agentMessage"){last=useCliTeam?NativeTeam.Message(item):item.S("text").Trim();if(last.Length==0)last=partial.Trim();partial="";
                        nativeQuestion=useCliTeam&&item.Get("questions") is {ValueKind:JsonValueKind.Array} questions&&questions.GetArrayLength()>0;
                        if(nativeQuestion&&Decision(last).Code=="")last+="\nUSER_ACTION";
                        if(context!=null&&ApiContext.IsHandoff(last)){Log("Codex","");break;}
                        var visible=VisibleMessage(last,design);
                        if(visible!=""&&!last.StartsWith("{"))lastPublic=visible;
                        if(visible!="")lastVisibleQuestion=visible;
                        if(RequestsCastImage(j,visible)){
                            Log("Codex","");
                            var decision=EditorialQuestion(j,visible);
                            if(decision!="")ModelReply(rpc,j,"Codex",decision);
                            else ModelReply(rpc,j,"工作台","已略过补图请求，只使用已有资料。");
                        }else ModelReply(rpc,j,"Codex",visible);}
                    if(type=="commandExecution"){
                        var code=item.Get("exitCode");Log("命令",code.ValueKind==JsonValueKind.Number?"退出码 "+code.ToString():"已结束");
                    }
                    if(type=="fileChange")Log("活动","文件变更 "+item.S("status"));
                    if(type=="plan")Log("计划",item.S("text"));
                    break;
                case "turn/plan/updated":
                    if(p.Get("plan").ValueKind==JsonValueKind.Array){
                        var rows=p.Get("plan").EnumerateArray().ToList();
                        var now=rows.FirstOrDefault(r=>r.S("status")=="inProgress");
                        var lines=rows.Select(r=>(r.S("status") switch {"completed"=>"已完成","inProgress"=>"进行中",_=>"待处理"})+"　"+r.S("step"));
                        Log("计划",$"{rows.Count(r=>r.S("status")=="completed")} / {rows.Count} 步　"+now.S("step")+"\n"+string.Join("\n",lines));
                    }break;

                case "error":
                    lastErr=context!=null&&ApiContext.IsLimit(p.Get("error"))?"API 报告上下文超限。":rpc.ErrorText(p.Get("error").S("message"));
                    Log(p.Get("willRetry").ValueKind==JsonValueKind.True?"重试":"错误",lastErr);break;
                case "turn/completed":
                    turn="";
                    var t=p.Get("turn");
                    var err=t.Get("error").S("message");
                    if(t.S("status")=="completed")done.TrySetResult(last);
                    else done.TrySetException(new DeskError(err!=""?rpc.ErrorText(err):lastErr!=""?lastErr:"执行结束，状态为 "+t.S("status")));
                    break;
            }
        }
        rpc.Lost+=Lost;rpc.Notice+=Notice;
        active=rpc;owner=j;thread="";turn="";
        try{
            async Task<string> Open(){
                ct.ThrowIfCancellationRequested();
                if(thread!=""&&context!=null){
                    CheckApiContinuation(j,provider);
                    active=rpc=await context.Fresh(rpc,codex,dir,provider!,ct);
                    CheckApiContinuation(j,provider);
                    rpc.Lost+=Lost;rpc.Notice+=Notice;
                }
                var rules=(roleRules??"只执行本岗任务。")+(context==null?"":ApiContext.Rules);
                return thread=await OpenIsolated(rpc,j,dir,role,rules,Array.Empty<string>(),model,effort,auto,ct,routing=="岗位指定");
            }
            if(useCliTeam)rpc.Team=new NativeTeam(this,j,rpc,ct){CheckProgress=led?ReportProgress:null};
            try{await Open();}
            catch(DeskError ex) when(useCliTeam&&ex.Code=="RPC_UNSUPPORTED"){
                // No turn/start has been sent. Do not replay any running or billed turn.
                throw new DeskError("本机 CLI 不支持原生协作参数。","NATIVE_UNAVAILABLE");
            }
            context?.Bind(thread);
            Log("会话",(rpc.Team!=null?"CLI 原生派工 · ":"已隔离 · ")+model);
            Task<string> RunTurn(string message,object[]? images=null)=>context==null
                ?Send(message,images):context.Run(message,text=>Send(text,images),Open,ct);
            async Task<string> Send(string message,object[]? images){
                ct.ThrowIfCancellationRequested();
                rpc.Team?.StartTurn();
                rpc.WorkerFailed=false;
                rpc.LastToolError=null;
                nativeQuestion=false;
                turn=last=partial=lastErr=lastPublic=lastVisibleQuestion="";
                done=new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
                var prepared=UserInput(j,message);
                var input=prepared.Parts.Concat(images??Array.Empty<object>()).ToArray();
                var started=await rpc.Ask("turn/start",new{threadId=thread,input,model,effort=ApiProfile.WireEffort(effort)},ct);
                Release(prepared.Batch);
                if(answerKey!=null){RecordAnswer(j,answerKey);answerKey=null;}
                turn=done.Task.IsCompleted?"":started.Get("turn").S("id");
                return await done.Task.WaitAsync(ct);
            }
            if(led){
                // One native parent for the whole conversation. Never run a stage verifier,
                // parse READY, choose an editor, or fall back to managed dispatch here.
                var message=prompt;
                var attempted=new HashSet<string>();
                while(true){
                    var began=DateTimeOffset.UtcNow;
                    var answer=await RunTurn(message);
                    ReportProgress();
                    if(j.Phase is "REVIEW" or "DONE")return answer;
                    if(SetupRequest(answer,out var need)&&attempted.Add(need)){
                        turn="";
                        message=await PrepareEnvironment(j,need,ct);
                        continue;
                    }
                    var text=VisibleMessage(answer,false);
                    bool html=j.Phase=="LOCALIZE"&&await WaitForProof(j,began,text);
                    message=await Park(j,text.Length>0?text:"本轮已结束，可在原对话继续。",html,ct,question:!html);
                }
            }
            if(scope){
                if(string.IsNullOrEmpty(prompt))throw new DeskError("缺少基座调度规则。");
                var ack=await RunTurn(prompt);
                if(!ScopeAccepted(ack))
                    throw new DeskError("基座未确认调度规则，尚未派工。请查看上方回复。");
                ct.ThrowIfCancellationRequested();
                return ack;
            }
            var fixes=new Corrections();
            bool proofShown=false;
            async Task<string> Execute(string request){
                string result=await RunTurn(request);
                if(!design)return result;
                while(true){
                    ct.ThrowIfCancellationRequested();
                    if(Decision(result).Code!=""||proofShown&&Ready(result,j.Phase))return result;
                    if(Job.Read(j.Dir)!=j)throw new DeskError("阶段已变化，请刷新。");
                    turn="";
                    Log("活动","正在按制页岗清单生成日文校样。");
                    var (images,reason,retry,revision)=await RenderDesign(j,result,ct);
                    if(images==null){
                        proofShown=false;
                        Log("试排未通过",reason);
                        if(!retry)throw new DeskError(reason+" 尚未插页。请检查本机环境，再回复「重试」。");
                        fixes.Check("layout",revision,reason+" 尚未插页。");
                        Log("自动修正","制页岗第 "+fixes.Count+" 次调整，继续使用当前定稿。");
                        result=await RunTurn(reason+" 保留定稿事实、位置和已通过的内容，只改出错处，交回完整 layout。只有确需作者决定时才提问。");
                        continue;
                    }
                    proofShown=true;
                    // Track the canonical, actually rendered layout, not the model's commentary.
                    var checkedLayout=Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(
                        File.ReadAllBytes(Combine(j.Stage,"layout.json"))));
                    Log("活动","已生成 "+images.Length+" 页，制页岗正在检查插页。");
                    result=await RunTurn("请逐页检查这些日文附页的人物、关系、排版和图注。通过时简报结果和位置，末行写 READY。需修正就交完整的 layout，有实质冲突直接问作者。",images);
                    if(Ready(result,j.Phase)||Decision(result).Code!="")return result;
                    var copy=await Run(py,j.Stage,["-B","-X","utf8",DesignTool,"hold"],ct);
                    if(copy.Code==0){
                        using var retained=JsonDocument.Parse(copy.Out);
                        Log("试排文件",retained.RootElement.S("file"));
                    }else Log("错误","本次试排无法另存。请先在 HTML 校样查看当前页面。");
                    Log("校样复核","已生成页面，制页岗未确认通过。可在 HTML 校样查看。");
                    fixes.Check("proof",checkedLayout,"制页岗尚未确认校样。已保留 HTML 试排，尚未插页。");
                    if(!result.Contains('{')){
                        result=await RunTurn("继续核对刚才的校样。通过就末行写 READY，有需修正处就返回完整 layout，需要作者决定请写 USER_ACTION 并说明具体问题。");
                        if(!result.Contains('{'))return result;
                    }
                }
            }
            if(submit==null)return await Execute(prompt);
            string request=prompt;
            bool optionalRetried=false,clarified=false;
            while(true){
                ct.ThrowIfCancellationRequested();
                string reason;
                bool html=false,asking=false;
                Question? pending=null;
                var startedAt=DateTimeOffset.UtcNow;
                try{
                    var result=await Execute(request);
                    ct.ThrowIfCancellationRequested();
                    var signal=Decision(result,out var directQuestion);
                    pending=PendingQuestion(j,includeOptional:true);
                    // A finished turn goes to the normal verifier. Only a real
                    // unanswered question outranks READY, not a stale fault note.
                    if(signal.Code==""&&Ready(result,j.Phase)&&pending?.Optional!=false){
                        try{await submit();}
                        catch(DeskError ex) when(Corrections.Fixable(j,ex)){
                            ct.ThrowIfCancellationRequested();
                            if(Job.Read(j.Dir)!=j)throw;
                            request=fixes.ReturnToRole(j,ex);
                            answerKey=pending?.Key;
                            Log("自动修正","已交回"+RoleLabel(role)+"补正。"+ex.Message);
                            continue;
                        }
                        return "READY";
                    }
                    var note=signal.Message!=""?signal.Message:lastPublic;
                    // Native turns sometimes link a proof in an untagged status
                    // update. Resolve the technical handoff before inferring a wait.
                    bool proofRequest=j.Phase=="LOCALIZE"&&signal.Code==""&&Regex.IsMatch(note,@"(?i)(?:请|等待|需要你|需要您).{0,60}(?:\.html?\b|校样|选字|回执)");
                    var repair=signal.Code!="USER_ACTION"&&rpc.LastToolError is {} err&&Corrections.Fixable(j,err)?err:null;
                    if(j.Phase=="LOCALIZE"&&j.DeskTools&&pending?.Optional!=false&&
                       (pending!=null||signal.Code!=""||proofRequest||repair!=null)){
                        var route=Corrections.Handoff(signal.Code,note,nativeQuestion||directQuestion,Desk.PendingProof(j),
                            repair!=null||rpc.WorkerFailed&&signal.Code=="BLOCKED",pending?.ForChief==true);
                        if(route==Corrections.Route.Operator&&pending?.ForChief==true){
                            // The chief has replaced that diagnostic with a live
                            // request. Never mark a human question as handled.
                            RecordAnswer(j,pending.Key);
                            pending=null;
                        }
                        if(route==Corrections.Route.Chief){
                            ct.ThrowIfCancellationRequested();
                            if(Job.Read(j.Dir)!=j)throw new DeskError("任务版本已变化，未继续处理。");
                            request=repair!=null?fixes.ReturnToRole(j,repair):fixes.TakeOver(pending?.Text??note);
                            answerKey=pending?.Key;
                            Log("自动修正",repair==null?"汉化主编接手排查，已保留本轮成品。":"已交回汉化主编补正。"+repair.Message);
                            continue;
                        }
                    }
                    bool requestedImage=RequestsCastImage(j,note);
                    if(requestedImage)note=EditorialQuestion(j,note);
                    if(pending is {Optional:true,ForChief:false}||pending==null&&requestedImage&&note==""){
                        if(signal.Code!="BLOCKED"&&!optionalRetried){
                            optionalRetried=true;
                            answerKey=pending?.Key;
                            Log("自动修正","头像可选，继续使用已有资料，不需要你补图。");
                            request=j.Phase=="READ"
                                ?"继续按已有资料整理其余人物和关系，遇到合适头像再补，没有就保留文字。请勿索要图片或来源页码。"
                                :"按定稿编排。无图人物只排文字，captions 用 []，不需要补图。请按原格式提交。";
                            continue;
                        }
                        reason=signal.Code=="BLOCKED"&&note!=""?note:"本岗尚未交稿。无需补图，可查看当前进度和已保存的资料。";
                    }else if(signal.Code=="USER_ACTION"||pending!=null||proofRequest){
                        var question=pending?.Text??note;
                        bool mentionsProof=Regex.IsMatch(question,@"(?i)\.html?\b|校样|选字|导出标记|保存方案");
                        html=j.Phase=="LOCALIZE"&&(mentionsProof||signal.Code=="USER_ACTION"&&pending==null&&signal.Message=="")&&await WaitForProof(j,startedAt,question);
                        if(!html&&pending==null&&question!=""){
                            try{SaveQuestion(j,question);pending=PendingQuestion(j);}
                            catch{Log("提示","问题已显示在这里，但无法在本岗保存副本。");}
                        }
                        asking=!html;
                        reason=question!=""?question:html?"等待校样回执。":"当前岗位未提供具体问题。可直接回复，请它说明需要确认的事项。";
                        if(signal.Code=="BLOCKED"&&note!=""&&note!=reason)reason=note+"\n"+reason;
                    }else if(signal.Code=="BLOCKED")reason=note!=""?note:"本岗暂时无法继续，请补充信息或停止运行。";
                    else if(!design&&!clarified){
                        clarified=true;
                        Log("自动修正","只收到了进度或缺少交稿状态，正在原会话中核对。");
                        request="上一轮没有明确交稿状态。按已有进度继续，已完成末行写 READY。等用户决定请说明具体问题并写 USER_ACTION，确实无法继续请说明原因并写 BLOCKED。不要重复已完成的操作。";
                        continue;
                    }else reason=note!=""?note:"本轮未返回文字，已保留会话。回复「继续」即可接着做。";
                }catch(DeskError ex){
                    if(disconnected!=""||context?.Stop==true||Job.Read(j.Dir)!=j)throw;
                    reason=ex.Message;
                }
                if(disconnected!="")throw new DeskError(disconnected);
                var reply=await Park(j,reason,html,ct,asking);
                fixes=new Corrections();clarified=optionalRetried=false;
                answerKey=pending?.Key;
                if(useCliTeam&&thread!=""&&(asking||html)){request=reply;continue;}
                request="上轮待处理事项（仅作为上下文）\n"+reason+"\n本轮用户回复或工作台回执\n"+reply+
                    (design?"\n请按答复更新并提交完整的 layout。":"");
            }
        }finally{active=null;owner=null;thread=turn="";}
    }
}
