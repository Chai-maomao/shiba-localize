namespace Shiba;

// CLI sends cumulative snapshots within a thread, including its previous turns.
// An isolated RPC session owns exactly one thread. Store its latest snapshot once.
internal sealed class UsageBook {
    public sealed class Session {
        public string Role {get;set;}="";
        public string Model {get;set;}="";
        public string Requested {get;set;}="";
        public string Runtime {get;set;}="";
        public string Part {get;set;}="";
        public long Input {get;set;}
        public long Cached {get;set;}
        public long Output {get;set;}
        public long Reasoning {get;set;}
        public long Total {get;set;}
        public bool Pending {get;set;}
        public long LastInput {get;set;}
        public long PeakInput {get;set;}
        public int UsageUpdates {get;set;}
        public int ImageViews {get;set;}
        public long Window {get;set;}
        public int Compactions {get;set;}
    }
    public List<Session> Sessions {get;set;}=new();
    public bool EarlierUnknown {get;set;}
    bool writeError;
    static readonly Dictionary<string,UsageBook> cache=new(StringComparer.OrdinalIgnoreCase);
    static string Ledger(string dir)=>Combine(dir,".desk-usage.json");
    internal static string Report(string dir)=>Combine(dir,"Token 用量.txt");
    static void Write(string path,string content){
        var tmp=path+"."+Guid.NewGuid().ToString("N")+".tmp";
        File.WriteAllText(tmp,content);
        File.Move(tmp,path,true);
    }
    void Save(string dir){
        try{Write(Ledger(dir),JsonSerializer.Serialize(this));writeError=false;}
        catch{writeError=true;}
    }
    internal static void Start(string dir){
        var book=cache[dir]=new UsageBook();
        book.Save(dir);
    }
    static UsageBook Get(string dir){
        if(cache.TryGetValue(dir,out var book))return book;
        try{
            book=JsonSerializer.Deserialize<UsageBook>(File.ReadAllBytes(Ledger(dir)))!;
            if(book.Sessions.Any(x=>x==null||x.Total<0))throw new InvalidDataException();
        }catch{book=new UsageBook{EarlierUnknown=true};}
        return cache[dir]=book;
    }
    internal static long Total(string dir)=>Get(dir).Sessions.Sum(x=>x.Total);
    internal static string Reported(JsonElement details){
        var model=details.S("model");
        var effort=details.S("reasoningEffort");
        if(model==""&&effort=="")return "无模型或强度信息";
        return (model==""?"模型未知":model)+" · "+(effort==""?"强度未知":effort);
    }
    internal static void Watch(Rpc rpc,Job job,string id,string role,string model,Action<long> log,
                               string requested="",string runtime=""){
        var book=Get(job.Dir);
        var row=new Session{Role=role,Model=model,Requested=requested,Runtime=runtime,Part=job.ModelLed?job.Part:""};
        string turn="";
        bool seen=false;
        rpc.Notice+=(method,p)=>{
            if(p.S("threadId")!=id)return;
            // Count observed events only. Never open the image, collect paths, or
            // trigger extra writes or model turns to obtain these diagnostics.
            if(job.ModelLed&&method=="item/started"&&p.Get("item").S("type")=="imageView")
                row.ImageViews++;
            if(job.DeskTools&&method=="item/completed"&&p.Get("item").S("type")=="contextCompaction"){
                row.Compactions++;book.Save(job.Dir);
            }
            if(method is not ("turn/started" or "thread/tokenUsage/updated"))return;
            if(!seen){book.Sessions.Add(row);seen=true;row.Pending=true;}
            if(method=="turn/started"){
                turn=p.Get("turn").S("id");
                row.Pending=true;
                book.Save(job.Dir);
                return;
            }
            var snap=p.Get("tokenUsage");
            var usage=snap.Get("total");
            long Count(string key){
                var n=usage.Get(key);
                return n.ValueKind==JsonValueKind.Number&&n.TryGetInt64(out var v)&&v>0?v:0;
            }
            var total=Count("totalTokens");
            if(total<=row.Total)return;
            if(job.ModelLed)row.UsageUpdates++;
            if(job.DeskTools){
                if(snap.Get("last").Get("inputTokens") is {ValueKind:JsonValueKind.Number} input&&input.TryGetInt64(out var amount)&&amount>0){
                    row.LastInput=amount;
                    row.PeakInput=Math.Max(row.PeakInput,amount);
                }
                if(snap.Get("modelContextWindow") is {ValueKind:JsonValueKind.Number} window&&window.TryGetInt64(out var cap)&&cap>0)
                    row.Window=cap;
            }
            rpc.Meter.Add(total-row.Total);
            row.Input=Count("inputTokens");row.Output=Count("outputTokens");
            row.Cached=Count("cachedInputTokens");row.Reasoning=Count("reasoningOutputTokens");
            row.Total=total;
            if(turn==""||p.S("turnId")==""||turn==p.S("turnId"))row.Pending=false;
            book.Save(job.Dir);
            log(Total(job.Dir));
        };
    }
    string Caption(){
        var pending=Sessions.Count(x=>x.Pending||x.Total==0);
        var total=Sessions.Sum(x=>x.Total);
        if(total==0)return "项目用量暂无数据，CLI 未返回可用统计。";
        return (EarlierUnknown||pending>0?"已记录":"项目合计")+$" {total:N0} tokens"+
            (EarlierUnknown||pending>0?"（统计不完整）":"")+(writeError?"　记录未能保存":"");
    }
    internal static string Summary(string dir)=>Get(dir).Caption();
    internal static string ByRole(string dir){
        var book=Get(dir);
        return string.Join("\n",new[]{book.Caption()}.Concat(book.Sessions.GroupBy(x=>x.Role)
            .Select(g=>$"{Engine.RoleLabel(g.Key)}　{g.Sum(x=>x.Total):N0} tokens")));
    }
    internal static string Context(Job job){
        var rows=Get(job.Dir).Sessions;
        var role=job.Phase switch{"SCOPE"=>"调度","READ"=>"整理","DESIGN"=>"制页","SPLIT"=>"分段","MERGE"=>"收尾","LOCALIZE"=>"汉化",_=>""};
        var entry=rows.LastOrDefault(x=>x.Role==role&&(x.Part==job.Part||string.IsNullOrEmpty(x.Part)));
        if(entry==null)return "这一阶段暂无独立会话的上下文数据。";
        var info=new List<string>{Engine.RoleLabel(role)+"最近一次会话"};
        if(entry.Runtime!="")info.Add(entry.Runtime);
        if(entry.Requested!="")info.Add("派工配置 "+entry.Requested);
        info.Add((entry.Requested==""?"":"CLI 上报 ")+entry.Model);
        info.Add(entry.LastInput>0?$"最近请求输入 {entry.LastInput:N0} tokens":"未单独上报最近请求的输入量");
        if(entry.PeakInput>0)info.Add($"单次输入峰值 {entry.PeakInput:N0} tokens");
        info.Add(entry.Window>0?$"上报窗口 {entry.Window:N0} tokens":"未上报窗口上限");
        if(entry.Compactions>0)info.Add($"记录到 {entry.Compactions} 次上下文压缩");
        info.Add("项目累计用量包括多次请求，无法据此推算剩余上下文。");
        return string.Join("\n",info);
    }
    internal static string Finish(string dir){
        var book=Get(dir);
        book.Save(dir);
        var rows=book.Sessions;
        var report=new StringBuilder().AppendLine(book.Caption()).AppendLine()
            .AppendLine($"输入 {rows.Sum(x=>x.Input):N0}，其中缓存输入 {rows.Sum(x=>x.Cached):N0}")
            .AppendLine($"输出 {rows.Sum(x=>x.Output):N0}，CLI 报告的推理用量 {rows.Sum(x=>x.Reasoning):N0}")
            .AppendLine().AppendLine("按岗位和模型统计");
        foreach(var g in rows.GroupBy(x=>(x.Role,x.Model)))
            report.AppendLine($"{g.Key.Role}　{g.Key.Model}　{g.Count()} 次会话　{g.Sum(x=>x.Total):N0} tokens");
        if(rows.Any(s=>s.UsageUpdates>0)){
            report.AppendLine().AppendLine("CLI 协作明细（仅列有分项记录的会话，更新次数按累计用量增长计）");
            foreach(var s in rows.Where(s=>s.UsageUpdates>0)){
                var peak=s.PeakInput>0?s.PeakInput.ToString("N0"):"未上报";
                var heading=Engine.RoleLabel(s.Role)+(string.IsNullOrEmpty(s.Part)?"":" · "+s.Part);
                if(s.Runtime!="")heading+="　"+s.Runtime;
                if(s.Requested!="")heading+="　派工配置 "+s.Requested;
                report.AppendLine(heading+"　CLI 上报 "+s.Model);
                report.AppendLine($"  新增输入 {Math.Max(0,s.Input-s.Cached):N0}　缓存输入 {s.Cached:N0}　输出 {s.Output:N0}　单次输入峰值 {peak}　看图 {s.ImageViews}　用量更新 {s.UsageUpdates}　压缩 {s.Compactions}");
            }
        }
        if(book.EarlierUnknown)report.AppendLine("早期用量记录缺失，只统计已有记录。");
        foreach(var s in rows.Where(x=>x.Pending||x.Total==0))
            report.AppendLine($"{s.Role} 的一次会话缺少最终用量，只计已收到的数据。");
        report.AppendLine().AppendLine("累计本任务所有版本、续跑、重试与返修。每个独立会话只计最后一份有效的 CLI 累计值。缓存和推理数字不另外相加。此处不计算账户费用。");
        try{Write(Report(dir),report.ToString());}catch{return book.Caption()+"　明细保存失败";}
        return book.Caption();
    }
}
