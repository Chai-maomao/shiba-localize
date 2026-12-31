namespace Shiba;

internal sealed partial class Engine {
    public async Task<Job> Boundary(Job job,string command){
        await feedbackGate.WaitAsync();
        try{
            if(Job.Read(job.Dir)!=job)throw new DeskError("任务状态已变化，请刷新后重新确认。");
            var r=await Run(py,Root,["-B","-X","utf8",Combine(GetDirectoryName(Flow)!,"cast_rollback.py"),
                job.Dir,command,job.Phase,job.Version.ToString(),job.Epoch],CancellationToken.None);
            if(r.Code!=0)throw new DeskError(r.Out switch{
                "OLD_VERSION"=>"任务状态已变化，请刷新后重新确认。",
                "MISSING_CHECKPOINT"=>"此版本未保留整理人物阶段的原始稿，无法还原。",
                "BUSY"=>"任务正在写入，请稍后重试。",
                "INSERT_CHANGED"=>"日文合刊已被改动，无法恢复原始交接文件。",
                _=>"无法切换阶段，请检查任务文件是否缺失或被占用。"});
            var next=Job.Read(job.Dir);
            if(next.Phase=="DONE")Activity?.Invoke(next,"项目结算",UsageBook.Finish(next.Dir));
            return next;
        }finally{feedbackGate.Release();}
    }
}

internal sealed class RollbackPrompt:Window {
    internal readonly CheckBox Consent=new(){Content="我知道自己在干什么",Margin=Gap(top:20,bottom:24),FontSize=15};
    internal readonly Button Next;
    internal bool FinalStep{get;private set;}
    public RollbackPrompt(Window owner,string from,string target,string effect,bool active){
        Owner=owner;Title="回退阶段";WindowStartupLocation=WindowStartupLocation.CenterOwner;
        ResizeMode=ResizeMode.NoResize;Width=468;SizeToContent=SizeToContent.Height;
        Background=ColorOf(Paper);FontFamily=owner.FontFamily;ShowInTaskbar=false;
        var heading=T("回到「"+target+"」末尾？",20,Ink,true);
        var note=T((active?"将先停止正在运行的任务。":"")+"将清空目标节点之后的对话上下文。"+effect+
            "旧文件移入任务目录的「回退存档」，不会自动重跑。",14);
        note.TextWrapping=TextWrapping.Wrap;note.Margin=Gap(top:14,bottom:14);note.LineHeight=23;
        var warning=T("已消耗的 Token 不会退回。重新制作会再次消耗额度。",14,Rose,true);
        warning.TextWrapping=TextWrapping.Wrap;
        var back=ButtonFor("取消",()=>DialogResult=false);back.IsCancel=true;back.Margin=Gap(right:10);
        var next=ButtonFor("下一步",()=>{},true);Next=next;next.IsEnabled=false;
        Consent.Checked+=(_,_)=>next.IsEnabled=true;
        Consent.Unchecked+=(_,_)=>next.IsEnabled=false;
        next.Click+=(_,_)=>{
            if(Consent.IsChecked!=true)return;
            if(FinalStep){DialogResult=true;return;}
            FinalStep=true;
            heading.Text="最后确认";
            note.Text="将从「"+from+"」回到「"+target+"」末尾。\n"+effect+"确认后当前会话无法恢复。";
            next.Content="确认回退";next.Background=ColorOf(Rose);next.BorderBrush=ColorOf(Rose);
            back.Focus();
        };
        var row=Row(back,next);row.HorizontalAlignment=HorizontalAlignment.Right;
        var content=Stack(heading,note,warning,Consent,row);content.Margin=new(24);Content=content;
    }
}

internal partial class Desk {
    bool rollbackPending;
    static string StageTitle(string stage)=>stage=="REVIEW"?"作者定稿":Engine.StageNames[stage];
    static string[] StageOrder(Job job)=>job.Mode switch{
        "full" when job.SplitEditors=>["SCOPE","READ","REVIEW","DESIGN","SPLIT","LOCALIZE","MERGE","DONE"],
        "localize" when job.SplitEditors=>["SCOPE","SPLIT","LOCALIZE","MERGE","DONE"],
        "md"=>["SCOPE","READ","DONE"],"ja"=>["SCOPE","READ","REVIEW","DESIGN","DONE"],
        "localize"=>["SCOPE","LOCALIZE","DONE"],_=>["SCOPE","READ","REVIEW","DESIGN","LOCALIZE","DONE"]};
    static string[] Affected(Job j,string target){
        var stages=StageOrder(j);
        int end=Array.IndexOf(stages,j.Phase),start=Array.IndexOf(stages,target);
        return start<0||end<=start?[]:stages[(start+1)..(end+1)];
    }
    async Task Rollback(Job j,string target,Window? history=null){
        if(history!=null){
            if(current is not Job active||active.Dir!=j.Dir||active.Version!=j.Version||active.Epoch!=j.Epoch){
                MessageBox.Show(history,"当前任务或版本已变化。请重新打开节点回看。",Title);return;
            }
            j=active;
        }
        if(rollbackPending||busy&&(running!=j||cancel==null)){
            if(history!=null)MessageBox.Show(history,"工作台正在切换任务，请稍后再试。",Title);
            return;
        }
        var affected=Affected(j,target);
        if(affected.Length==0)return;
        rollbackPending=true;
        // Keep the WPF owner available for activation while its child windows close.
        var locked=new List<UIElement>();
        void LockBody(Window? w){
            if(w?.Content is UIElement body&&body.IsEnabled){body.IsEnabled=false;locked.Add(body);}
        }
        WindowState? returnToDesk=null;
        var effect="将撤回「"+string.Join("、",affected.Select(StageTitle))+"」。"+(target switch{
            "SCOPE"=>j.Mode=="localize"?"保留原稿，再次汉化将从头开始。":"保留原稿，再次整理将从头开始。",
            "READ"=>"恢复整理岗提交的人物稿和头像。",
            "REVIEW"=>"保留人物稿，再次确认后可重新制页。",
            "DESIGN"=>j.Mode=="ja"?"保留日文合刊，撤回结算。":"保留日文合刊，原校样回执将失效。",
            _=>"保留已完成的成果，撤回结算。"});
        try{
            var dialog=new RollbackPrompt(history??this,StageTitle(j.Phase),StageTitle(target),effect,busy);
            if(dialog.ShowDialog()!=true)return;
            if(current!=j||Job.Read(j.Dir)!=j||busy&&running!=j)throw new DeskError("确认期间任务已变化，未执行回退。");
            LockBody(this);LockBody(history);
            if(busy){
                cancel?.Cancel();
                while(busy)await Task.Delay(80);
            }
            if(current!=j)throw new DeskError("阶段已经变化，未执行回退。");
            var next=await engine.Boundary(j,"to-"+target);
            received.RemoveWhere(old=>old.Dir==j.Dir);
            foreach(var phase in affected)ForgetStage(j with{Phase=phase});
            current=next;
            var views=OwnedWindows.OfType<Window>().Where(w=>w.Tag is HistoryTarget t&&t.JobDir==j.Dir)
                .Concat(Application.Current.Windows.OfType<ReaderWindow>().Where(w=>w.BelongsTo(j))).ToArray();
            // Never raise the desk if the user switched apps, hid or minimized it while we waited.
            if(IsVisible&&WindowState!=WindowState.Minimized&&(IsActive||views.Any(w=>w.IsActive)))returnToDesk=WindowState;
            foreach(var view in views.OrderBy(w=>w.IsActive))view.Close();
        }catch(Exception ex){
            MessageBox.Show(history is {IsVisible:true}?history:this,ex is DeskError?ex.Message:"无法回退，请检查阶段文件是否可用。",Title);
        }finally{
            foreach(var body in locked)body.IsEnabled=true;
            rollbackPending=false;
            if(locked.Count!=0)Draw();
            if(returnToDesk is WindowState prior&&IsVisible){
                if(WindowState==WindowState.Minimized)WindowState=prior;
                if(!IsActive)Activate();
            }
            if(received.Count>0)ContinueWaiting();
        }
    }
}
internal sealed partial class ReaderWindow {
    internal bool BelongsTo(Job j)=>page.StartsWith(j.Dir+DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase);
}
