namespace Shiba;
internal sealed partial class Engine {
    sealed record PageBatch(string[] pages,string[] meta);
    // Background model work can overlap. Keep local GPU/CPU-heavy raster jobs single-file.
    readonly SemaphoreSlim rasterGate=new(1,1);
    readonly SemaphoreSlim dispatchGate=new(1,1);
    static bool ComplexLettering(JsonElement task){
        var flag=task.Get("complex").ValueKind;
        return flag switch {
            JsonValueKind.True=>true,JsonValueKind.False or JsonValueKind.Undefined=>false,
            _=>throw new DeskError("复杂拟声批次用 complex 布尔值，普通页省略。")
        };
    }
    async Task<string> TwoBatches(Job j,JsonElement assignments,CancellationToken ct){
        if(assignments.ValueKind!=JsonValueKind.Array||assignments.GetArrayLength()!=2)
            throw new DeskError("并行嵌字用 batches 传两组已定译稿与字体的独立正文页。");
        var tasks=assignments.EnumerateArray().ToArray();
        if(tasks.Any(t=>t.ValueKind!=JsonValueKind.Object||t.EnumerateObject().Count()!=(t.TryGetProperty("complex",out _)?3:2)||
            t.Get("files").ValueKind!=JsonValueKind.Array||t.Get("files").EnumerateArray().Any(v=>v.ValueKind!=JsonValueKind.String)||
            string.IsNullOrWhiteSpace(t.S("task"))||t.S("task").Length>16000))
            throw new DeskError("batches 的每组传 task、files。不要混入附页或校样请求。");
        var lists=tasks.Select(x=>x.Get("files").Deserialize<string[]>()!).ToArray();
        var flags=tasks.Select(ComplexLettering).ToArray();
        if(j!=Job.Read(j.Dir))throw new DeskError("任务已变更，未派工。");
        var raw=await InvokeTool(j,"汉化","split_scope","",JsonSerializer.Serialize(lists),[],ct);
        var plan=JsonSerializer.Deserialize<PageBatch[]>(raw);
        if(plan==null||plan.Length!=2||plan.Any(x=>x.pages.Length==0||x.meta.Length!=x.pages.Length))
            throw new DeskError("本批文件不完整，请核对清单。");
        Activity?.Invoke(j,"并行嵌字","两批独立处理 · "+string.Join("  /  ",plan.Select(p=>"第 "+string.Join("、",p.pages)+" 页")));
        async Task<string> RunOne(int i){
            var batch=plan[i];var pages=string.Join("、",batch.pages);
            string folder="回稿/嵌字/批次-"+Guid.NewGuid().ToString("N");
            string text=tasks[i].S("task")+"\n本次为正文独立批次，按已定译稿和字体制作。只在 "+folder+"/ 写本批回稿。以下是本批交付页号、文件和原图像素，无需另查 size。\n"+string.Join("\n",batch.meta);
            try{
                var result=await Worker(j,"嵌字",[..lists[i],folder],text,ct,complex:flags[i]);
                return "正文 "+pages+" · "+folder+"\n"+Fields.Brief(result,1300);
            }catch(OperationCanceledException){throw;}
            catch(Exception e){
                var reason=e is DeskError?Fields.Brief(e.Message,220):"本批未完成。请核对已存文件，按页补做。";
                Activity?.Invoke(j,"工具提示","嵌字 · 第 "+pages+" 页　"+reason);
                return "正文 "+pages+" 未完成　"+reason;
            }
        }
        var replies=await Task.WhenAll(RunOne(0),RunOne(1));
        ct.ThrowIfCancellationRequested();
        if(j!=Job.Read(j.Dir))throw new DeskError("任务已变更，未跨版本交回。");
        var all=plan.SelectMany(p=>p.pages).Select(int.Parse).ToArray();
        var report=await InvokeTool(j,"汉化","reviews","",JsonSerializer.Serialize(all),[],ct);
        return string.Join("\n",replies)+"\n两批实际成图和审校状态\n"+string.Join("\n",report.Split('\n').Take(5));
    }
}
