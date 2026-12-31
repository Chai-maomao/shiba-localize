using static Shiba.TaskSpace;
namespace Shiba;

internal partial class Desk {
    void ManageSpace(Job? job=null){
        var window=new SpaceManager(this,engine.Jobs,job?.Id,()=>running?.Dir,()=>rollbackPending||posting,VisitFolder);
        window.ShowDialog();
        if(window.Changed)RefreshJobs();
    }
}

internal sealed class SpaceManager:Window {
    readonly string jobs;
    readonly Func<string?> running;
    readonly Func<bool> switching;
    readonly Action<Job,string> visit;
    readonly ComboBox filter=new(){MinHeight=34,FontSize=13,Padding=new(9,6,8,6),VerticalContentAlignment=VerticalAlignment.Center};
    readonly StackPanel groups=Stack();
    readonly TextBlock amount=T("",22,Accent,true),summary=T("",12,Gray),selection=T("",14,Ink,true),notice=T("",12,Gray);
    readonly Button refresh,open;
    internal readonly Button clean,quick;
    readonly CancellationTokenSource cancel=new();
    readonly HashSet<SpaceKind> choices=new();
    SpaceSnapshot[] tasks=[];
    SpaceSnapshot? single;
    string? target;
    bool working,scanning;
    int missing;
    internal bool Changed {get;private set;}
    internal Task? LoadedScan {get;private set;}
    internal readonly Dictionary<SpaceKind,CheckBox> Options=new();
    static Grid Line(FrameworkElement left,FrameworkElement right,double gap=12){
        var line=new Grid();line.ColumnDefinitions.Add(new());line.ColumnDefinitions.Add(new(){Width=GridLength.Auto});
        right.Margin=new(gap,0,0,0);Grid.SetColumn(right,1);line.Children.Add(left);line.Children.Add(right);return line;
    }
    internal static TextBlock Info(string s,string color=Gray,double size=13){
        var label=T(s,size,color);label.TextWrapping=TextWrapping.Wrap;label.LineHeight=size+7;return label;
    }
    internal SpaceManager(Window parent,string jobs,string? id,Func<string?> running,Func<bool> switching,Action<Job,string> visit){
        this.jobs=jobs;target=id;this.running=running;this.switching=switching;this.visit=visit;
        Owner=parent;Title="空间管理";FontFamily=parent.FontFamily;Background=Brushes.White;
        Width=Math.Min(700,SystemParameters.WorkArea.Width);Height=Math.Min(734,SystemParameters.WorkArea.Height);
        MinWidth=Math.Min(540,Width);MinHeight=Math.Min(470,Height);
        WindowStartupLocation=WindowStartupLocation.CenterOwner;ShowInTaskbar=false;
        var area=new DockPanel{Margin=new(23,17,23,18)};Content=area;
        refresh=ButtonFor("重新扫描",()=>_=Scan(),false,true);
        refresh.Foreground=ColorOf(Accent);refresh.MinHeight=32;refresh.Padding=new(8,4,8,4);
        var title=Line(T("空间管理",21,Ink,true),refresh);
        open=ButtonFor("打开任务目录",()=>{if(single!=null)visit(single.Job,single.Job.Dir);},false,true);
        open.MinHeight=32;open.Padding=new(6,4,6,4);open.Foreground=ColorOf("#1263AA");open.Visibility=Visibility.Collapsed;
        var scope=Line(filter,open);scope.Margin=Gap(top:12,bottom:12);
        quick=ButtonFor("只选可重建预览",()=>{
            foreach(var (kind,box) in Options)box.IsChecked=box.IsEnabled&&kind==SpaceKind.Preview;
        });
        quick.MinHeight=32;quick.Padding=new(10,6,10,6);quick.FontSize=13;
        summary.Margin=Gap(top:4);summary.TextWrapping=TextWrapping.Wrap;
        var totals=Box(Line(Stack(amount,summary),quick),Light,"Transparent",9,13);
        totals.Margin=Gap(bottom:10);
        var header=Stack(title,scope,totals);DockPanel.SetDock(header,Dock.Top);area.Children.Add(header);
        notice.TextWrapping=TextWrapping.Wrap;notice.LineHeight=19;notice.Margin=Gap(top:8,bottom:10);
        clean=ButtonFor("检查并清理…",Confirm,true);clean.Margin=Gap(left:10);
        var close=ButtonFor("关闭",Close);close.IsCancel=true;
        var actions=Line(selection,Row(close,clean));
        var foot=Stack(new Border{Background=ColorOf(BorderColor),Height=1},notice,actions);
        DockPanel.SetDock(foot,Dock.Bottom);area.Children.Add(foot);
        area.Children.Add(new ScrollViewer{Content=groups,VerticalScrollBarVisibility=ScrollBarVisibility.Auto});
        filter.SelectionChanged+=(_,_)=>{
            if(scanning||filter.SelectedIndex<0)return;
            single=(filter.SelectedItem as ComboBoxItem)?.Tag as SpaceSnapshot;
            target=single?.Job.Id;Render();
        };
        Loaded+=(_,_)=>LoadedScan=Scan();
        Closing+=(_,e)=>{if(working)e.Cancel=true;else cancel.Cancel();};
        Closed+=(_,_)=>cancel.Dispose();
    }
    async Task Scan(string? result=null){
        if(scanning||working)return;
        scanning=true;refresh.IsEnabled=filter.IsEnabled=clean.IsEnabled=quick.IsEnabled=false;
        groups.Children.Clear();Options.Clear();choices.Clear();open.Visibility=Visibility.Collapsed;
        amount.Text="正在统计文件大小…";summary.Text="只查看任务目录，不读取书稿内容";selection.Text="";notice.Text=result??"";
        var live=running();var token=cancel.Token;
        try{
            (tasks,missing)=await Task.Run(()=>TaskSpace.Scan(jobs,live,token),token);
            if(token.IsCancellationRequested)return;
            filter.Items.Clear();
            filter.Items.Add(new ComboBoxItem{Content=$"全部任务（{tasks.Length}）",ToolTip=jobs});
            single=null;
            foreach(var task in tasks){
                var caption=task.Caption+"  ·  "+Size(task.Bytes)+(task.Locked?"  ·  使用中":"");
                var item=new ComboBoxItem{Content=caption,Tag=task,ToolTip=caption};
                filter.Items.Add(item);
                if(task.Job.Id==target)single=task;
            }
            // Never broaden a missing single-task scope to all jobs by accident.
            if(target!=null&&single==null){
                filter.SelectedIndex=-1;filter.Text="";amount.Text="这项任务已移动或暂时不可读";summary.Text="请重新选择任务或刷新列表";
                notice.Text="没有清理任何其他任务。";return;
            }
            filter.SelectedIndex=single==null?0:Array.IndexOf(tasks,single)+1;
            Render(result);
        }catch(OperationCanceledException){}catch{
            amount.Text="暂时无法统计";summary.Text="请确认任务目录可访问后重新扫描";filter.Items.Clear();
        }finally{refresh.IsEnabled=filter.IsEnabled=true;scanning=false;}
    }
    IEnumerable<SpaceSnapshot> Scope=>single==null?tasks:[single];
    internal SpaceSelection[] Selected(SpaceKind? only=null)=>Scope.Where(t=>!t.Locked)
        .Select(t=>new SpaceSelection(t,t.Files.Where(f=>only.HasValue?f.Kind==only:choices.Contains(f.Kind)).ToArray()))
        .Where(c=>c.Files.Length>0).ToArray();
    void Render(string? result=null){
        groups.Children.Clear();Options.Clear();choices.Clear();
        open.Visibility=single==null?Visibility.Collapsed:Visibility.Visible;
        var scope=Scope.ToArray();
        amount.Text=Size(scope.Sum(t=>t.Bytes));
        int locked=scope.Count(t=>t.Locked);
        var missed=scope.Sum(t=>t.Skipped)+(single==null?missing:0);
        summary.Text=$"任务文件共 {scope.Sum(t=>t.Files.Length):N0} 个"+(locked>0?$"　·　使用中 {locked} 项，只统计":"")+
            (missed>0?$"　·　跳过 {missed} 个链接或不可读项":"");
        foreach(var kind in Enum.GetValues<SpaceKind>()){
            var files=scope.SelectMany(task=>task.Files.Where(f=>f.Kind==kind).Select(f=>(task.Locked,f.Bytes))).ToArray();
            if(files.Length==0)continue;
            int count=files.Count(f=>!f.Locked);
            var (name,impact)=Describe(kind);
            var available=kind!=SpaceKind.Keep&&count>0;
            var check=new CheckBox{IsEnabled=available,VerticalAlignment=VerticalAlignment.Center,VerticalContentAlignment=VerticalAlignment.Center,
                FontSize=14,Foreground=ColorOf(Ink),Content=name,FontWeight=FontWeights.SemiBold,Padding=new(6,0,0,0)};
            Options.Add(kind,check);
            check.Checked+=(_,_)=>{choices.Add(kind);UpdateSelection();};
            check.Unchecked+=(_,_)=>{choices.Remove(kind);UpdateSelection();};
            var text=Info(impact+(count>0&&count!=files.Length&&available?$"　·　仅可选择 {count:N0} 个":""),Gray,12);
            text.Margin=Gap(top:3,left:22);
            var size=T(Size(files.Sum(f=>f.Bytes)),14,Ink,true);size.HorizontalAlignment=HorizontalAlignment.Right;
            var detail=ButtonFor($"{files.Length:N0} 个文件  ›",()=>Detail(kind),false,true);
            detail.HorizontalAlignment=HorizontalAlignment.Right;detail.Padding=new(3,2,3,2);detail.MinHeight=22;
            detail.Foreground=ColorOf("#1263AA");detail.FontSize=12;detail.ToolTip="查看此类文件的路径和大小";
            var line=Line(Stack(check,text),Stack(size,detail));line.Margin=new(4,9,12,9);
            groups.Children.Add(line);
            groups.Children.Add(new Border{Background=ColorOf("#EBF0EC"),Height=1});
        }
        if(Options.Count==0)groups.Children.Add(Info("这里还没有任务文件。",Gray,14));
        quick.IsEnabled=Options.TryGetValue(SpaceKind.Preview,out var v)&&v.IsEnabled;
        notice.Text=result??"仅管理本工作区的任务文件。外部原稿、作品目录、共用字体和模型不参与清理。大小按文件统计。";
        notice.Foreground=ColorOf(result==null?Gray:Ink);UpdateSelection();
    }
    void UpdateSelection(){
        var all=Selected().SelectMany(t=>t.Files).ToArray();
        selection.Text=$"已选 {all.Length:N0} 个  ·  {Size(all.Sum(t=>t.Bytes))}";
        clean.IsEnabled=all.Length>0&&!working;
    }
    void Detail(SpaceKind kind){
        var entries=Scope.Select(t=>new SpaceSelection(t,t.Files.Where(f=>f.Kind==kind).ToArray())).Where(c=>c.Files.Length>0).ToArray();
        new SpaceReview(this,entries,visit,Describe(kind).Name).ShowDialog();
    }
    async void Confirm(){
        if(scanning||working)return;
        var picked=Selected();if(picked.Length==0)return;
        var review=new SpaceReview(this,picked,visit);
        if(review.ShowDialog()!=true)return;
        if(switching()){notice.Text="正在提交消息或回退阶段，请稍后重试。";return;}
        var live=running();working=true;IsEnabled=false;notice.Text="正在清理已确认的文件…";
        string result;
        try{
            var r=await Task.Run(()=>TaskSpace.Clear(jobs,picked,live,review.Acknowledged));
            Changed|=r.Count>0;
            result=$"已清理 {r.Count:N0} 个文件，共 {Size(r.Bytes)}。";
            if(r.Skipped>0)result+=$" {r.Skipped:N0} 个未清理。";
            if(r.Issues.Length>0)result+=" "+r.Issues[0]+(r.Issues.Length>1?$" 等 {r.Issues.Length} 项":"");
        }catch{result="未能完成清理，请检查文件占用和权限。";}
        finally{working=false;IsEnabled=true;}
        await Scan(result);
    }
}

internal sealed class SpaceReview:Window {
    internal readonly Button Accept,Back;
    internal readonly TextBox Phrase=new(){MinHeight=34,FontSize=14,Padding=new(8,5,8,5),Margin=Gap(top:5,bottom:10)};
    internal bool Acknowledged {get;private set;}
    sealed record Entry(SpaceSnapshot Task,SpaceItem File){
        public override string ToString(){
            var label=Task.Name.Length>18?Task.Name[..17]+"…":Task.Name;
            return label+" · "+Task.Job.Id[..8]+"   "+TaskSpace.Size(File.Bytes).PadLeft(10)+"   "+File.Name;
        }
    }
    internal SpaceReview(Window parent,SpaceSelection[] choices,Action<Job,string> visit,string? detail=null){
        var files=choices.SelectMany(c=>c.Files.Select(f=>new Entry(c.Scan,f))).OrderByDescending(x=>x.File.Bytes).ToArray();
        bool confirm=detail==null,important=confirm&&files.Any(e=>e.File.Kind!=SpaceKind.Preview);
        Owner=parent;Title=detail??"确认清理";FontFamily=parent.FontFamily;Background=Brushes.White;ShowInTaskbar=false;
        Width=Math.Min(720,SystemParameters.WorkArea.Width);Height=Math.Min(important?650:555,SystemParameters.WorkArea.Height);
        MinWidth=Math.Min(500,Width);MinHeight=Math.Min(440,Height);WindowStartupLocation=WindowStartupLocation.CenterOwner;
        var area=new DockPanel{Margin=new(21,18,21,18)};Content=area;
        var title=T(detail??(important?"永久删除这些重要文件？":"清理可重建的预览？"),20,confirm?Rose:Ink,true);
        var totals=T($"{choices.Length} 项任务　·　{files.Length:N0} 个文件　·　{TaskSpace.Size(files.Sum(f=>f.File.Bytes))}",14,Ink,true);
        totals.Margin=Gap(top:9,bottom:5);
        var top=Stack(title,totals);
        if(confirm){
            var cats=files.Select(e=>e.File.Kind).Distinct().Order().Select(k=>Describe(k).Name);
            top.Children.Add(SpaceManager.Info("将清理"+string.Join("、",cats)+"。",Ink));
            top.Children.Add(SpaceManager.Info(important?"文件不会进入回收站。可能丢失唯一副本，导致无法续做、返修或恢复旧版。请先备份并停止其他正在编辑这些任务的程序。":"只删除清单中的自动预览，不进入回收站。需要时可重新生成。",Rose));
        }
        top.Margin=Gap(bottom:10);DockPanel.SetDock(top,Dock.Top);area.Children.Add(top);
        var list=new ListBox{ItemsSource=files,FontSize=12,BorderBrush=ColorOf(BorderColor),Foreground=ColorOf(Ink)};
        ScrollViewer.SetHorizontalScrollBarVisibility(list,ScrollBarVisibility.Auto);
        var path=new TextBox{IsReadOnly=true,BorderThickness=Gap(),FontSize=12,Foreground=ColorOf(Gray),
            IsReadOnlyCaretVisible=true,TextWrapping=TextWrapping.Wrap,MaxHeight=54,VerticalScrollBarVisibility=ScrollBarVisibility.Auto};
        var label=T("",13,Ink,true);label.Margin=Gap(top:9,bottom:4);
        list.SelectionChanged+=(_,_)=>{
            if(list.SelectedItem is Entry e){label.Text=e.Task.Caption;label.ToolTip=label.Text;path.Text=Combine(e.Task.Job.Dir,e.File.Name);}
        };
        list.SelectedIndex=0;
        var reveal=ButtonFor("打开所在目录",()=>{
            if(list.SelectedItem is Entry e)visit(e.Task.Job,GetDirectoryName(Combine(e.Task.Job.Dir,e.File.Name))!);
        },false,true);
        reveal.Foreground=ColorOf("#1263AA");reveal.Padding=new(2,5,2,5);
        reveal.HorizontalAlignment=HorizontalAlignment.Left;reveal.MinHeight=26;
        var foot=Stack(label,path,reveal);
        Back=ButtonFor(confirm?"取消":"关闭",()=>DialogResult=false);Back.IsCancel=true;
        Accept=ButtonFor("永久删除",()=>{if(important&&Phrase.Text!="确认清理")return;Acknowledged=important;DialogResult=true;},true);
        Accept.Background=ColorOf(Rose);Accept.BorderBrush=ColorOf(Rose);Accept.Margin=Gap(left:10);
        if(important){
            var tip=SpaceManager.Info("我已核对文件清单并了解后果。请输入「确认清理」继续。",Rose);tip.Margin=Gap(top:6);
            foot.Children.Add(tip);foot.Children.Add(Phrase);
            Accept.IsEnabled=false;Phrase.TextChanged+=(_,_)=>Accept.IsEnabled=Phrase.Text=="确认清理";
        }
        var buttons=Row(Back);if(confirm)buttons.Children.Add(Accept);buttons.HorizontalAlignment=HorizontalAlignment.Right;
        foot.Children.Add(buttons);DockPanel.SetDock(foot,Dock.Bottom);area.Children.Add(foot);area.Children.Add(list);
        Loaded+=(_,_)=>Back.Focus();
    }
}
