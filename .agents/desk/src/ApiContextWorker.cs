namespace Shiba;

internal sealed partial class Engine {
    readonly List<(Job Job,ApiContext Context)> apiSessions=new();
    internal string ApiContextStatus(Job job)=>job.DeskTools&&ActiveApi!=null
        ?string.Join("\n",apiSessions.Where(x=>x.Job==job).Select(x=>x.Context.Status())):"";

    ApiContext CreateContext(Rpc rpc,Job job,string role){
        var context=new ApiContext(role,message=>Activity?.Invoke(job,"上下文",RoleLabel(role)+" · "+message),
            item=>apiSessions.Remove((job,item)));
        rpc.Context=context;apiSessions.Add((job,context));
        return context;
    }
    void CheckApiContinuation(Job job,ApiProfile? provider){
        if(!job.DeskTools||provider==null||ActiveApi!=provider||ApiBroken)
            throw new DeskError("自定义 API 已更改，已停止自动交接。");
        try{if(Job.Read(job.Dir)==job)return;}catch{}
        throw new DeskError("任务版本或阶段已变更，已停止自动交接。");
    }

    // Per-dispatch state only. A worker must retain its original role, file grant and tool set.
    async Task<string> ApiWorker(Rpc rpc,Job j,string role,string[] files,string request,string instructions,
        string model,string? effort,bool custom,CancellationToken ct,bool insertWorker){
        if(!j.DeskTools||ActiveApi==null||!WorkerRoles.Contains(role)||insertWorker&&role!="嵌字")
            throw new DeskError("本次派工未授权自定义 API 会话。");
        var provider=ActiveApi;
        using var context=CreateContext(rpc,j,role);
        var done=new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
        string id="",last="";
        void Notice(string method,JsonElement p){
            if(!context.Notice(method,p))return;
            if(method=="item/completed"&&p.Get("item").S("type")=="agentMessage"){
                last=p.Get("item").S("text");
                if(!ApiContext.IsHandoff(last))ModelReply(rpc,j,role,Fields.Brief(last,1500));
            }
            if(method=="turn/completed"){
                var turn=p.Get("turn");
                if(turn.S("status")=="completed")done.TrySetResult(last);
                else done.TrySetException(new DeskError(rpc.ErrorText(turn.Get("error").S("message"))));
            }
        }
        async Task<string> Send(string text){
            last="";
            done=new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
            await rpc.Ask("turn/start",new{threadId=id,input=Input(text),model,effort=ApiProfile.WireEffort(effort)},ct);
            return await done.Task.WaitAsync(ct);
        }
        async Task<string> Open(){
            ct.ThrowIfCancellationRequested();
            if(id!=""){
                CheckApiContinuation(j,provider);
                rpc=await context.Fresh(rpc,codex,j.Workspace,provider!,ct);
                CheckApiContinuation(j,provider);
            }
            rpc.Lost+=e=>done.TrySetException(new DeskError(e));
            rpc.Notice+=Notice;
            return id=await OpenIsolated(rpc,j,j.Workspace,role,instructions+ApiContext.Rules,files,model,effort,false,ct,custom,insertWorker);
        }
        context.Bind(await Open());
        var response=await context.Run(request+"\n本次文件\n"+string.Join("\n",files),Send,Open,ct);
        return WorkerReport(j,role,response,insertWorker);
    }
}
