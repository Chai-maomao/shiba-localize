namespace Shiba;

internal sealed partial class Engine {
    // A job has a single editor and two independent review scopes. Extra tool calls for the same
    // batch wait for the receipts, then recheck their content hashes before opening any sessions.
    readonly SemaphoreSlim pairGate=new(1,1);
    internal sealed record ReviewWork(int[] pages,string[] files);
    async Task<string> PairedReview(Job job,string body,CancellationToken ct){
        using var data=ParseAssignment(body);
        if(data.RootElement.ValueKind!=JsonValueKind.Object||data.RootElement.EnumerateObject().Count()!=1||
           data.RootElement.Get("pages").ValueKind!=JsonValueKind.Array)
            throw new DeskError("双岗校对只传正文页号数组，如 {\"pages\":[1,2]}。");
        var pages=data.RootElement.Get("pages").GetRawText();
        await pairGate.WaitAsync(ct);
        try{
            if(Job.Read(job.Dir)!=job)throw new DeskError("任务阶段已变更，请核对当前版次。");
            var raw=await InvokeTool(job,"汉化","review_plan","",pages,[],ct);
            var plan=JsonSerializer.Deserialize<Dictionary<string,ReviewWork>>(raw);
            string[] roles=["原文校对","版面校对"];
            if(plan==null||roles.Any(r=>!plan.ContainsKey(r)))throw new DeskError("未收到完整的校对范围。");
            var todo=roles.Where(role=>plan[role].pages.Length>0).ToArray();
            foreach(string role in todo){
                var work=plan[role];
                if(work.files.Length==0||work.files.Any(f=>string.IsNullOrEmpty(f)||
                   !new[]{"原稿/","工程/","交付/zh-cn/"}.Any(x=>f.StartsWith(x,StringComparison.Ordinal))))
                    throw new DeskError("缺少本批正文授权，请核对页序后再派工。");
            }
            if(todo.Length==2)Activity?.Invoke(job,"审校",$"并行校对 · 原文 {plan[roles[0]].pages.Length} 页，版面 {plan[roles[1]].pages.Length} 页。");
            else Activity?.Invoke(job,"审校",todo.Length==0?"已核对两岗回执，本批无需重复派工。":"只补派"+todo[0]+"，另一岗回执仍然有效。");
            async Task<string> ReviewOne(string role){
                var work=plan[role];
                var request="请独立审校正文页号 "+JsonSerializer.Serialize(work.pages)+"。按交付页号进行 blind、compare、record。";
                try{
                    var result=await Worker(job,role,work.files,request,ct);
                    return role+"　"+Fields.Brief(result,700);
                }catch(OperationCanceledException){throw;}
                catch(Exception ex){
                    string reason=ex is DeskError?Fields.Brief(ex.Message,150):"会话未完成，已保留另一岗回执。";
                    Activity?.Invoke(job,"工具提示",role+" · "+reason);
                    return role+" 未完成　"+reason;
                }
            }
            var messages=await Task.WhenAll(todo.Select(ReviewOne));
            ct.ThrowIfCancellationRequested();
            if(Job.Read(job.Dir)!=job)throw new DeskError("任务阶段已变更，未向其他版本交回结果。");
            var report=await InvokeTool(job,"汉化","reviews","",pages,[],ct);
            var summary=string.Join("\n",report.Split('\n').Where(x=>roles.Any(r=>x.StartsWith(r+" 已核",StringComparison.Ordinal))));
            Activity?.Invoke(job,"审校","本批回执\n"+summary);
            return "本批实际回执（未核不计通过）\n"+report+(messages.Length>0?"\n"+string.Join("\n",messages):"");
        }finally{pairGate.Release();}
    }
    static JsonDocument ParseAssignment(string body){
        try{return JsonDocument.Parse(body);}
        catch(JsonException){throw new DeskError("派工 body 应为 JSON 对象。请核对双引号、括号和页号数组。");}
    }
}
