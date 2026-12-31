namespace Shiba;
internal partial class Desk : Window {
    readonly Engine engine;
    readonly bool preview;
    readonly StackPanel railList=new();
    readonly ContentControl page=new(){HorizontalContentAlignment=HorizontalAlignment.Stretch,VerticalContentAlignment=VerticalAlignment.Stretch};
    readonly TextBlock health=T("检查运行环境…",12,Gray);
    readonly TextBlock light=T("●",12,Gray);
    readonly DispatcherTimer clock=new(){Interval=TimeSpan.FromSeconds(1)};
    readonly Forms.NotifyIcon? tray;
    bool exit,busy,ready;
    string mode="full",source="",error="";
    bool translateCover,translateSfx=true;
    CheckBox? coverOption,sfxOption;
    Job? current;
    CancellationTokenSource? cancel;
    DateTime began;
    TextBlock? elapsed;
    Button? start;
    string IconFile=>Combine(AppContext.BaseDirectory,"cat.ico");
    public Desk(Engine shell,bool testing){
        engine=shell;preview=testing;
        PreviewKeyDown+=AtKeyboard;
        Title="柴猫猫工作台";Width=Math.Min(SystemParameters.WorkArea.Width,1180);Height=Math.Min(SystemParameters.WorkArea.Height,850);MinWidth=Math.Min(812,Width);MinHeight=Math.Min(590,Height);
        MaxHeight=Math.Max(MinHeight,SystemParameters.WorkArea.Height);
        WindowStartupLocation=WindowStartupLocation.CenterScreen;Background=Brushes.White;
        FontFamily=new("Microsoft YaHei UI"); FontSize=14;UseLayoutRounding=true;
        Icon=BitmapFrame.Create(new Uri(IconFile));TextOptions.SetTextFormattingMode(this,TextFormattingMode.Display);
        var content=new Grid{Background=Brushes.White};content.ColumnDefinitions.Add(new(){Width=new GridLength(224)});content.ColumnDefinitions.Add(new());
        var side=new DockPanel{Background=ColorOf(Styles.Rail),LastChildFill=true};
        var logo=new Image{Source=Icon,Width=39,Height=39,Margin=Gap(right:10)};
        var name=Row(logo,T("柴猫猫汉化",19,Ink,true));name.Margin=new(21,18,0,16);
        var add=IconButton("\uE710","新建任务",()=>{showArchived=false;current=null;error="";source="";translateCover=false;translateSfx=true;Draw();},true);add.Margin=new(18,0,18,14);add.Height=42;
        railTitle=T("最近任务",12,Gray,true);railTitle.Margin=Gap(left:23);
        archiveSwitch=ButtonFor("已归档",()=>{showArchived=!showArchived;Rail();railScroll.ScrollToTop();},false,true);
        archiveSwitch.FontSize=12;archiveSwitch.Foreground=ColorOf(Accent);archiveSwitch.MinHeight=28;
        archiveSwitch.Margin=Gap(right:44);archiveSwitch.Padding=new(4,2,4,2);archiveSwitch.HorizontalAlignment=HorizontalAlignment.Right;
        var reload=ButtonFor(Glyph("\uE72C",14,Gray),RefreshJobs,false,true);reload.HorizontalAlignment=HorizontalAlignment.Right;reload.Margin=Gap(right:15);reload.Padding=new(9,4,9,4);reload.MinHeight=29;reload.ToolTip="刷新任务";
        var head=Stack(name,add,Layer(railTitle,archiveSwitch,reload));DockPanel.SetDock(head,Dock.Top);side.Children.Add(head);
        var env=ButtonFor(Row(light,health),()=>_=Check(),false,true);health.Margin=Gap(left:8);env.Padding=new(5);env.HorizontalContentAlignment=HorizontalAlignment.Left;
        env.ToolTipOpening+=(_,_)=>env.ToolTip=health.ToolTip;env.ToolTip="重新检查 Codex、Python 和工作流";
        var trayAction=IconButton("\uE921","收进系统托盘",()=>{Hide();Notify("工作台已在后台运行。");},false,true);
        trayAction.Padding=new(5);trayAction.HorizontalContentAlignment=HorizontalAlignment.Left;
        var local=IconButton("\uE8A5","打开 HTML 校样",()=>ChooseHtml(current),false,true);local.ToolTip="可选择旧任务 B 目录中的 layout.json，本地复查试排";local.HorizontalContentAlignment=HorizontalAlignment.Left;local.Padding=new(5);
        var boardButton=IconButton("\uE8F1","社区求汉化榜",OpenBoard,false,true);
        boardButton.HorizontalContentAlignment=HorizontalAlignment.Left;boardButton.Padding=new(5);
        var space=IconButton("\uEDA2","空间管理",()=>ManageSpace(),false,true);
        space.ToolTip="按任务查看占用空间，选择要清理的文件";space.Padding=new(5);space.HorizontalContentAlignment=HorizontalAlignment.Left;
        var bottom=Stack(ControlsPanel(),env,local,boardButton,space,trayAction);bottom.Margin=new(18,3,18,8);DockPanel.SetDock(bottom,Dock.Bottom);side.Children.Add(bottom);
        railList.Margin=new(13,7,13,5);
        railScroll.Content=railList;side.Children.Add(railScroll);
        content.Children.Add(side);
        page.Margin=new(28,22,28,19);Grid.SetColumn(page,1);content.Children.Add(page);AttachSide(content,side);Content=content;
        if(!preview){
            EnableDeskBridge();
            tray=new Forms.NotifyIcon{Text="柴猫猫工作台",Icon=new System.Drawing.Icon(IconFile),Visible=true};
            var menu=new Forms.ContextMenuStrip();
            menu.Items.Add("打开工作台",null,(_,_)=>ShowDesk());
            menu.Items.Add("退出工作台",null,(_,_)=>ExitDesk());
            tray.ContextMenuStrip=menu;
            tray.MouseClick+=(_,e)=>{if(e.Button==Forms.MouseButtons.Left)ShowDesk();};
            tray.BalloonTipClicked+=(_,_)=>ShowDesk();
            Closing+=(_,e)=>{if(!exit){e.Cancel=true;Hide();Notify("窗口已收起。点击托盘里的猫咪可重新打开。");}};
            Closed+=(_,_)=>tray.Dispose();
            clock.Tick+=(_,_)=>{if(elapsed!=null)elapsed.Text=Duration();RefreshAppJob();};
            clock.Start();
            Loaded+=(_,_)=>_=Check();
        }else{ready=true;health.Text="CLI 已登录";light.Foreground=ColorOf(Accent);ProviderLabel();}
        Draw();
    }
    void ShowDesk(){Show();WindowState=WindowState.Normal;Activate();}
    void ExitDesk(){
        if(busy){ShowDesk();MessageBox.Show(this,"当前任务还在执行。请先停止运行，或等它完成。",Title);return;}
        exit=true;Close();
    }
    void Notify(string message){
        if(tray==null)return;
        tray.ShowBalloonTip(5000,"柴猫猫工作台",message,Forms.ToolTipIcon.Info);
    }
    async Task Check(){
        if(checking||loginCts!=null||busy)return;
        checking=true;ready=false;signIn.IsEnabled=apiSettings.IsEnabled=false;if(start!=null)start.IsEnabled=false;health.Text="正在查询 Codex…";
        var issue=await engine.Check();
        checking=false;signIn.IsEnabled=!busy&&!engine.ApiBroken;apiSettings.IsEnabled=!busy;
        ready=issue==null;health.Text=issue??(engine.ActiveApi!=null?"自定义 API 已启用":engine.SelectedCli?.Label+" 已登录");
        health.ToolTip=(engine.CliInfo==""?issue:engine.CliInfo)+(engine.ActiveApi!=null?"\n点击检查本机 CLI，在 API 设置中测试连接。":"\n点击重新检测 CLI 和模型列表");
        light.Foreground=ColorOf(ready?Accent:Rose);
        ProviderLabel();
        if(ready)Populate();else if(current!=null)Activity(current,"连接问题",issue??"无法连接");
        if(start!=null)start.IsEnabled=ready&&!busy;
        if(received.Count>0)ContinueWaiting();
    }
    void RefreshJobs(){
        if(!busy&&current!=null){
            try{current=Job.Read(current.Dir);error="";}catch{error="任务已移动或状态不可用。";}
        }
        Draw();
    }
    static FrameworkElement RunningIcon(){
        var ring=new Grid{Width=16,Height=16,HorizontalAlignment=HorizontalAlignment.Right,VerticalAlignment=VerticalAlignment.Center,ToolTip="正在运行"};
        ring.Children.Add(new System.Windows.Shapes.Ellipse{Stroke=ColorOf("#B4D6CB"),StrokeThickness=2});
        var arc=new System.Windows.Shapes.Path{Data=Geometry.Parse("M 8,1 A 7,7 0 0 1 15,8"),Stroke=ColorOf(Accent),StrokeThickness=2,
            StrokeStartLineCap=PenLineCap.Round,StrokeEndLineCap=PenLineCap.Round};
        ring.Children.Add(arc);
        var spin=new RotateTransform(0,8,8);arc.RenderTransform=spin;
        ring.Loaded+=(_,_)=>{if(SystemParameters.ClientAreaAnimation)spin.BeginAnimation(RotateTransform.AngleProperty,
            new System.Windows.Media.Animation.DoubleAnimation(0,360,TimeSpan.FromMilliseconds(940)){RepeatBehavior=System.Windows.Media.Animation.RepeatBehavior.Forever});};
        ring.Unloaded+=(_,_)=>spin.BeginAnimation(RotateTransform.AngleProperty,null);
        System.Windows.Automation.AutomationProperties.SetName(ring,"正在运行");
        return ring;
    }
    void Rail(){
        railList.Children.Clear();taskNames.Clear();
        var all=engine.Recent().ToArray();
        var archived=all.Where(Archived).Select(j=>j.Dir).ToHashSet(StringComparer.OrdinalIgnoreCase);
        if(archived.Count==0)showArchived=false;
        railTitle.Text=showArchived?"已归档":"最近任务";
        archiveSwitch.Visibility=archived.Count>0?Visibility.Visible:Visibility.Collapsed;
        archiveSwitch.Content=showArchived?"返回最近":$"已归档 {archived.Count}";
        var jobs=all.Where(j=>archived.Contains(j.Dir)==showArchived).ToArray();
        if(jobs.Length==0){
            var t=T(archived.Count>0?"最近没有任务":"还没有任务",13,"#798982");t.Margin=Gap(top:6,left:11);railList.Children.Add(t);
        }
        var hidden=new List<Job>();
        foreach(var j in jobs){
            if(!showArchived&&j.Dir!=running?.Dir&&j.Dir!=current?.Dir&&HiddenInRail(j)){hidden.Add(j);continue;}
            var active=j.Dir==current?.Dir;
            var title=T(j.Label,14,Ink,true);
            var last=running?.Dir==j.Dir?null:ReadCheckpoint(j);
            var question=running?.Dir==j.Dir?null:Engine.PendingQuestion(j,includeOptional:true);
            string state=engine.WaitingFor(j)?(engine.WaitingForHtml?"等校样":engine.WaitingForAnswer?"待回复":"待机"):
                running?.Dir==j.Dir?"":PendingProof(j)?"等校样":question?.Optional==true?"可继续":question!=null?"待回复":last?.Caption??"";
            if(j.AppBase)state="App";
            var desc=T((state==""?"":state+" · ")+Engine.StageNames[j.Phase]+
                (last!=null?"   "+DateTimeOffset.FromUnixTimeSeconds(last.SavedAt).LocalDateTime.ToString("HH:mm"):"   "+Directory.GetCreationTime(j.Dir).ToString("MM.dd HH:mm")),
                12,question?.Optional==true?Accent:last?.Interrupted==true?Rose:active?Accent:Gray);desc.Margin=Gap(5);
            var entry=Stack(title,desc);
            FrameworkElement item=entry;
            if(busy&&running?.Dir==j.Dir&&!engine.WaitingFor(j)){
                entry.Margin=Gap(right:22);
                item=Layer(entry,RunningIcon());
            }
            var card=ButtonFor(item,()=>{if(current?.Dir!=j.Dir){current=j;error="";Draw();}},false,true);
            card.HorizontalContentAlignment=HorizontalAlignment.Stretch;card.Margin=Gap(bottom:4);card.Padding=new(11,10,9,10);
            card.Background=ColorOf(active?"#DCEBE4":"Transparent");
            card.ToolTip=title.Text;taskNames[j.Dir]=(title,card);
            railList.Children.Add(RecentCard(j,card,showArchived));
        }
        if(hidden.Count>0)railList.Children.Add(HiddenJobs(hidden));
    }
    void Draw(){
        RememberReading();taskHeading=null;
        elapsed=null;start=null;output=null;streamPanel=null;liveText=null;compose=null;visible=null;stageDetail=null;
        signIn.IsEnabled=!busy&&!checking&&!engine.ApiBroken;apiSettings.IsEnabled=!busy&&!checking&&loginCts==null;
        try{
            Rail();
            MatchSide();
            if(current==null) NewPage();else JobPage(current);
            if(busy&&running!=null&&running.Dir!=current?.Dir){
                var resume=IconButton("\uE768","返回运行中的任务",()=>{current=running;error="";Draw();});
                resume.HorizontalAlignment=HorizontalAlignment.Right;resume.VerticalAlignment=VerticalAlignment.Top;
                var body=(UIElement)page.Content;page.Content=null;page.Content=Layer(body,resume);
            }
        }catch(Exception ex){page.Content=Info("任务视图未能打开。"+Fields.Brief(ex.Message),true);}
    }
    void Display(StackPanel body,UIElement actions){
        var dock=new DockPanel();
        DockPanel.SetDock(actions,Dock.Bottom);dock.Children.Add(actions);
        dock.Children.Add(new ScrollViewer{Content=body,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,VerticalScrollBarVisibility=ScrollBarVisibility.Auto});
        page.Content=dock;
    }
    static TextBlock Info(string msg,bool warn=false){
        var t=T(msg,13,warn?Rose:Gray);t.TextWrapping=TextWrapping.Wrap;t.LineHeight=21;t.Margin=Gap(top:6);return t;
    }
    static TextBlock Section(string label,int above=23){
        var t=T(label,14,Ink,true);t.Margin=Gap(above,bottom:11);return t;
    }
    void Browse(bool folder){
        if(folder){
            var d=new Microsoft.Win32.OpenFolderDialog{Title="选择原稿文件夹",Multiselect=false};
            if(d.ShowDialog(this)==true)Choose(d.FolderName);
        }else{
            var d=new Microsoft.Win32.OpenFileDialog{Title="选择原稿文件",Filter="漫画原稿|*.zip;*.cbz;*.pdf;*.jpg;*.jpeg;*.png;*.webp;*.tif;*.tiff;*.bmp|所有文件|*.*"};
            if(d.ShowDialog(this)==true)Choose(d.FileName);
        }
    }
    void Choose(string path){
        if(!File.Exists(path)&&!Directory.Exists(path)){error="此路径不可用，请重新选择。";Draw();return;}
        source=path;error="";Draw();
    }
    Button Option(string key,string detail){
        bool sel=mode==key;
        var circle=Glyph(sel?"\uECCB":"\uECCA",16,sel?Accent:"#A4B4AE");
        var text=Stack(T(Engine.Modes[key],15,sel?Accent:Ink,true),Info(detail));
        var btn=ButtonFor(Layer(text,circle),()=>{mode=key;Draw();});
        circle.HorizontalAlignment=HorizontalAlignment.Right;circle.VerticalAlignment=VerticalAlignment.Top;circle.Margin=Gap(top:3);
        btn.HorizontalContentAlignment=HorizontalAlignment.Stretch;
        btn.Background=ColorOf(sel?Light:Paper);btn.BorderBrush=ColorOf(sel?Accent:BorderColor);
        btn.Padding=new(16,12,16,12);btn.MinHeight=79;
        return btn;
    }
    void NewPage(){
        var body=Stack(T("新建任务",26,Ink,true),Info("选择原稿和制作范围，可在工作台运行，也可以交给 Codex App。"),Section("漫画原稿",25));
        var bar=Row(IconButton("\uE8B7","选择文件夹",()=>Browse(true)),IconButton("\uE8A5","选择文件",()=>Browse(false)));
        bar.Children[0].SetValue(MarginProperty,Gap(right:12));bar.HorizontalAlignment=HorizontalAlignment.Center;
        string hint=source.Length==0?"拖放原稿文件夹、压缩包或 PDF 到这里":source;
        var path=T(hint,13,source.Length==0?Gray:Ink);path.ToolTip=hint;path.TextAlignment=TextAlignment.Center;path.Margin=Gap(bottom:15);
        var drop=Box(Stack(path,bar),"#F7F9F7","#D9E3DC",10,21);
        drop.AllowDrop=true;
        drop.DragOver+=(_,e)=>{e.Effects=e.Data.GetDataPresent(DataFormats.FileDrop)?DragDropEffects.Copy:DragDropEffects.None;e.Handled=true;};
        drop.Drop+=(_,e)=>{if(e.Data.GetData(DataFormats.FileDrop) is string[] p&&p.Length==1)Choose(p[0]);else{error="每次请选择一份原稿。";Draw();}};
        body.Children.Add(drop);body.Children.Add(Section("制作范围"));
        body.Children.Add(Pair(Option("full","人物稿、日文合刊和正文汉化"),Option("ja","按定稿位置插入介绍和关系图")));
        var row=Pair(Option("md","可编辑的 Markdown，头像可选"),Option("localize","跳过附页，直接汉化原稿"));row.Margin=Gap(top:11);body.Children.Add(row);
        coverOption=sfxOption=null;
        if(mode is "full" or "localize"){
            var check=new CheckBox{Content="翻译封面",IsChecked=translateCover,FontSize=14,Foreground=ColorOf(Ink),
                VerticalContentAlignment=VerticalAlignment.Center,Padding=Gap(left:6),IsEnabled=!busy,
                ToolTip="由汉化主编辨认封面。勾选后翻译封面上的书名和文案。"};
            check.Checked+=(_,_)=>translateCover=true;
            check.Unchecked+=(_,_)=>translateCover=false;
            coverOption=check;
            var sfx=new CheckBox{Content="翻译拟声词",IsChecked=translateSfx,FontSize=14,Foreground=ColorOf(Ink),
                VerticalContentAlignment=VerticalAlignment.Center,Padding=Gap(left:6),IsEnabled=!busy,
                ToolTip="默认翻译动作声、环境声等音效字。取消勾选会保留原字，手写对白和旁白照常翻译。"};
            sfx.Checked+=(_,_)=>translateSfx=true;
            sfx.Unchecked+=(_,_)=>translateSfx=false;
            sfxOption=sfx;
            check.Margin=sfx.Margin=Gap(right:12);
            var options=Pair(Row(check,T("默认保留原封面",12,Gray)),
                Row(sfx,T("取消勾选保留原字",12,Gray)));
            options.Margin=Gap(top:15,bottom:6);
            body.Children.Add(options);
        }
        if(error!="")body.Children.Add(Info(error,true));
        start=IconButton("\uE768","开始制作",()=>_=ChooseProduction(),true);start.IsEnabled=ready&&!busy;
        start.ToolTip="查看工作台的局限，选择在工作台或 Codex App 中制作。";
        start.Width=145;start.Height=45;start.HorizontalAlignment=HorizontalAlignment.Right;
        var app=IconButton("\uE8A7","交给 Codex App",()=>_=BeginApp());
        app.Height=45;app.IsEnabled=!busy&&!rollbackPending;app.Margin=Gap(right:10);
        app.ToolTip="在 Codex App 中预填新对话。发送后由 App 基座派工，模型以 App 设置为准。";
        var buttons=Row(app,start);
        var bottom=new DockPanel{Margin=Gap(top:10)};
        DockPanel.SetDock(buttons,Dock.Right);bottom.Children.Add(buttons);
        var note=Info((engine.ActiveApi is ApiProfile api?"工作台使用 "+api.Host+"，由服务商计费。":"工作台使用左侧模型设置。")+"\n点「开始制作」可比较两种方式，再决定在哪里制作。");
        note.Margin=Gap(right:12);bottom.Children.Add(note);Display(body,bottom);
    }
}
