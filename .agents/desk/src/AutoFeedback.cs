namespace Shiba;

internal sealed partial class Engine {
    internal const string ReceiptNotice="校样回执已经交回，请读取本岗用户反馈并按回执继续。";
    readonly SemaphoreSlim feedbackGate=new(1,1);
    string FeedbackScript=>Combine(Root,".agents","desk","bin","feedback.py");
    internal static string WaitMarker(Job job)=>Combine(job.PartDir,".desk-await.json");
    internal async Task<bool> WaitForProof(Job job,DateTimeOffset began,string? message=null){
        await feedbackGate.WaitAsync();
        try{
            var args=new List<string>{"-B","-X","utf8",FeedbackScript,job.Stage,"--wait",began.ToUnixTimeSeconds().ToString()};
            if(message!=null){
                args.Add("--message");
                // Make an explicit cross-object link unambiguous even for identical filenames.
                if(job.ModelLed&&job.SplitEditors)
                    args.AddRange(Desk.LinkedProofs(job,message).Distinct(StringComparer.OrdinalIgnoreCase).Take(16));
            }
            var result=await Run(py,Root,args,CancellationToken.None,message);
            return result.Code==0&&int.TryParse(result.Out,out int n)&&n>0;
        }catch{return false;}
        finally{feedbackGate.Release();}
    }
    internal async Task<string> Receive(Job j,string page,string file,bool manual=false){
        await feedbackGate.WaitAsync();
        try{
            if(j.AtEnd||j.Phase!="LOCALIZE"||Job.Read(j.Dir)!=j)return "expired";
            var team=owner==j?active?.Team:null;
            var args=new List<string>{"-B","-X","utf8",FeedbackScript,j.Stage,page,file,manual?"--manual":"--auto"};
            if(team!=null)args.Add("--early");
            var r=await Run(py,Root,args,CancellationToken.None);
            if(r.Code==0&&r.Out.StartsWith("early ",StringComparison.Ordinal)){
                if(team!=null&&active?.Team==team&&owner==j&&team.RememberReceipt(r.Out[6..],page))return "early";
                return "saved";
            }
            return r.Code==0?r.Out:"invalid";
        }finally{feedbackGate.Release();}
    }
    public async Task<bool> Feedback(Job j,string page,string file)=>
        await Receive(j,page,file) is "saved" or "early" or "waiting" or "duplicate";
}

internal partial class Desk {
    readonly HashSet<Job> received=new();
    string AcceptReceipt(Job job,string status){
        if(job.AppBase&&status is "saved" or "early" or "waiting" or "duplicate")
            return "回执已保存到本稿。请在 Codex App 原对话中告诉主编读取「用户反馈」。";
        string message=status switch{
            "draft"=>"草稿仅保存在本机，选字完成后保存方案即可交回。",
            "duplicate"=>"这份反馈已交回，无需重复提交。",
            "other"=>"已保留导出文件。当前在等另一份校样，未自动交回。",
            "early"=>"已交回本岗。当前会话请求这份校样时会自动接收。",
            "expired"=>"任务或版本已变化，未交回。导出文件已保留。",
            "saved"=>"已交回本岗。当前没有匹配的等待请求，不自动启动任务。",
            "waiting"=>engine.WaitingFor(job)&&engine.WaitingForHtml?"已交回，正在继续原会话。":"已交回，"+(busy?"当前任务结束后自动继续。":!ready?"待 CLI 就绪后继续。":"正在继续汉化。"),
            _=>"未交回，请核对校样和稿次。导出文件已保留。"
        };
        if(status=="expired")return message;
        Activity(job,"反馈",message);
        if(status=="waiting"){
            received.Add(job);
            Dispatcher.BeginInvoke(new Action(ContinueWaiting));
        }
        return message;
    }
    void ContinueWaiting(){
        if(rollbackPending)return;
        if(busy&&running!=null&&engine.WaitingFor(running)&&engine.WaitingForHtml&&received.Remove(running)){
            try{if(File.Exists(Engine.WaitMarker(running)))engine.Wake(running,Engine.ReceiptNotice);}
            catch{Activity(running,"反馈","回执已保存，请手动回复以继续。");}
            return;
        }
        if(busy||checking||!ready||loginCts!=null)return;
        foreach(var job in received.ToArray()){
            received.Remove(job);
            try{
                if(Job.Read(job.Dir)!=job||!File.Exists(Engine.WaitMarker(job)))continue;
                _=ProcessJob(job,"resume");
                return;
            }catch{Activity(job,"反馈","反馈已保存，任务状态变化，请核对后手动继续。");}
        }
    }
    ReaderWindow MakeReader(Job? job,string file){
        var w=new ReaderWindow(engine,job,file);
        w.Report=AcceptReceipt;
        return w;
    }
}
