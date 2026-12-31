namespace Shiba;
internal partial class Desk {
    Job? running;
    readonly Dictionary<string,string> notices=new();
    string Duration()=> "已运行 "+(DateTime.Now-began).ToString(@"hh\:mm\:ss");
    void Open(string path,bool edit=false){
        try{
            if(edit){
                var p=new ProcessStartInfo(Combine(Environment.SystemDirectory,"notepad.exe")){UseShellExecute=false};
                p.ArgumentList.Add(path);Process.Start(p);
            }else{
                if(!Directory.Exists(path))throw new FileNotFoundException();
                Process.Start(new ProcessStartInfo(path){UseShellExecute=true});
            }
        }catch{MessageBox.Show(this,"无法打开文件或目录，请检查它是否已移动。",Title);}
    }
    void WriteReply(Job j){
        var dest=Combine(j.Stage,"答复.txt");
        try{if(!File.Exists(dest))using(File.Create(dest)){} Open(dest,true);}
        catch{MessageBox.Show(this,"无法创建答复文件。",Title);}
    }
    void JobPage(Job j){
        bool active=busy&&running?.Dir==j.Dir;
        var focused=focusJobs.Contains(j.Dir);
        var label=TaskHeading(j,focused);
        visible=j.Dir;var body=Stack(j.AppBase?label:Layer(label,HeaderTools(j)),Info(Engine.Modes[j.Mode]+(j.Mode is "full" or "localize"?(j.TranslateCover?"　翻译封面":"　保留原封面")+(j.TranslateSfx?"　翻译拟声词":"　保留拟声词"):"")+"　"+Directory.GetCreationTime(j.Dir).ToString("yyyy.MM.dd HH:mm")+"　"+(j.Version>0?"第 "+j.Version+" 版":"")));
        var phases=StageOrder(j);
        var timeline=new System.Windows.Controls.Primitives.UniformGrid{Rows=1,Margin=Gap(top:15,bottom:14)};
        var step=Array.IndexOf(phases,j.Phase);
        for(int i=0;i<phases.Length;i++){
            var stage=phases[i];
            var caption=T(stage=="REVIEW"?"作者定稿":Engine.StageNames[stage],13,i<=step?Accent:Gray,i==step);
            caption.HorizontalAlignment=HorizontalAlignment.Center;caption.Margin=Gap(top:8);
            var line=new Border{Height=2,Background=ColorOf(i<step||j.Phase=="DONE"?Accent:BorderColor),Margin=new(i==0?45:0,0,i==phases.Length-1?45:0,0)};
            var dot=StepDot(i+1,i<step||j.Phase=="DONE",i==step);
            var node=Stack(Layer(line,dot),caption);
            timeline.Children.Add(j.AppBase?node:ReviewStep(j,stage,node,i<=step));
        }
        if(!focused)body.Children.Add(timeline);
        else body.Children[1].Visibility=Visibility.Collapsed;
        if(j.AppBase){AppPage(j,body);return;}
        var message=notices.GetValueOrDefault(j.Dir,"");
        bool waiting=engine.WaitingFor(j);
        var last=active||message!=""?null:ReadCheckpoint(j);
        bool proof=waiting?engine.WaitingForHtml:!active&&PendingProof(j);
        var saved=active?null:Engine.PendingQuestion(j,includeOptional:true);
        bool optional=saved?.Optional==true;
        var pending=optional?null:saved;
        var question=waiting?engine.StandbyNotice:pending?.Text??"";
        bool asking=waiting?engine.WaitingForAnswer:!proof&&pending!=null;
        var heading=T((proof?"等校样回执 · ":asking?"待你回复 · ":waiting?"待机 · ":active?"正在执行　":optional?"可继续 · ":last!=null?last.Caption+" · ":"")+j.Progress,focused?14:19,Accent,true);
        var detail=j.Phase switch{
            "DONE"=>"成果已单独保存。打开下方目录即可查看。",
            "REVIEW"=>"请打开人物稿，核对姓名、头像、人物关系和插页位置。保存改动后点击「确认定稿」，将按当前内容制作新版本。",
            "SCOPE"=>"基座确认调度规则后自动派工，不接触原稿。",
            "READ"=>"整理人物简介、人物关系和可用头像。没有合适头像的人物会保留文字介绍。",
            "DESIGN"=>"按定稿的人物资料制页，插页位置以人物稿为准。",
            "SPLIT"=>"分段岗正在整理分稿和附页。",
            "MERGE"=>"收尾岗正在恢复原书顺序、整理文件和核对阅读包。",
            _=>"汉化主编独立处理原稿。需要你选字或补充资料时，工作台会暂停并提醒。"};
        var box=Stack(heading);
        if(last!=null&&question==""&&!proof)box.Children.Add(Info(LastRunLine(j,last)));
        known=null;
        if(question!=""||proof){
            box.Children.Clear();
            var row=new DockPanel();
            void Quick(string name,Action action,bool main){
                var button=ButtonFor(name,action,main,!main);
                button.MinHeight=30;button.Padding=new(12,4,12,4);button.IsEnabled=!main||!busy||active;
                DockPanel.SetDock(button,Dock.Right);row.Children.Add(button);
            }
            if(proof)Quick("查看校样",()=>ShowTab(j,"HTML 校样"),true);
            else Quick("回复",()=>FocusReply(j),true);
            if(question.Length>65||question.Count(c=>c=='\n')>=2)
                Quick("查看全文",()=>ReadQuestion(j,question,proof),false);
            row.Children.Add(heading);box.Children.Add(row);
            if(question!=""){
                var prompt=MessageText(j,question,Ink,15);
                prompt.MaxHeight=focused?72:94;prompt.VerticalScrollBarVisibility=ScrollBarVisibility.Auto;
                prompt.Margin=Gap(top:5);box.Children.Add(prompt);
            }
            if(FolderLinks(j,question,true) is { } jump)box.Children.Add(jump);
            box.Children.Add(Info(proof?"在校样中保存方案或导出标记，工作台会自动交回。":
                waiting?"在下方直接回复，继续本次对话。":"回复后将用已保存的文件继续本岗工作。"));
        }else if(active){
            elapsed=Info(Duration());elapsed.HorizontalAlignment=HorizontalAlignment.Right;elapsed.Margin=Gap();
            box.Children.Clear();box.Children.Add(Layer(heading,elapsed));
            stageDetail=Info(progress.GetValueOrDefault(j.Dir,detail));stageDetail.MaxHeight=44;
            box.Children.Add(stageDetail);
            known=new ProgressBar{Height=4,Foreground=ColorOf(Accent),Background=ColorOf("#D6E4DF"),BorderThickness=new(0),Margin=Gap(top:9)};
            SetProgress(j);box.Children.Add(known);
        }else if(j.AtEnd&&message=="")box.Children.Add(Info("已停在「"+StageTitle(j.Phase)+"」末尾。"+(j.Phase=="REVIEW"?"请核对人物稿，确认后再制页。":"继续后进入「"+StageTitle(j.ResumePhase)+"」。")));
        else if(message!=""){
            var tip=Info(message,true);tip.MaxHeight=49;tip.ToolTip=message;box.Children.Add(tip);
            if(FolderLinks(j,message,true) is { } jump)box.Children.Add(jump);
        }
        else if(j.Phase is "REVIEW" or "DONE")box.Children.Add(Info(j.Phase=="DONE"?UsageBook.Summary(j.Dir):detail));
        else if(saved?.ForChief==true)box.Children.Add(Info("继续后由汉化主编接手处理。\n"+saved.Text));
        else if(optional)box.Children.Add(Info("之前的补图请求无需回复。点击「从已存文件继续」，可沿用已有资料。"));
        else if(last!=null)box.Children.Add(Info(last.State=="standby"?"上一会话已结束。请先查看工作动态里的问题，回复后将新开本岗会话。":"上一会话已结束。继续时会新开本岗会话，沿用已保存的文件，可能消耗额度。"));
        else box.Children.Add(Info("当前未运行。点击继续，使用此阶段已保存的文件。"));
        if(j.Phase=="DESIGN"&&!j.AtEnd){
            var lastTrial=LatestTrial(j);
            if(lastTrial!=null){
                var open=ButtonFor("查看最近未通过的试排 ↗",()=>ViewProof(null,lastTrial),false,true);
                open.HorizontalAlignment=HorizontalAlignment.Left;open.Padding=Gap(top:4,bottom:4);open.MinHeight=29;
                box.Children.Add(open);
            }
        }
        if(focused&&active&&!waiting&&stageDetail!=null)stageDetail.Visibility=Visibility.Collapsed;
        var banner=Box(box,Light,"Transparent",10,focused?8:13);
        if(focused)banner.Margin=Gap(top:5);
        body.Children.Add(banner);
        var dock=new DockPanel();
        DockPanel.SetDock(body,Dock.Top);dock.Children.Add(body);
        var workspace=Workspace(j,active);
        // file commands live in the task tab
        var actions=new DockPanel{Margin=Gap(top:8),LastChildFill=false};
        void Add(string name,Action run,bool major=false,bool right=true){
            var b=ButtonFor(name,run,major);b.Height=43;b.IsEnabled=!busy||active&&cancel!=null;b.Margin=Gap(right:8);
            DockPanel.SetDock(b,right?Dock.Right:Dock.Left);actions.Children.Add(b);
        }
        if(active){
            Add(cancel==null?"更新中…":waiting?"结束会话":"停止运行",Stop);
        }
        else{
            if(j.Phase=="REVIEW"){Add("确认定稿并继续",()=>_=ProcessJob(j,"approve"),true);Add("编辑人物稿",()=>Open(j.Markdown,true),false,false);}
            else if(j.AtEnd)Add(j.ResumePhase=="DONE"?"确认完成":"继续到"+StageTitle(j.ResumePhase),()=>_=ProcessJob(j,"continue"),true);
            else if(j.Phase=="DONE")Add("新建任务",()=>{source="";error="";current=null;translateCover=false;translateSfx=true;Draw();},true);
            else if(proof)Add("继续运行",()=>_=ProcessJob(j,"resume"));
            else if(pending!=null){
                if(Engine.SavedReply(j,pending)!=null)Add("发送已存答复",()=>_=ProcessJob(j,"resume"),true);
            }
            else Add(last!=null||optional?"从已存文件继续":"继续运行",()=>_=ProcessJob(j,"resume"),true);
            if(!j.AtEnd&&j.Mode is "full" or "ja" && j.Phase is "DONE" or "DESIGN" or "SPLIT" or "LOCALIZE" or "MERGE")
                Add("重新编辑人物稿",()=>_=ProcessJob(j,"reopen"),false,false);
        }
        if(step>0)Add("回退阶段",()=>_=Rollback(j,phases[step-1]));
        DockPanel.SetDock(actions,Dock.Bottom);dock.Children.Add(actions);dock.Children.Add(workspace);page.Content=dock;
    }
    UIElement FileLinks(Job j,bool active){
        if(j.DeskTools)return GroupedFiles(j,active);
        var body=new StackPanel();
        var buttons=new WrapPanel();
        void Link(string name,string path,bool edit=false){
            if(edit?!File.Exists(path):!Directory.Exists(path))return;
            var b=IconButton(edit?"\uE70F":"\uE8B7",name,()=>Open(path,edit));b.Margin=Gap(bottom:9,right:10);buttons.Children.Add(b);
        }
        
        if(j.Phase is "REVIEW" or "DONE")Link(j.Phase=="DONE"&&j.Mode!="md"?"查看人物稿":"编辑人物稿",j.Markdown,true);
        if(j.Phase=="DONE")Link("Token 用量",UsageBook.Report(j.Dir),true);
        if(j.Phase=="REVIEW")Link("头像",Combine(j.Dir,"A","avatars"));
        if(j.Version>0){
            Link("日文附页",Combine(j.Edition,"B","pages"));Link("日文合刊",Combine(j.Edition,"日文合刊"));
            Link("汉化交付",Combine(j.Workspace,"交付"));
            Link("审校记录",Combine(j.Workspace,"校对台账"));
            foreach(var name in new[]{"原文校对","版面校对"})Link(name,Combine(j.Workspace,"回稿",name));
            Link("主编说明",Combine(j.Workspace,"开工说明.txt"),true);
        }
        if(!active&&!j.AtEnd&&j.Phase is "READ" or "DESIGN" or "SPLIT" or "LOCALIZE" or "MERGE"){
            if(Engine.PendingQuestion(j)!=null&&!PendingProof(j)){
                Link("查看本岗问题",Combine(j.Stage,"待确认.txt"),true);
                var reply=ButtonFor("填写答复",()=>WriteReply(j));reply.Margin=Gap(right:10,bottom:9);buttons.Children.Add(reply);
            }
            Link("本岗目录",j.Stage);
        }
        Link("旧版开工说明",Combine(j.Dir,"开工说明.txt"),true);
        Link("任务目录",j.Dir);Link("回退存档",Combine(j.Dir,"回退存档"));
        body.Children.Add(buttons);
        if(DeskId.IsMatch(j.Id)){
            body.Children.Add(TerminalAccess(j));
            body.Children.Add(Section("对话记录",18));
            body.Children.Add(DeleteHistoryButton(j,null,()=>this));
        }
        return body;
    }
    void ReadQuestion(Job j,string question,bool proof){
        var dialog=new Window{Owner=this,Title=Engine.StageNames[j.Phase]+(proof?" · 校样说明":" · 待处理事项"),
            Width=Math.Min(640,ActualWidth),Height=Math.Min(465,ActualHeight),MinWidth=360,MinHeight=240,
            ShowInTaskbar=false,WindowStartupLocation=WindowStartupLocation.CenterOwner,Background=ColorOf(Paper)};
        var panel=new DockPanel{Margin=new(22)};
        var close=ButtonFor("关闭",()=>dialog.Close());close.IsCancel=true;close.Margin=Gap(right:10);
        var go=ButtonFor(proof?"查看校样":"回复",()=>dialog.DialogResult=true,true);
        go.IsEnabled=!busy||running==j;
        var buttons=Row(close,go);buttons.HorizontalAlignment=HorizontalAlignment.Right;buttons.Margin=Gap(top:15);
        DockPanel.SetDock(buttons,Dock.Bottom);panel.Children.Add(buttons);
        if(FolderLinks(j,question,true) is { } jump){DockPanel.SetDock(jump,Dock.Bottom);panel.Children.Add(jump);}
        var text=MessageText(j,question,Ink,16);text.VerticalScrollBarVisibility=ScrollBarVisibility.Auto;
        panel.Children.Add(text);dialog.Content=panel;
        if(dialog.ShowDialog()==true&&current==j){
            if(proof)ShowTab(j,"HTML 校样");else FocusReply(j);
        }
    }
    void FocusReply(Job j){
        if(compose==null)ShowTab(j,"工作动态");
        Dispatcher.BeginInvoke(new Action(()=>compose?.Focus()));
    }
    void Stop(){
        if(cancel!=null&&MessageBox.Show(this,"停止当前后台进程？已写入的文件会保留，未保存的更改可能丢失。",Title,MessageBoxButton.YesNo,MessageBoxImage.Question)==MessageBoxResult.Yes)cancel.Cancel();
    }
    async Task Begin(){
        if(busy||rollbackPending)return;
        if(source==""){error="请先选择原稿。";Draw();return;}
        if(!ready){await Check();if(!ready)return;}
        if(busy||rollbackPending)return;
        busy=true;Draw();
        try{
            current=await engine.Start(source,mode,translateCover,translateSfx);translateCover=false;translateSfx=true;
        }catch(Exception e){error=e is DeskError?e.Message:"无法创建任务，请检查原稿路径与工作目录权限。";busy=false;Draw();return;}
        busy=false;await ProcessJob(current,"resume");
    }
    async Task ProcessJob(Job j,string command,string? reply=null){
        if(j.AppBase||busy||rollbackPending)return;
        if(!ready&&!preview&&command!="reopen"&&!(command=="continue"&&j.ResumePhase is "DONE" or "REVIEW")){await Check();if(!ready){MessageBox.Show(this,health.Text,Title);return;}}
        if(busy||rollbackPending)return;
        if(command=="reopen"&&MessageBox.Show(this,"回到人物稿编辑阶段？旧版成果会保留，重新定稿后会从日文制页开始制作新版本。",Title,MessageBoxButton.YesNo)!=MessageBoxResult.Yes)return;
        if(command=="resume"&&j.Phase is "REVIEW" or "DONE")return;
        received.Remove(j);
        busy=true;began=DateTime.Now;running=current=j;notices.Remove(j.Dir);Draw();
        try{
            if(command!="resume"){
                if(command=="approve")Record(j,"定稿","正在保存本版定稿。");
                j=command=="continue"?await engine.Boundary(j,command):await engine.Move(j,command);
                if(command=="approve")Record(j with{Phase="REVIEW"},"定稿","作者已确认人物稿。");
                if(command=="reopen")Record(j,"重开","作者已重新打开人物稿。");
                running=j;if(current?.Dir==j.Dir)current=j;
            }
            using var cts=new CancellationTokenSource();cancel=cts;
            while(j.Phase is not ("REVIEW" or "DONE")){
                cts.Token.ThrowIfCancellationRequested();
                counts.Remove(j.Dir);reportUnit="";Checkpoint(j,"running");Draw();
                var next=await engine.Advance(j,cts.Token,reply);reply=null;
                ClearDrops(j);
                if(!j.ModelLed)Activity(j,"状态",j.Progress+" → "+next.Progress);
                if(next==j)throw new DeskError("阶段尚未完成，已暂停。");
                j=next;running=j;if(current?.Dir==j.Dir)current=j;
            }
            Notify(j.Phase=="DONE"?"制作完成，点击查看成果。":"人物稿等待你确认。");
        }catch(Exception e){
            if(j.ModelLed&&running?.Dir==j.Dir)j=running;
            notices[j.Dir]=e switch{OperationCanceledException=>"运行已停止。已保存的阶段文件仍可使用。",DeskError=>e.Message,_=>"后台执行中断。请检查运行环境和任务文件，然后继续。"};
            streams.Remove(j.Dir);
            Checkpoint(j,e is OperationCanceledException?"stopped":"paused");
            Activity(j,"暂停",notices[j.Dir]);if(!rollbackPending)Notify("任务已暂停，点击查看。");
        }finally{
            RestoreUnsent(j);
            busy=false;running=null;cancel=null;
            try{if(current?.Dir==j.Dir)current=Job.Read(j.Dir);}catch{}
            Draw();
            if(received.Count>0)_=Dispatcher.BeginInvoke(new Action(ContinueWaiting));
        }
    }
    public void Screenshot(string dest,FrameworkElement? content=null){
        UpdateLayout();
        content??=(FrameworkElement)Content;content.UpdateLayout();
        var img=new RenderTargetBitmap((int)content.ActualWidth,(int)content.ActualHeight,96,96,PixelFormats.Pbgra32);
        img.Render(content);
        var e=new PngBitmapEncoder();e.Frames.Add(BitmapFrame.Create(img));
        using var f=File.Create(dest);e.Save(f);
    }
    public void LoadExample(Job j){current=j;Draw();}
}
