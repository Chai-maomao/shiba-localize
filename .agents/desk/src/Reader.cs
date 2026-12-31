using Microsoft.Web.WebView2.Wpf;
using Microsoft.Web.WebView2.Core;
namespace Shiba;

internal partial class Desk {
    static string? TypeOf(string file){
        try{
            var buf=new byte[1024*128];
            using var f=File.Open(file,FileMode.Open,FileAccess.Read,FileShare.ReadWrite);
            var s=Encoding.UTF8.GetString(buf,0,f.Read(buf));
            if(GetFileName(file).StartsWith("复查-")&&s.Contains("id=\"trial\""))return "本地复查";
            if(GetFileName(file).StartsWith("试排-")&&s.Contains("id=\"trial\""))return "未通过试排";
            if(s.Contains("kr-feedback")&&!s.Contains("id=\"kr-config\""))return null;
            if(s.Contains("id=\"kr-config\""))return s.Contains("柴猫猫汉化</title>")||s.Contains("id=\"reader-options\"")||s.Contains("id=\"book\"")||s.Contains("reader.css")?"对照阅读":"批注校样";
            if(s.Contains("lettering-fonts-1")||s.Contains("<script type=\"application/json\" id=\"data\">")||s.Contains("id=\"proof-data\""))return "分组与选字";
            if(GetFileName(file)=="proof.html"&&s.Contains("class=\"photos\""))return "人物附页";
        }catch{}
        return null;
    }
    static string? LatestTrial(Job j){
        try{
            var folder=Combine(j.Edition,"B","工作台校样");
            if(!Directory.Exists(folder)||File.GetAttributes(folder).HasFlag(FileAttributes.ReparsePoint))return null;
            return Directory.EnumerateFiles(folder,"试排-*.html").OrderByDescending(x=>x)
                .FirstOrDefault(x=>!File.GetAttributes(x).HasFlag(FileAttributes.ReparsePoint)&&TypeOf(x)=="未通过试排");
        }catch{return null;}
    }
    async void ChooseHtml(Job? j){
        var d=new Microsoft.Win32.OpenFileDialog{Title="打开校样，或选择 B 目录中的 layout.json 本地复查",Filter="校样或旧版制页清单|*.html;*.htm;layout.json|仅制页清单|layout.json"};
        if(j!=null)d.InitialDirectory=j.Stage;
        if(d.ShowDialog(this)!=true)return;
        if(GetFileName(d.FileName)=="layout.json"){
            if(MessageBox.Show(this,"将使用同目录 input 中的定稿和头像，在本机复查保存的版式。结果另存于工作台的「旧版复查」目录。不会调用模型或改动原任务。",Title,MessageBoxButton.OKCancel)!=MessageBoxResult.OK)return;
            try{Mouse.OverrideCursor=Cursors.Wait;ViewProof(null,await engine.Recheck(d.FileName));}
            catch(Exception e){MessageBox.Show(this,e is DeskError?e.Message:"复查失败，请检查目录权限。",Title);}
            finally{Mouse.OverrideCursor=null;}
            return;
        }
        if(TypeOf(d.FileName)==null){MessageBox.Show(this,"未识别为工作流生成的页面。回传的 HTML 请在原校样中用「手动交回」导入。",Title);return;}
        if(MessageBox.Show(this,"仅打开你信任的工作流生成页。此网页会在本机运行交互脚本。",Title,MessageBoxButton.OKCancel)!=MessageBoxResult.OK)return;
        var owner=engine.Recent().FirstOrDefault(x=>x.Phase=="LOCALIZE"&&d.FileName.StartsWith(x.Stage+DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase));
        ViewProof(owner??j,d.FileName);
    }
    UIElement ProofPanel(Job j){
        var body=new StackPanel();
        body.Children.Add(Info(j.Phase=="DESIGN"?"试排仅供检查。标红区域可能溢出，展开清单可核对提交内容。":"保存方案或导出标记后自动交回，匹配等待中的校样会继续汉化。草稿仅保存在本机。"));
        var row=Row(ButtonFor("选择本地 HTML",()=>ChooseHtml(j)),ButtonFor("刷新列表",Draw));
        row.Margin=Gap(10,bottom:6);row.Children[0].SetValue(MarginProperty,Gap(right:9));body.Children.Add(row);
        int count=0;
        if(j.Version>0)foreach(string r in j.SplitEditors?new[]{"C","对象一","对象二","B"}:new[]{"C","B"}){
            string stage=r switch{"C"=>(j with{Part=""}).Workspace,"B"=>Combine(j.Edition,r),_=>(j with{Part=r}).Workspace};
            foreach(string dir in new[]{Combine(stage,"工作台校样"),stage,Combine(stage,"交付")}){
                if(!Directory.Exists(dir)||File.GetAttributes(dir).HasFlag(FileAttributes.ReparsePoint))continue;
                foreach(var file in Directory.EnumerateFiles(dir,"*.html").OrderByDescending(File.GetLastWriteTimeUtc).Take(50)){
                    if(File.GetAttributes(file).HasFlag(FileAttributes.ReparsePoint))continue;
                    var kind=TypeOf(file);if(kind==null)continue;
                    var label=T($"{kind}　{GetFileName(file)}",14,Ink,true);label.Margin=Gap(right:136);
                    var open=ButtonFor("打开",()=>ViewProof(j,file),false,true);open.HorizontalAlignment=HorizontalAlignment.Right;
                    var name=Stack(label,Info(File.GetLastWriteTime(file).ToString("MM.dd  HH:mm")+"　"+(r=="C"?"汉化":r=="B"?"日文":r)));
                    var box=Box(Layer(name,open),Paper,BorderColor,7,10);box.Margin=Gap(top:8);
                    body.Children.Add(box);count++;
                }
            }
        }
        if(count==0)body.Children.Add(Info("本版暂时没有可打开的校样。生成后点「刷新列表」。"));
        return new ScrollViewer{Content=body,VerticalScrollBarVisibility=ScrollBarVisibility.Auto,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled};
    }
    async void ViewProof(Job? j,string file){
        try{
            var w=MakeReader(j,file);
            w.Show();await w.LoadPage();
        }catch(Exception ex){MessageBox.Show(this,"阅读窗口未能加载。请检查 Edge WebView2 运行时。\n"+Fields.Brief(ex.Message),Title);}
    }
}
internal sealed partial class ReaderWindow : Window {
    readonly WebView2 web=new();
    readonly TextBlock state=T("正在打开…",13,Gray);
    readonly Engine engine;readonly string page;
    readonly Job? job;
    public Func<Job,string,string>? Report;
    string? downloaded;
    public ReaderWindow(Engine e,Job? j,string file){
        engine=e;page=GetFullPath(file);
        if(j?.Phase=="LOCALIZE"&&!j.AtEnd&&page.StartsWith(j.Workspace+DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase))job=j;
        Title="校样阅读　"+GetFileName(page);Width=1180;Height=850;
        MaxHeight=SystemParameters.WorkArea.Height;MaxWidth=SystemParameters.WorkArea.Width;
        WindowStartupLocation=WindowStartupLocation.CenterScreen;FontFamily=new("Microsoft YaHei UI");FontSize=14;
        var bar=new DockPanel{Margin=new Thickness(13,7,14,7)};
        var send=ButtonFor("手动交回",()=>_=Import(),false,true);send.IsEnabled=job!=null;DockPanel.SetDock(send,Dock.Right);
        if(job==null)send.ToolTip="仅当前汉化任务内的校样可以交回";
        bar.Children.Add(send);
        if(job!=null){
            var folder=ButtonFor("导出目录",OpenExports,false,true);
            DockPanel.SetDock(folder,Dock.Right);bar.Children.Add(folder);
        }
        var reset=ButtonFor("重置缩放",()=>web.ZoomFactor=1,false,true);
        DockPanel.SetDock(reset,Dock.Left);bar.Children.Add(reset);
        AddFontButtons(bar);
        state.Margin=Gap(left:10,right:12);bar.Children.Add(state);
        var panel=new DockPanel();DockPanel.SetDock(bar,Dock.Top);panel.Children.Add(bar);panel.Children.Add(web);Content=panel;
        Closed+=(_,_)=>web.Dispose();
    }
    public async Task<bool> TestReader(){
        for(int i=0;i<60;i++){
            await Task.Delay(150);
            if(await web.ExecuteScriptAsync("Boolean(window.koharuReview && document.getElementById('jp')?.naturalWidth)")=="true")return true;
        }
        return false;
    }
    public async Task LoadPage(){
        var profile=Combine(Engine.Storage,"Reader");
        if(job!=null&&Guid.TryParseExact(job.Epoch,"N",out _))profile+="-"+job.Epoch;
        var env=await CoreWebView2Environment.CreateAsync(null,profile,new CoreWebView2EnvironmentOptions("--disable-background-networking --disable-extensions"));
        if(!IsVisible)return;
        await web.EnsureCoreWebView2Async(env);
        if(!IsVisible)return;
        var c=web.CoreWebView2;
        c.Settings.AreHostObjectsAllowed=false;c.Settings.IsWebMessageEnabled=false;c.Settings.AreDevToolsEnabled=false;
        c.Settings.IsPasswordAutosaveEnabled=false;c.Settings.IsGeneralAutofillEnabled=false;
        c.NewWindowRequested+=(_,a)=>a.Handled=true;
        c.PermissionRequested+=(_,a)=>a.State=CoreWebView2PermissionState.Deny;
        var uri=new Uri(page);
        c.NavigationStarting+=(_,a)=>{if(!Uri.TryCreate(a.Uri,UriKind.Absolute,out var to)||!to.IsFile||to.IsUnc||!String.Equals(to.LocalPath,page,StringComparison.OrdinalIgnoreCase))a.Cancel=true;};
        c.AddWebResourceRequestedFilter("*",CoreWebView2WebResourceContext.All);
        c.WebResourceRequested+=(_,a)=>{
            var u=new Uri(a.Request.Uri);
            if(u.Scheme is "data" or "blob" || (u.IsFile&&!u.IsUnc&&u.LocalPath.StartsWith(GetDirectoryName(page)+DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase)))return;
            a.Response=env.CreateWebResourceResponse(null,403,"Blocked","");
        };
        if(job!=null)await InstallClickCheck(c);
        c.DownloadStarting+=(_,a)=>{
            var op=a.DownloadOperation;
            if(!op.Uri.StartsWith("blob:")||GetExtension(a.ResultFilePath).ToLowerInvariant() is not (".html" or ".json")){a.Cancel=true;return;}
            var def=a.GetDeferral();a.Handled=true;
            Dispatcher.BeginInvoke(new Action(async()=>{
            try{
            if(job!=null){
                if(!await ExportClicked(c)){a.Cancel=true;state.Text="未检测到保存或导出操作，请点击页面上的按钮。";return;}
                Directory.CreateDirectory(ExportDir);
                var ext=GetExtension(a.ResultFilePath).ToLowerInvariant();
                var path=Combine(ExportDir,DateTime.Now.ToString("yyyyMMdd-HHmmss-fff")+"-"+Guid.NewGuid().ToString("N")[..8]+"-"+GetFileNameWithoutExtension(page)[..Math.Min(48,GetFileNameWithoutExtension(page).Length)]+ext);
                a.ResultFilePath=path;
                WatchDownload(op,path);
                return;
            }
            var save=new Microsoft.Win32.SaveFileDialog{FileName=GetFileName(a.ResultFilePath),DefaultExt=GetExtension(a.ResultFilePath),Filter="导出文件|*"+GetExtension(a.ResultFilePath)};
            if(save.ShowDialog(this)!=true){a.Cancel=true;return;}
            if(GetExtension(save.FileName).ToLowerInvariant()!=GetExtension(a.ResultFilePath).ToLowerInvariant()){a.Cancel=true;return;}
            a.ResultFilePath=save.FileName;
            op.StateChanged+=(_,_)=>{
                if(op.State==CoreWebView2DownloadState.Completed){downloaded=save.FileName;state.Text="已导出到所选目录。";}
                if(op.State==CoreWebView2DownloadState.Interrupted)state.Text="导出未完成。";
            };
            }catch{a.Cancel=true;state.Text="无法保存导出文件，请检查目录权限。";}finally{def.Complete();}
            }));
        };
        c.NavigationCompleted+=(_,a)=>state.Text=a.IsSuccess?(job==null?"本地阅读　"+GetFileName(page):"保存方案或导出标记后自动交回，草稿仅本地保存。"):"加载失败　"+a.WebErrorStatus;
        web.Source=uri;
    }
    async Task Import(){
        if(job==null)return;
        var pick=new Microsoft.Win32.OpenFileDialog{Title="选择当前校样导出的选字或批注文件",Filter="选字方案和返修标记|*.json;*.html"};
        if(downloaded!=null)pick.FileName=downloaded;
        if(pick.ShowDialog(this)!=true)return;
        await SubmitFile(pick.FileName,true);
    }
}
