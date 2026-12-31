namespace Shiba;

// Each logical thread has an independent tool closure, message meter, delivery scope and event stream.
// Only the initialized CLI transport and request-ID allocator belong to the parent.
internal sealed partial class Rpc {
    readonly Rpc? transport;
    readonly Dictionary<string,Rpc> children=new(StringComparer.Ordinal);
    readonly HashSet<string> retired=new(StringComparer.Ordinal);
    string boundThread="";
    bool shared,disconnected;
    // Coalesce simultaneous read-only CLI account queries. A later dispatch always gets a fresh read.
    readonly Dictionary<string,Task<JsonElement>> pendingReads=new(StringComparer.Ordinal);
    async Task<JsonElement> ReadTogether(string method,object args,CancellationToken ct){
        var key=method+" "+JsonSerializer.Serialize(args);
        if(pendingReads.TryGetValue(key,out var activeRead))return await activeRead.WaitAsync(ct);
        var read=Ask(method,args,ct);
        pendingReads[key]=read;
        try{return await read;}finally{pendingReads.Remove(key);}
    }

    Rpc(Rpc owner){
        if(owner.transport!=null||owner.closed||owner.disconnected||owner.boundThread==""||owner.profile!=null)
            throw new DeskError("当前 CLI 会话不可复用。");
        transport=owner;proc=owner.proc;owner.shared=true;
    }
    internal Rpc NewThread()=>new(this);
    internal void Bind(string threadId){
        if(transport==null){boundThread=threadId;return;}
        if(closed||transport.closed||transport.disconnected||boundThread!=""||threadId==""||threadId==transport.boundThread||
           transport.retired.Contains(threadId)||!transport.children.TryAdd(threadId,this))
            throw new DeskError("CLI 未分配独立的子会话。已停止本次派工。");
        boundThread=threadId;
    }
    Rpc? Recipient(JsonElement args){
        if(!shared)return this;
        var id=args.S("threadId");
        if(id==boundThread&&id!="")return this;
        return children.TryGetValue(id,out var slot)&&!slot.closed?slot:null;
    }
    void Deliver(string method,JsonElement args){
        if(method=="item/started"||method=="turn/started")Meter.Close();
        Notice?.Invoke(method,args);
        if(method=="turn/completed")Meter.Finish();
    }
    async Task Unsubscribe(string threadId){
        if(closed)return;
        try{await Ask("thread/unsubscribe",new{threadId},CancellationToken.None);}
        catch{ /* Stale IDs stay retired locally. The owning process releases every ephemeral thread on exit. */ }
    }
    void Detach(){
        var root=transport!;
        Tool=null;Notice=null;Lost=null;
        if(boundThread==""||!root.children.Remove(boundThread))return;
        root.retired.Add(boundThread);
        if(!root.closed&&!root.disconnected)_=root.Unsubscribe(boundThread);
    }
    void CloseChildren(string reason){
        foreach(var child in children.Values.ToArray()){
            if(!child.closed)child.Lost?.Invoke(reason);
            child.Dispose();
        }
    }
}
internal sealed partial class Engine {
    Rpc WorkerClient(Job j){
        // Standalone test doubles may only implement one thread. Real CLI sessions use native thread/start.
        if(j.DeskTools&&j.Phase=="LOCALIZE"&&j==owner&&active!=null&&ActiveApi==null&&Rpc.TestFile==null)
            return active.NewThread();
        return new Rpc(codex,j.Workspace,true,api:ActiveApi);
    }
}
