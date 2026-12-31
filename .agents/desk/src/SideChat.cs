using System.Text.RegularExpressions;
namespace Shiba;

internal partial class Desk {
    static readonly (string Command,string Hint)[] QuickCommands=[
        ("/s","展开侧边对话"),("/btw","展开同一侧边对话"),("/status","查看实际进度"),("/context","查看上下文统计"),
        ("/usage","查看用量"),("/model","查看岗位模型"),("/proof","打开校样列表"),("/files","查看任务文件"),
        ("/attach","添加文件到主对话"),("/fonts","管理字体来源"),
        ("/focus","切换专注模式"),("/help","查看全部命令")];
    sealed record SideLine(string Who,string Text);
    sealed class SideThread {
        public List<SideLine> Rows=new();
        public string Draft="";
        public string Partial="";
        public CancellationTokenSource? Turn;
    }
    readonly Dictionary<string,SideThread> sideThreads=new();
    readonly ContentControl sidePane=new(){Visibility=Visibility.Collapsed,HorizontalContentAlignment=HorizontalAlignment.Stretch,VerticalContentAlignment=VerticalAlignment.Stretch};
    readonly DispatcherTimer sideClock=new(){Interval=TimeSpan.FromSeconds(4)};
    Grid deskGrid=null!;
    UIElement deskRail=null!;
    Job? sideJob;
    SideCounts? sideCounts;
    TextBox? sideEditor;
    TextBlock? sideState,sideNote,sideActivity;
    Button? sideSend;
    StackPanel? sideFeed;
    ScrollViewer? sideScroll;
    int sideVersion;
    void AttachSide(Grid view,UIElement rail){
        deskGrid=view;deskRail=rail;
        view.ColumnDefinitions.Add(new(){Width=GridLength.Auto});
        Grid.SetColumn(sidePane,2);view.Children.Add(sidePane);
        view.SizeChanged+=(_,_)=>SizeSide();
        sideClock.Tick+=(_,_)=>{if(sideJob!=null&&IsVisible&&WindowState!=WindowState.Minimized)_=RefreshSide(sideJob);};
        Closed+=(_,_)=>{sideClock.Stop();foreach(var s in sideThreads.Values)s.Turn?.Cancel();};
    }
    void SizeSide(){
        double width=deskGrid.ActualWidth>0?deskGrid.ActualWidth:Width;
        bool on=sideJob!=null;
        bool wide=width>=1210;
        double w=wide?Math.Clamp(width*.275,328,416):Math.Clamp(width*.35,298,366);
        bool overlay=width<886;
        bool hideRail=on&&!wide;
        deskRail.Visibility=hideRail?Visibility.Collapsed:Visibility.Visible;
        deskGrid.ColumnDefinitions[0].Width=new(hideRail?0:224);
        Grid.SetColumn(sidePane,overlay?1:2);
        sidePane.HorizontalAlignment=HorizontalAlignment.Right;sidePane.Width=w;
        page.Margin=on&&!overlay?new(17,19,16,16):new(28,22,28,19);
    }
    Button SideToggle(Job j){
        var b=ButtonFor(Glyph("\uE8F2",17,Accent),()=>{if(sideJob==j)CloseSide();else OpenSide(j);},false,true);
        b.MinHeight=32;b.Width=33;b.Padding=new(5);b.ToolTip="侧边对话   /s 或 /btw   Ctrl+Shift+S";
        System.Windows.Automation.AutomationProperties.SetName(b,"侧边对话");return b;
    }
    UIElement HeaderTools(Job j){
        if(!j.DeskTools)return FocusMode(j);
        var row=Row(SideToggle(j),FocusMode(j));row.HorizontalAlignment=HorizontalAlignment.Right;return row;
    }
    SideThread SideFor(Job j){
        if(!sideThreads.TryGetValue(j.Dir,out var s))sideThreads[j.Dir]=s=new();
        return s;
    }
    void ForgetSide(Job j){
        if(sideThreads.Remove(j.Dir,out var s))s.Turn?.Cancel();
        sideSignals.Remove(DraftKey(j));
        if(sideJob?.Dir==j.Dir)CloseSide(false);
    }
    void CloseSide(bool focus=true){
        sideVersion++;sideClock.Stop();
        sideJob=null;sideCounts=null;sidePane.Content=null;sidePane.Visibility=Visibility.Collapsed;
        sideEditor=null;sideState=sideNote=sideActivity=null;sideFeed=null;sideSend=null;sideScroll=null;
        SizeSide();
        if(focus)Dispatcher.BeginInvoke(()=>{if(sideJob==null)compose?.Focus();},DispatcherPriority.Input);
    }
    void MatchSide(){
        if(sideJob==null)return;
        if(current==null||!current.DeskTools||current.Dir!=sideJob.Dir)CloseSide(false);
        else if(sideJob!=current)OpenSide(current,false);
    }
    static Button SmallAction(string text,Action run,bool main=false){
        var b=ButtonFor(text,run,main,!main);b.MinHeight=31;b.Padding=new(8,4,8,4);b.FontSize=13;return b;
    }
    void OpenSide(Job j,bool focus=true){
        if(!j.DeskTools||current!=j)return;
        if(sideJob==j){
            if(focus)sideEditor?.Focus();
            _=RefreshSide(j);return;
        }
        sideJob=j;sideCounts=null;sideVersion++;
        var thread=SideFor(j);
        var close=ButtonFor(Glyph("\uE711",14,Gray),()=>CloseSide(),false,true);
        close.MinHeight=31;close.Width=31;close.Padding=new(4);close.ToolTip="收起侧边对话   Esc";
        System.Windows.Automation.AutomationProperties.SetName(close,"收起侧边对话");
        var clear=SmallAction("清空",()=>{
            if(thread.Turn!=null||thread.Rows.Count>0){
                if(MessageBox.Show(this,"清空此任务的侧边对话并停止当前旁栏回答？主对话和制作进度保留。","清空侧边对话",MessageBoxButton.OKCancel,MessageBoxImage.Question,MessageBoxResult.Cancel)!=MessageBoxResult.OK)return;
                thread.Turn?.Cancel();thread.Turn=null;thread.Partial="";thread.Rows.Clear();UpdateSide(j);
            }
        });
        var right=Row(clear,close);right.HorizontalAlignment=HorizontalAlignment.Right;
        var head=Layer(T("侧边对话",17,Ink,true),right);
        head.Margin=Gap(bottom:11);
        sideState=T("",14,Accent,true);
        sideActivity=T("",12,Gray);sideActivity.TextWrapping=TextWrapping.Wrap;sideActivity.LineHeight=19;sideActivity.Margin=Gap(top:4);
        var facts=Box(Stack(sideState,sideActivity),Light,"Transparent",9,12);
        var quick=new WrapPanel{Margin=Gap(top:7,bottom:6)};
        foreach(var (name,cmd) in new[]{("进度","/status"),("用量","/usage"),("上下文","/context"),("命令","/help")}){
            var b=SmallAction(name,()=>_=SideCommand(j,cmd));b.ToolTip=cmd;quick.Children.Add(b);
        }
        var header=Stack(head,facts,quick);
        var outer=new DockPanel();DockPanel.SetDock(header,Dock.Top);outer.Children.Add(header);
        var editor=sideEditor=new TextBox{Text=thread.Draft,MaxLength=4000,MinHeight=39,MaxHeight=105,AcceptsReturn=true,
            TextWrapping=TextWrapping.Wrap,BorderThickness=new(0),VerticalScrollBarVisibility=ScrollBarVisibility.Auto,
            Foreground=ColorOf(Ink),FontSize=14,Padding=new(3),VerticalContentAlignment=VerticalAlignment.Center};
        System.Windows.Automation.AutomationProperties.SetName(editor,"在侧边对话中提问");
        var hint=T("单独问模型",13,Gray);hint.IsHitTestVisible=false;hint.Margin=Gap(left:6);
        void Sync(){
            thread.Draft=editor.Text;hint.Visibility=editor.Text.Length==0?Visibility.Visible:Visibility.Collapsed;
            if(sideEditor==editor)UpdateSideInput(j);
        }
        void Send(){
            if(sideEditor!=editor||sideJob!=j)return;
            if(thread.Turn!=null){thread.Turn.Cancel();return;}
            var text=editor.Text.Trim();if(text=="")return;
            editor.Clear();_=SideCommand(j,text,true);
        }
        editor.TextChanged+=(_,_)=>Sync();
        editor.PreviewKeyDown+=(_,e)=>{
            if(e.Key==Key.Enter&&Keyboard.Modifiers==ModifierKeys.None){e.Handled=true;if(thread.Turn==null&&!e.IsRepeat)Send();}
        };
        sideSend=SmallAction("提问",Send,true);
        sideSend.VerticalAlignment=VerticalAlignment.Bottom;
        var line=new DockPanel();DockPanel.SetDock(sideSend,Dock.Right);line.Children.Add(sideSend);
        var field=Layer(editor,hint);field.Margin=Gap(right:6);line.Children.Add(field);
        sideNote=T("",12,Gray);sideNote.TextWrapping=TextWrapping.Wrap;sideNote.LineHeight=18;sideNote.Margin=Gap(top:8);
        var footer=Stack(Box(line,Paper,"#B4CCC2",9,7),sideNote);footer.Margin=Gap(top:9);
        DockPanel.SetDock(footer,Dock.Bottom);outer.Children.Add(footer);
        sideFeed=new StackPanel{Margin=Gap(right:6)};
        sideScroll=new ScrollViewer{Content=sideFeed,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,VerticalScrollBarVisibility=ScrollBarVisibility.Auto};
        outer.Children.Add(sideScroll);
        sidePane.Content=new Border{Background=ColorOf(Paper),BorderBrush=ColorOf(BorderColor),BorderThickness=new(1,0,0,0),Child=outer,Padding=new(16,18,14,16)};
        sidePane.Visibility=Visibility.Visible;SizeSide();
        Sync();UpdateSide(j);SetSideFacts(j);sideClock.Start();_=RefreshSide(j);
        if(focus)Dispatcher.BeginInvoke(()=>{if(sideEditor==editor){editor.Focus();editor.CaretIndex=editor.Text.Length;}},DispatcherPriority.Input);
    }
    void SetSideFacts(Job j){
        if(sideJob!=j||sideState==null||sideActivity==null)return;
        var facts=SideFacts(j,sideCounts).Split('\n');
        sideState.Text=facts[0];
        sideActivity.Text=string.Join("\n",facts.Skip(1));
    }
    async Task RefreshSide(Job j){
        int seq=++sideVersion;
        var numbers=await Task.Run(()=>SideNumbers(j));
        if(seq!=sideVersion||sideJob!=j)return;
        sideCounts=numbers;SetSideFacts(j);
    }
    void UpdateSideInput(Job j){
        if(sideJob!=j||sideSend==null||sideNote==null)return;
        var thread=SideFor(j);
        sideSend.Content=thread.Turn==null?"提问":"停止";
        sideSend.IsEnabled=thread.Turn!=null||!string.IsNullOrWhiteSpace(sideEditor?.Text);
        sideNote.Text=thread.Turn==null?"查进度不消耗额度。提问会把旁栏对话和进度发给所选模型，不打断制作。":"模型正在回答。停止只会结束本次旁栏提问。";
    }
    void UpdateSide(Job j,bool tail=true){
        if(sideJob!=j||sideFeed==null||sideScroll==null)return;
        var thread=SideFor(j);
        bool end=tail||sideScroll.ScrollableHeight-sideScroll.VerticalOffset<40;
        sideFeed.Children.Clear();
        if(thread.Rows.Count==0&&thread.Turn==null){
            var blank=Info("这里单独对话。模型能看到进度数字，看不到漫画和制作对话。");
            blank.Margin=Gap(top:13,left:4);sideFeed.Children.Add(blank);
        }
        foreach(var item in thread.Rows){
            var label=T(item.Who,12,item.Who=="你"?Gray:Accent,true);label.Margin=Gap(bottom:4);
            var text=item.Who=="你"?Selectable(item.Text,Ink,13):MessageText(j,item.Text,Ink,13);
            var pane=Stack(label,text);pane.Margin=Gap(top:8,bottom:10,left:3);
            sideFeed.Children.Add(pane);
        }
        if(thread.Turn!=null){
            var pending=Selectable(thread.Partial==""?"正在回答…":thread.Partial,Gray,13);
            pending.Margin=Gap(top:7,left:3);sideFeed.Children.Add(pending);
        }
        UpdateSideInput(j);if(end)sideScroll.ScrollToEnd();
    }
    static bool ParseQuick(string input,out string command,out string arg){
        command="";arg="";
        var t=input.Trim();
        if(!t.StartsWith('/')&&!t.StartsWith('／'))return false;
        var parts=t[1..].Split((char[]?)null,2,StringSplitOptions.RemoveEmptyEntries);
        command=parts.Length>0?"/"+parts[0].ToLowerInvariant():"/help";
        if(command=="/btw")command="/s";
        if(command=="/cost")command="/usage";
        if(parts.Length>1)arg=parts[1].Trim();
        return true;
    }
    async Task SideCommand(Job j,string message,bool sidebar=false){
        if(!j.DeskTools||current!=j||rollbackPending)return;
        var slash=ParseQuick(message,out var cmd,out var arg);
        if(!slash&&!sidebar)return;
        if(!slash){cmd="/s";arg=message;}
        if(cmd=="/attach"){
            CloseSide(false);
            if(compose==null)ShowTab(j,"工作动态");
            PickFiles(j,arg);return;
        }
        if(cmd=="/fonts"){
            if(j.Phase=="LOCALIZE"&&!j.AtEnd)ManageFonts(j);
            else MessageBox.Show(this,"进入简中汉化后，可管理本书及共享的字体来源。",Title);
            return;
        }
        if(cmd=="/focus"){CloseSide(false);ToggleFocus(j);return;}
        if(cmd is "/proof" or "/files"){CloseSide(false);ShowTab(j,cmd=="/proof"?"HTML 校样":"任务文件");return;}
        OpenSide(j);
        var thread=SideFor(j);
        void Add(string title,string answer){
            thread.Rows.Add(new(title,answer));
            if(thread.Rows.Count>40)thread.Rows.RemoveAt(0);
            UpdateSide(j);
        }
        if(cmd!="/s"){
            string result;
            switch(cmd){
                case "/status":
                    await RefreshSide(j);
                    if(sideJob!=j)return;
                    result=SideFacts(j,sideCounts);break;
                case "/model":result=ModelFacts(j);break;
                case "/context":result=(UsageBook.Context(j)+"\n"+engine.ApiContextStatus(j)).Trim();break;
                case "/usage":result=UsageBook.ByRole(j.Dir);break;
                default:
                    result=(cmd!="/help"?"未识别该命令。没有发给制作岗位。\n\n":"")+
                        string.Join("\n",QuickCommands.Select(x=>x.Command+"   "+x.Hint))+
                        "\n\n/s 和 /btw 后面都可以直接加问题。Esc 收起，Ctrl+Shift+S 展开。";break;
            }
            Add("工作台",result);return;
        }
        if(arg.Length==0)return;
        if(thread.Turn!=null){if(sideEditor!=null){sideEditor.Text=arg;sideEditor.CaretIndex=arg.Length;}return;}
        if(arg.Length>4000){Add("工作台","问题过长，请分段发送，每次不超过 4,000 字。");return;}
        if(!ready){
            if(sideEditor!=null)sideEditor.Text=arg;
            Add("工作台","模型还未就绪。可先用 /status 查看进度。");return;
        }
        var previous=thread.Rows.Where(x=>x.Who is "你" or "模型").TakeLast(6).Select(x=>x.Who+" "+Fields.Brief(x.Text,500)).ToArray();
        using var turnStop=new CancellationTokenSource(TimeSpan.FromSeconds(100));
        thread.Turn=turnStop;thread.Partial="";
        Add("你",arg);
        try{
            var numbers=await Task.Run(()=>SideNumbers(j),turnStop.Token);
            turnStop.Token.ThrowIfCancellationRequested();
            var stats=SideFacts(j,numbers);
            var answer=await engine.SideAnswer(j,stats,Fields.Clean(arg),previous,text=>{
                if(thread.Turn!=turnStop)return;
                thread.Partial=text;
                if(sideJob?.Dir==j.Dir)UpdateSide(sideJob,false);
            },turnStop.Token);
            if(thread.Turn==turnStop)Add("模型",answer);
        }catch(OperationCanceledException){if(thread.Turn==turnStop)Add("工作台","旁栏回答已停止。");}
        catch(Exception ex){if(thread.Turn==turnStop)Add("工作台",ex is DeskError?Fields.Brief(ex.Message,210):"旁栏暂时无法回答。仍可用 /status 查进度。");}
        finally{
            if(thread.Turn==turnStop){
                thread.Turn=null;thread.Partial="";
                if(sideJob?.Dir==j.Dir){UpdateSide(sideJob);SetSideFacts(sideJob);}
            }
            try{if(Job.Read(j.Dir).Phase=="DONE")UsageBook.Finish(j.Dir);}catch{}
        }
    }
}
