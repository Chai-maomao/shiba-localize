namespace Shiba;

internal sealed class RemoveHistoryPrompt:Window {
    internal readonly CheckBox HideTask=new(){Content="同时从「最近任务」隐藏，可随时恢复显示",
        FontSize=13,Foreground=ColorOf(Ink),Margin=Gap(top:18),VerticalContentAlignment=VerticalAlignment.Center};
    internal readonly Button Delete,Back;
    internal RemoveHistoryPrompt(Window parent,Job job,string? phase,bool active){
        Owner=parent;Title="删除对话记录";FontFamily=parent.FontFamily;FontSize=14;
        Background=Brushes.White;ResizeMode=ResizeMode.NoResize;ShowInTaskbar=false;
        WindowStartupLocation=WindowStartupLocation.CenterOwner;
        Width=Math.Min(458,SystemParameters.WorkArea.Width);SizeToContent=SizeToContent.Height;
        bool all=phase==null;
        var heading=T(all?"删除这项任务的对话记录？":"删除这个节点的对话记录？",19,Ink,true);
        var name=T(job.Label,14,Ink,true);name.ToolTip=job.Label;
        string scope=all?"全部版本和回退存档":(phase is "SCOPE" or "READ"?"项目共用":$"第 {job.Version} 版")+
            "　·　"+Engine.StageNames[phase!];
        var line=T(scope+"　·　"+job.Id[..8],12,Gray);line.Margin=Gap(top:4);
        var jobBox=Box(Stack(name,line),Light,"Transparent",8,12);jobBox.Margin=Gap(top:14,bottom:8);
        TextBlock Explain(string s,string color=Ink){
            var t=T(s,13,color);t.TextWrapping=TextWrapping.Wrap;t.LineHeight=21;
            t.Margin=Gap(top:6);return t;
        }
        var detail=Explain("将删除本地消息、工具活动和输入草稿，无法撤销。");
        var keep=Explain("保留原稿、校样、成品、任务进度和用量统计。",Gray);
        var content=Stack(heading,jobBox,detail,keep);
        if(active)content.Children.Add(Explain("当前会话仍会保留上下文，后续消息会继续显示。",Rose));
        if(all&&!active)content.Children.Add(HideTask);
        Back=ButtonFor("取消",()=>DialogResult=false);
        Back.IsCancel=true;
        Delete=ButtonFor("删除记录",()=>DialogResult=true,true);
        Delete.Background=ColorOf(Rose);Delete.BorderBrush=ColorOf(Rose);Delete.Margin=Gap(left:10);
        var buttons=Row(Back,Delete);buttons.HorizontalAlignment=HorizontalAlignment.Right;
        buttons.Margin=Gap(top:22);content.Children.Add(buttons);content.Margin=new(22,19,22,20);
        Content=new Border{Child=content,Background=Brushes.White};Loaded+=(_,_)=>Back.Focus();
    }
}

internal partial class Desk {
    readonly TextBlock railTitle;
    readonly Button archiveSwitch;
    readonly ScrollViewer railScroll=new(){HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,VerticalScrollBarVisibility=ScrollBarVisibility.Auto};
    bool showArchived;
    static string ArchiveMarker(Job job)=>Combine(job.Dir,".desk-archived-v1");
    static string HiddenMarker(Job job)=>Combine(job.Dir,".desk-hidden-v1");
    bool Archived(Job job)=>RailMarker(job,ArchiveMarker(job));
    bool HiddenInRail(Job job)=>RailMarker(job,HiddenMarker(job));
    bool RailMarker(Job job,string file){
        if(!DeskId.IsMatch(job.Id))return false;
        try{
            return Regular(engine.Jobs,true)&&Regular(job.Dir,true)&&Regular(file,false,true)&&new FileInfo(file).Length==0;
        }catch{return false;}
    }
    void SetArchived(Job job,bool archive){
        try{
            CheckHistoryJob(job);
            if(archive&&running?.Dir==job.Dir)throw new DeskError("任务结束后可归档对话。");
            if(archive){
                if(!Archived(job)){
                    using var file=new FileStream(ArchiveMarker(job),FileMode.CreateNew,FileAccess.Write,FileShare.None);
                }
                if(current?.Dir==job.Dir){current=running;error="";}
            }else{
                if(Archived(job))File.Delete(ArchiveMarker(job));
                showArchived=false;current=job;error="";
            }
            Draw();
            if(!archive&&taskNames.TryGetValue(job.Dir,out var entry))entry.Item2.BringIntoView();
            ShowHistoryNotice(archive?"对话已归档，可在「已归档」中查看":"已恢复到最近任务");
        }catch(Exception ex){
            if(preview)throw;
            MessageBox.Show(this,ex is DeskError?ex.Message:"无法更改归档状态，请检查任务目录权限。",Title);
        }
    }
    void HideInRail(Job job){
        CheckHistoryJob(job);
        if(running?.Dir==job.Dir)throw new DeskError("运行中或待机的任务会保留在最近任务里。");
        if(!HiddenInRail(job)){
            using var marker=new FileStream(HiddenMarker(job),FileMode.CreateNew,FileAccess.Write,FileShare.None);
        }
        if(current?.Dir==job.Dir)current=running;
    }
    void ToggleRecent(Job job,bool hide){
        try{
            if(hide)HideInRail(job);
            else{
                CheckHistoryJob(job);
                if(HiddenInRail(job))File.Delete(HiddenMarker(job));
                current=job;error="";
            }
        }catch(Exception e){
            MessageBox.Show(this,e is DeskError?e.Message:"无法更新任务的显示状态。请检查目录权限。",Title);
        }
        Draw();
    }
    FrameworkElement HiddenJobs(List<Job> hidden){
        var list=new StackPanel();
        foreach(var job in hidden){
            var label=T(job.Label,13,Ink);
            label.Margin=Gap(right:38);
            var hint=T("恢复",12,Accent);hint.HorizontalAlignment=HorizontalAlignment.Right;
            var b=ButtonFor(Layer(label,hint),()=>ToggleRecent(job,false),false,true);
            b.HorizontalContentAlignment=HorizontalAlignment.Stretch;b.Padding=new(9,6,9,6);
            b.MinHeight=32;b.ToolTip="恢复到最近任务　"+job.Label;
            list.Children.Add(b);
        }
        return new Expander{Header=$"已隐藏的任务　{hidden.Count}",Content=list,Foreground=ColorOf(Gray),
            Margin=Gap(top:9,bottom:5,left:3),FontSize=12,HorizontalContentAlignment=HorizontalAlignment.Stretch};
    }
    FrameworkElement RecentCard(Job job,Button card,bool archived=false){
        if(!DeskId.IsMatch(job.Id))return card;
        var menu=new ContextMenu{FontFamily=FontFamily,FontSize=13,MinWidth=166};
        var rename=new MenuItem{Header="重命名任务…",Icon=Glyph("\uE70F",14,Gray),InputGestureText="F2"};
        rename.Click+=(_,_)=>RenameTask(job);
        menu.Items.Add(rename);
        var archive=new MenuItem{Header=archived?"取消归档":"归档对话",Icon=Glyph(archived?"\uE7A7":"\uE7B8",14,Gray)};
        archive.Click+=(_,_)=>SetArchived(job,!archived);
        menu.Items.Add(archive);
        var space=new MenuItem{Header="空间管理…",Icon=Glyph("\uEDA2",14,Gray)};
        space.Click+=(_,_)=>ManageSpace(job);menu.Items.Add(space);
        var hide=new MenuItem{Header="从最近任务隐藏",Icon=Glyph("\uED1A",14,Gray)};
        hide.Click+=(_,_)=>ToggleRecent(job,true);
        var remove=new MenuItem{Header="删除对话记录…",Foreground=ColorOf(Rose),Icon=Glyph("\uE74D",14,Rose)};
        remove.Click+=(_,_)=>ConfirmHistoryRemoval(job,null,this);
        if(!archived)menu.Items.Add(hide);
        if(!job.AppBase){menu.Items.Add(new Separator());menu.Items.Add(remove);}
        menu.Opened+=(_,_)=>{
            hide.IsEnabled=running?.Dir!=job.Dir;
            archive.IsEnabled=archived||hide.IsEnabled;
            archive.ToolTip=archive.IsEnabled?(archived?"恢复到最近任务":"保留对话记录、文件和进度"):"任务结束后可归档对话";
            ToolTipService.SetShowOnDisabled(archive,true);
        };
        card.ContextMenu=menu;
        var more=ButtonFor(Glyph("\uE712",15,Gray),()=>{},false,true);
        more.HorizontalAlignment=HorizontalAlignment.Right;more.VerticalAlignment=VerticalAlignment.Center;
        more.MinHeight=29;more.Width=27;more.Padding=Gap();more.Margin=Gap(right:4);
        card.Tag=more.Tag=job;
        more.ToolTip="任务菜单";System.Windows.Automation.AutomationProperties.SetName(more,"任务菜单");
        more.Click+=(_,_)=>{
            menu.PlacementTarget=more;menu.Placement=System.Windows.Controls.Primitives.PlacementMode.Bottom;
            menu.IsOpen=true;
        };
        card.Padding=new(11,10,33,10);
        return Layer(card,more);
    }
    Button DeleteHistoryButton(Job job,string? phase,Func<Window?> owner){
        string label=phase==null?"删除对话记录…":"删除本节点记录…";
        var icon=Glyph("\uE74D",14,Rose);icon.Margin=Gap(right:7);
        var button=ButtonFor(Row(icon,T(label,13,Rose)),()=>ConfirmHistoryRemoval(job,phase,owner()??this),false,true);
        button.MinHeight=34;button.Padding=new(9,5,9,5);button.Margin=Gap(bottom:4);
        button.HorizontalAlignment=HorizontalAlignment.Left;
        System.Windows.Automation.AutomationProperties.SetName(button,label);
        return button;
    }
    Border? historyNotice;
    internal void WorkflowReady(string revision)=>ShowHistoryNotice("工作流已更新　"+revision[..8]);
    async void ShowHistoryNotice(string message){
        if(Content is not Grid layout)return;
        if(historyNotice!=null)layout.Children.Remove(historyNotice);
        var note=historyNotice=Box(T(message,13,Paper,true),Ink,"Transparent",9,11);
        note.IsHitTestVisible=false;note.Margin=new(0,15,0,0);
        note.VerticalAlignment=VerticalAlignment.Top;note.HorizontalAlignment=HorizontalAlignment.Center;
        Grid.SetColumn(note,1);Panel.SetZIndex(note,3);layout.Children.Add(note);
        await Task.Delay(2450);
        if(historyNotice==note){layout.Children.Remove(note);historyNotice=null;}
    }
    bool deletingHistory;
    void ConfirmHistoryRemoval(Job job,string? phase,Window parent){
        if(deletingHistory)return;
        deletingHistory=true;
        bool cleared=false;
        try{
            CheckHistoryJob(job);
            bool active=running?.Dir==job.Dir;
            var dialog=new RemoveHistoryPrompt(parent,job,phase,active);
            if(Archived(job))dialog.HideTask.Visibility=Visibility.Collapsed;
            if(dialog.ShowDialog()!=true)return;
            if(active!=(running?.Dir==job.Dir))throw new DeskError("运行状态已变化。请重新确认删除范围。");
            EraseHistory(job,phase);
            cleared=true;
            if(dialog.HideTask.IsChecked==true)HideInRail(job);
        }catch(Exception ex){
            if(preview)throw;
            MessageBox.Show(this,cleared?"对话记录已删除，任务暂时无法隐藏。":
                ex is DeskError?ex.Message:"无法删除对话记录，请检查任务、文件权限和链接。",Title);
        }finally{
            deletingHistory=false;
            if(cleared){
                Draw();
                ShowHistoryNotice(phase==null?"已删除这项任务的对话记录":"已删除「"+Engine.StageNames[phase]+"」的对话记录");
            }
        }
    }
}

