using Microsoft.Web.WebView2.Wpf;
using Microsoft.Web.WebView2.Core;
namespace Shiba;
internal partial class Desk{
    CommunityWindow? board;
    void OpenBoard(){
        if(board!=null){board.WindowState=WindowState.Normal;board.Activate();return;}
        try{
            board=new CommunityWindow{Owner=this};
            board.Closed+=(_,_)=>board=null;
            board.Show();
        }catch{board=null;MessageBox.Show(this,"请检查社区榜单程序和分类清单。",Title);}
    }
}
internal sealed partial class CommunityWindow : Window {
    static string Exe=>Combine(AppContext.BaseDirectory,"CommunityBoard.exe");
    readonly Dictionary<string,string> menu=new();
    readonly ComboBox kind=new(){Width=136}, site=new(){Width=115}, limit=new(){Width=70};
    readonly TextBlock status=T("选好类型后查看本地榜单，或导入有权使用的 CSV / JSON。",13,Gray);
    readonly WebView2 browser=new();
    readonly Button view,update,load,stop;
    bool active,disposed;
    string allowed="";
    Process? process;
    static string Folder(string key)=>Combine(Engine.Storage,"Community",key);
    internal CommunityWindow(){
        Title="社区求汉化榜";Width=Math.Min(1120,SystemParameters.WorkArea.Width);Height=Math.Min(820,SystemParameters.WorkArea.Height);
        WindowStartupLocation=WindowStartupLocation.CenterOwner;MinWidth=Math.Min(860,Width);MinHeight=Math.Min(540,Height);
        FontFamily=new("Microsoft YaHei UI");FontSize=14;Background=Brushes.White;
        using var doc=JsonDocument.Parse(File.ReadAllText(Combine(AppContext.BaseDirectory,"topics.json")));
        foreach(var row in doc.RootElement.EnumerateArray()){
            var key=row.S("id");
            if(!System.Text.RegularExpressions.Regex.IsMatch(key,"^[a-z]{1,18}$"))throw new InvalidDataException();
            menu.Add(row.S("name"),key);
        }
        kind.ItemsSource=menu.Keys.ToArray();site.ItemsSource=new[]{"两站","E-Hentai","哔咔"};limit.ItemsSource=new[]{5,10,18,20,30,50};
        foreach(var control in new[]{kind,site,limit}){control.SelectedIndex=0;control.MinHeight=32;control.Margin=Gap(right:12);}
        limit.SelectedItem=18;
        var title=T("社区求汉化榜",22,Ink,true);
        var info=T("按读者留言统计需求。联网更新只读取所选来源，不下载漫画。",13,Gray);info.Margin=Gap(top:6,bottom:14);
        var actions=new WrapPanel{VerticalAlignment=VerticalAlignment.Center};
        void Add(string title,ComboBox field){
            var label=T(title,13,Gray);label.Margin=Gap(right:6);label.VerticalAlignment=VerticalAlignment.Center;
            actions.Children.Add(label);actions.Children.Add(field);
        }
        Add("类型",kind);Add("来源",site);Add("每站上限",limit);
        view=ButtonFor("查看本地",()=>_=Run("view"));
        update=ButtonFor("联网更新",()=>_=Run("online"),true);
        load=ButtonFor("导入预览",Import);
        stop=ButtonFor("停止",Cancel);
        foreach(var b in new[]{view,load,update,stop}){b.Margin=Gap(right:8);b.Padding=new(11,5,11,5);b.Height=32;actions.Children.Add(b);}
        stop.Visibility=Visibility.Collapsed;
        status.Margin=Gap(top:9);status.TextWrapping=TextWrapping.Wrap;
        AddAccountControls();title.Margin=Gap(right:350);
        var head=Stack(Layer(title,accountRow),info,actions,status);head.Margin=new(22,17,20,14);
        var dock=new DockPanel();DockPanel.SetDock(head,Dock.Top);dock.Children.Add(head);
        var hint=T("选择一个社区类型，开始查看求译需求",16,Gray);hint.HorizontalAlignment=HorizontalAlignment.Center;hint.VerticalAlignment=VerticalAlignment.Center;
        browser.Visibility=Visibility.Hidden;
        dock.Children.Add(Box(Layer(hint,browser),Light,BorderColor,0));Content=dock;
        kind.SelectionChanged+=(_,_)=>{browser.Visibility=Visibility.Hidden;status.Text="当前类型 · "+kind.SelectedItem+"　每个类型单独保存，不影响其他榜单。";};
        site.ToolTip="来源和每站上限只控制本次联网更新。查看本地时可搜索站名。";
        update.ToolTip="选择哔咔或两站时，请先登录哔咔。单独选择 E-Hentai 无需登录。";
        Closed+=(_,_)=>{disposed=true;Cancel();browser.Dispose();};
    }
    void Cancel(){
        try{if(process is {HasExited:false}){process.StandardInput.WriteLine();process.StandardInput.Flush();}}catch{}
        stop.IsEnabled=false;status.Text="正在停止更新…";
    }
    void Import(){
        var file=new Microsoft.Win32.OpenFileDialog{Title="本地预览 · 作品与评论或已有汇总",Filter="评论或汇总|*.csv;*.json"};
        if(file.ShowDialog(this)==true)_=Run("import",file.FileName);
    }
    static bool IsLocal(string uri,string path)=>Uri.TryCreate(uri,UriKind.Absolute,out var u)&&u.IsFile&&
        string.Equals(u.LocalPath,path,StringComparison.OrdinalIgnoreCase);
    async Task Display(string file){
        if(browser.CoreWebView2==null){
            var env=await CoreWebView2Environment.CreateAsync(null,Combine(Engine.Storage,"BoardReader"),
                new CoreWebView2EnvironmentOptions("--disable-background-networking --disable-extensions"));
            if(disposed)return;
            browser.Visibility=Visibility.Visible;
            await browser.EnsureCoreWebView2Async(env);
            if(disposed)return;
            var core=browser.CoreWebView2??throw new InvalidOperationException();
            core.Settings.AreHostObjectsAllowed=false;core.Settings.IsWebMessageEnabled=false;
            core.Settings.AreDevToolsEnabled=false;
            core.NavigationStarting+=(_,e)=>{if(e.Uri!="about:blank"&&!IsLocal(e.Uri,allowed))e.Cancel=true;};
            core.PermissionRequested+=(_,e)=>e.State=CoreWebView2PermissionState.Deny;
            core.DownloadStarting+=(_,e)=>e.Cancel=true;
            core.NewWindowRequested+=(_,e)=>{
                e.Handled=true;
                if(e.IsUserInitiated&&Uri.TryCreate(e.Uri,UriKind.Absolute,out var u)&&u.Scheme=="https"&&u.Host=="e-hentai.org"&&u.AbsolutePath.StartsWith("/g/"))
                    try{Process.Start(new ProcessStartInfo(u.AbsoluteUri){UseShellExecute=true});}catch{}
            };
        }
        allowed=GetFullPath(file);browser.Visibility=Visibility.Visible;
        var nav=new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        void Complete(object? sender,CoreWebView2NavigationCompletedEventArgs args)=>nav.TrySetResult(args.IsSuccess);
        browser.NavigationCompleted+=Complete;
        try{
            (browser.CoreWebView2??throw new InvalidOperationException()).Navigate(new Uri(allowed).AbsoluteUri);
            if(!await nav.Task.WaitAsync(TimeSpan.FromSeconds(12)))throw new InvalidDataException();
        }finally{browser.NavigationCompleted-=Complete;}
    }
    internal async Task Run(string action,string? input=null){
        if(active||disposed)return;
        bool online=action=="online";
        var id=menu[(string)kind.SelectedItem];var dir=Folder(id);
        var source=new[]{"both","eh","pika"}[site.SelectedIndex];
        if(!File.Exists(Exe)){status.Text="未找到社区榜单组件。";return;}
        if(action=="view"&&!File.Exists(Combine(dir,"汇总.json"))){status.Text="此类型还没有本地榜单。可以导入评论，或点击「联网更新」。";return;}
        if(online){
            if(RequiresPica&&(expired||!HasSession)&&!ManageAccount(true))return;
            string auth=source=="eh"?"":"哔咔将使用本工作台的登录。";
            if(MessageBox.Show(this,$"读取{site.SelectedItem}的作品信息和求译评论，每站最多 {limit.SelectedItem} 部。{auth}\n不会上传本地稿件或调用模型。",Title,MessageBoxButton.OKCancel)!=MessageBoxResult.OK)return;
        }
        void Busy(bool flag){
            active=flag;UpdateAccount();
            foreach(var c in new Control[]{kind,site,limit,view,update,load})c.IsEnabled=!flag;
            stop.Visibility=flag&&online?Visibility.Visible:Visibility.Collapsed;
            stop.IsEnabled=flag;
        }
        Busy(true);status.Text=online?"正在更新所选类型…":"正在整理本地榜单…";
        try{
            Directory.CreateDirectory(dir);
            var start=new ProcessStartInfo(Exe){WorkingDirectory=dir,UseShellExecute=false,CreateNoWindow=true,
                RedirectStandardOutput=true,RedirectStandardError=true,RedirectStandardInput=true,StandardOutputEncoding=Encoding.UTF8};
            start.Environment["SHIBA_BOARD_DESKTOP"]="1";
            start.Environment["SHIBA_BOARD_PROFILE"]=PicaProfile;
            foreach(var a in new[]{"-topic",id,"-out",dir,"-books",limit.SelectedItem.ToString()!,input!=null?"-preview":"-library",input??(online?source:"view")})
                start.ArgumentList.Add(a);
            using var p=Process.Start(start)??throw new InvalidOperationException();
            process=p;
            var err=p.StandardError.BaseStream.CopyToAsync(Stream.Null);
            string line="";bool needLogin=false;
            while(await p.StandardOutput.ReadLineAsync() is string text){
                if(text=="SHIBA_PICA_AUTH_REQUIRED"){needLogin=true;continue;}
                line=Fields.Brief(text,130);
                if(!disposed)status.Text=line;
            }
            await p.WaitForExitAsync();await err;
            if(disposed)return;
            if(needLogin){
                expired=true;
                status.Text="哔咔登录失效或访问受限，请点右上角「重新登录」并核实账号权限。"+(source=="both"?" 已保存的结果可以在「查看本地」打开。":"");
                return;
            }
            var file=Combine(dir,input==null?"求汉化榜.html":"导入预览.html");
            if(p.ExitCode!=0){status.Text=(line==""?"未成功更新。":line)+(online?" 可查看已保存的本地结果。":"");return;}
            await Display(file);
            status.Text=input==null?"当前类型 · "+kind.SelectedItem+"　"+line:"本地预览 · 未写入在线榜单。原始评论按类型筛选，既有汇总沿用原统计。";
        }catch{if(!disposed)status.Text="打开失败，请检查榜单组件、WebView2 或输入格式。";}
        finally{process=null;if(!disposed)Busy(false);}
    }
    internal async Task Test(string path){
        if(menu.Count!=18)throw new Exception("topic menu");
        if(!RequiresPica||accountRow.Visibility!=Visibility.Visible)throw new Exception("login entry");
        site.SelectedIndex=1;
        if(RequiresPica||accountRow.Visibility!=Visibility.Collapsed)throw new Exception("EH login");
        site.SelectedIndex=2;
        if(!RequiresPica||signIn.Content.ToString()!="登录哔咔")throw new Exception("login default");
        expired=true;UpdateAccount();
        if(signIn.Content.ToString()!="重新登录")throw new Exception("session expiry");
        expired=false;site.SelectedIndex=0;
        var prompt=new PicaLogin(this,true,false);
        prompt.WindowStartupLocation=WindowStartupLocation.Manual;prompt.Left=-2820;prompt.Top=-2900;prompt.ShowInTaskbar=false;
        prompt.Show();prompt.Close();
        kind.SelectedItem="日常";
        await Run("import",path);
        var result=browser.CoreWebView2==null?"":await browser.ExecuteScriptAsync("document.body.innerText");
        if(!result.Contains("RainStation")||result.Contains("WrongTopic")||result.Contains("PicaYuri"))throw new Exception("board import "+status.Text);
    }
}
