using Microsoft.Web.WebView2.Core;
namespace Shiba;

internal sealed partial class Engine {
    internal string Library=>Combine(Root,".agents","资源","本地字体");
    internal async Task<string> FontSamples(Job j,string file,CancellationToken ct){
        if(!j.DeskTools||j.AtEnd||j.Phase!="LOCALIZE"||Job.Read(j.Dir)!=j||
           !string.Equals(GetDirectoryName(file),Combine(j.Workspace,"工作台校样"),StringComparison.OrdinalIgnoreCase)||
           !Desk.Regular(file,false))throw new DeskError("请打开当前版本工作区中的选字校样。");
        var req=JsonSerializer.Serialize(new{path="工作台校样/"+GetFileName(file)});
        var r=await Run(py,Empty,["-I","-B","-X","utf8",Adapter,j.Workspace,"汉化","fonts"],ct,req);
        if(r.Code!=0)throw new DeskError(r.Out.StartsWith("审校提示")?Fields.Brief(r.Out,200):"未能刷新字体。请检查目录权限和字体文件。");
        if(Job.Read(j.Dir)!=j)throw new DeskError("岗位已切换，请在当前任务重新打开校样。");
        return r.Out;
    }
}
internal sealed class FontSources : Window {
    internal sealed record Source(string path,string target);
    internal static string Registry(Engine engine,Job? job)=>job==null?Combine(engine.Library,"字体来源.json"):Combine(engine.Library,"授权",job.Id+".json");
    internal static Source[] Read(Engine engine,Job? job){
        var name=Registry(engine,job);
        if(!Desk.Regular(name,false,true))return [];
        if(new FileInfo(name).Length>512*1024)throw new DeskError("字体来源清单过大。");
        using var doc=JsonDocument.Parse(File.ReadAllBytes(name));
        var top=doc.RootElement;
        if(top.S("job")!=(job?.Id??"")||top.Get("version").GetInt32()!=1)throw new DeskError("无法识别这份字体来源清单。");
        return top.Get("folders").Deserialize<Source[]>()??[];
    }
    internal static Source Check(string path){
        if(!IsPathFullyQualified(path)||path.StartsWith(@"\\")||path.AsSpan(2).Contains(':'))throw new DeskError("请选择本机字体文件夹。");
        var original=TrimEndingDirectorySeparator(GetFullPath(path));
        var folder=new DirectoryInfo(original);
        if(!folder.Exists||folder.Parent==null)throw new DeskError("请选择现有的字体子目录。");
        string resolved=GetPathRoot(original)!;
        foreach(string part in GetRelativePath(resolved,original).Split(DirectorySeparatorChar)){
            var node=new DirectoryInfo(Combine(resolved,part));
            if(!node.Exists)throw new DeskError("文件夹已移动。");
            resolved=node.Attributes.HasFlag(FileAttributes.ReparsePoint)
                ?node.ResolveLinkTarget(true)?.FullName??throw new DeskError("无法确认目录位置。"):node.FullName;
            if(resolved.StartsWith(@"\\")||resolved.Split(DirectorySeparatorChar).Contains(".cast-jobs",StringComparer.OrdinalIgnoreCase))
                throw new DeskError("请选择任务目录外的本机字体文件夹。");
        }
        return new(original,resolved);
    }
    internal static void Save(Engine engine,Job? job,IEnumerable<Source> entries){
        var rows=entries.ToArray();
        if(rows.Length>64)throw new DeskError("每个范围最多可添加 64 个字体目录。");
        var name=Registry(engine,job);
        string directory=GetDirectoryName(name)!;
        Directory.CreateDirectory(directory);
        string parent=engine.Root;
        foreach(var part in GetRelativePath(parent,directory).Split(DirectorySeparatorChar))Desk.Regular(parent=Combine(parent,part),true);
        Desk.Regular(name,false,true);
        var tmp=Combine(directory,Guid.NewGuid().ToString("N")+".tmp");
        using(var f=new FileStream(tmp,FileMode.CreateNew,FileAccess.Write,FileShare.None))
            JsonSerializer.Serialize(f,new{version=1,job=job?.Id??"",folders=rows});
        File.Move(tmp,name,true);
    }
    internal FontSources(Window owner,Engine engine,Job j){
        Owner=owner;ShowInTaskbar=false;Title="字体来源";FontFamily=owner.FontFamily;
        Width=612;Height=480;MaxWidth=SystemParameters.WorkArea.Width;MaxHeight=SystemParameters.WorkArea.Height;
        MinWidth=Math.Min(430,MaxWidth);MinHeight=Math.Min(300,MaxHeight);WindowStartupLocation=WindowStartupLocation.CenterOwner;
        var body=new DockPanel{Margin=new(22,18,22,15)};
        var shared=Read(engine,null).ToList();var local=Read(engine,j).ToList();
        var text=T("只读取所选目录下的字体文件。移除来源会撤销该范围的读取权限，原文件保留。",13,Gray);
        text.TextWrapping=TextWrapping.Wrap;text.Margin=Gap(top:7,bottom:12);
        var title=Stack(T("字体来源",19,Ink,true),text);
        DockPanel.SetDock(title,Dock.Top);body.Children.Add(title);
        var list=Stack();
        var message=T("",13,Rose);message.TextWrapping=TextWrapping.Wrap;message.Margin=Gap(bottom:6);
        var save=ButtonFor("保存来源",()=>{
            try{
                if(j!=Job.Read(j.Dir))throw new DeskError("任务阶段已改变，请重新打开。");
                var before=Read(engine,j);
                if(!before.SequenceEqual(local))Save(engine,j,local);
                if(!Read(engine,null).SequenceEqual(shared))Save(engine,null,shared);
                DialogResult=true;
            }catch(Exception ex){message.Text=ex is DeskError?ex.Message:"未能保存，请检查字库目录是否可写。";}
        },true);
        var close=ButtonFor("取消",()=>DialogResult=false,false,true);close.IsCancel=true;close.Margin=Gap(right:8);
        var buttons=Row(close,save);buttons.HorizontalAlignment=HorizontalAlignment.Right;
        var bottom=Stack(message,buttons);bottom.Margin=Gap(top:9);DockPanel.SetDock(bottom,Dock.Bottom);body.Children.Add(bottom);
        void Paint(){
            list.Children.Clear();
            void Group(List<Source> records,string title){
                var add=ButtonFor("添加目录",()=>{
                    var d=new Microsoft.Win32.OpenFolderDialog{Title="选择要授权的字体文件夹",Multiselect=true};
                    if(d.ShowDialog(this)!=true)return;
                    try{
                        var batch=d.FolderNames.Select(Check).ToArray();
                        foreach(var entry in batch)if(!records.Any(x=>string.Equals(x.target,entry.target,StringComparison.OrdinalIgnoreCase)))records.Add(entry);
                        message.Text="";Paint();
                    }catch(Exception ex){message.Text=ex is DeskError?ex.Message:"无法读取该目录。";}
                },false,true);
                add.Padding=new(8,4,8,4);add.MinHeight=31;add.Foreground=ColorOf(Accent);
                add.HorizontalAlignment=HorizontalAlignment.Right;
                var heading=Layer(T(title,14,Ink,true),add);heading.Margin=Gap(top:9,bottom:4);
                list.Children.Add(heading);
                foreach(var entry in records){
                    var remove=ButtonFor("移除",()=>{records.Remove(entry);Paint();},false,true);
                    remove.Foreground=ColorOf(Rose);remove.MinHeight=29;remove.Padding=new(7,4,7,4);
                    DockPanel.SetDock(remove,Dock.Right);
                    var row=new DockPanel();row.Children.Add(remove);
                    var path=T(entry.path,13,Ink);path.ToolTip=entry.path;row.Children.Add(path);
                    list.Children.Add(row);
                }
                if(records.Count==0)list.Children.Add(T("尚未添加目录",13,Gray));
                list.Children.Add(new Border{Height=1,Background=ColorOf(BorderColor),Margin=Gap(top:13)});
            }
            Group(local,"仅本任务");Group(shared,"所有新版任务");
            var lib=T("本地字库",14,Ink,true);lib.Margin=Gap(top:15,bottom:7);list.Children.Add(lib);
            var path=T(engine.Library,13,"#1263AA");path.TextDecorations=TextDecorations.Underline;
            var open=ButtonFor(path,()=>{try{Directory.CreateDirectory(engine.Library);Process.Start(new ProcessStartInfo(engine.Library){UseShellExecute=true});}catch{message.Text="无法打开本地字库。";}},false,true);
            open.Padding=Gap();open.MinHeight=26;open.HorizontalAlignment=HorizontalAlignment.Left;open.ToolTip=engine.Library;list.Children.Add(open);
        }
        Paint();body.Children.Add(new ScrollViewer{Content=list,VerticalScrollBarVisibility=ScrollBarVisibility.Auto,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled});
        Content=body;
    }
}
internal partial class Desk {
    void ManageFonts(Job j){
        try{if(new FontSources(this,engine,j).ShowDialog()==true)ShowTab(j,"HTML 校样");}
        catch(Exception ex){MessageBox.Show(this,ex is DeskError?ex.Message:"无法读取字体来源，请检查本地字库。",Title);}
    }
}
internal sealed partial class ReaderWindow {
    Button? refreshFace;
    readonly CancellationTokenSource fontStop=new();
    internal void AddFontButtons(DockPanel bar){
        if(job==null||!job.DeskTools||!IsFontProof(page)||
           !string.Equals(GetDirectoryName(page),Combine(job.Workspace,"工作台校样"),StringComparison.OrdinalIgnoreCase))return;
        refreshFace=IconButton("\uE72C","刷新字体",()=>_=ReloadFaces(),false,true);
        refreshFace.ToolTip="重新读取已绑定的字体和 Windows 基础中文字体，保留分组和选字。";
        DockPanel.SetDock(refreshFace,Dock.Left);bar.Children.Add(refreshFace);
        var source=ButtonFor("字体来源",async()=>{
            try{if(new FontSources(this,engine,job).ShowDialog()==true)await ReloadFaces();}
            catch{state.Text="未能打开字体来源，请检查本地配置。";}
        },false,true);
        DockPanel.SetDock(source,Dock.Left);bar.Children.Add(source);
        Closed+=(_,_)=>fontStop.Cancel();
    }
    static bool IsFontProof(string file){
        using var f=File.OpenRead(file);var buf=new byte[128*1024];
        var header=Encoding.UTF8.GetString(buf,0,f.Read(buf));
        return header.Contains("id=\"proof-data\"")||header.Contains("<script type=\"application/json\" id=\"data\">");
    }
    // Run only the local UI update in the hosted page. No host objects or web messages are enabled.
    internal async Task<bool> ReloadFaces(){
        if(job==null||refreshFace==null||!refreshFace.IsEnabled||web.CoreWebView2==null)return false;
        refreshFace.IsEnabled=false;state.Text="正在刷新字体，保留已选方案…";
        try{
            var payload=await engine.FontSamples(job,page,fontStop.Token);
            if(fontStop.IsCancellationRequested)return false;
            using var doc=JsonDocument.Parse(payload);
            var count=doc.RootElement.Get("faces").GetArrayLength();
            int skipped=doc.RootElement.Get("skipped").GetInt32();
            string token="font"+Guid.NewGuid().ToString("N");
            var bytes=Convert.ToBase64String(Encoding.UTF8.GetBytes(payload));
            await web.ExecuteScriptAsync("window."+token+"=''");
            for(int pos=0;pos<bytes.Length;pos+=240000){
                string part=bytes.Substring(pos,Math.Min(bytes.Length-pos,240000));
                await web.ExecuteScriptAsync("void(window."+token+"+='"+part+"')");
            }
            var ok=await web.ExecuteScriptAsync("""
            (()=>{
              const block=window.SLOT;delete window.SLOT;
              const data=JSON.parse(new TextDecoder().decode(Uint8Array.from(atob(block),c=>c.charCodeAt(0))));
              if(data.key!==cfg.key||!data.faces.length)return false;
              if(data.grouped){
                const arr=data.faces;
                if(arr.some(f=>f.samples.length!==items.length))return false;
                // Keep the recent-font order sent by the adapter on initial load and refresh.
                faces.splice(0,faces.length,...arr);localFonts.clear();$('faceCount').textContent=faces.length;
                const modal=$('choose'),grid=$('faces'),select=$('phrase');
                draw();
                let search=$('font-search');
                if(!search){
                   search=document.createElement('input');search.id='font-search';search.type='search';search.placeholder='搜索字体';
                   search.setAttribute('aria-label','搜索字体');search.style.cssText='width:100%;padding:8px 12px;box-sizing:border-box;margin:8px 0;border:1px solid #cbd9d4;border-radius:7px';
                   grid.before(search);
                   function filter(){
                     const q=search.value.trim().toLowerCase();
                     [...grid.children].forEach((b,i)=>b.style.display=!q||faces[i]?.name.toLowerCase().includes(q)?'':'none');
                   }
                   search.oninput=filter;new MutationObserver(filter).observe(grid,{childList:true});
                }
                if(modal.open&&select.onchange)select.onchange();
                if($('zoom').open)zoom(zoomIndex);
                const lost=fonts.filter(n=>n&&!find(n));
                notice(lost.length?'所选字体暂不可用，已保留名称，请重新激活或改选。':'当前可试 '+faces.length+' 款字体。');
                return true;
              }
              window.deskLiveRows=new Map(data.faces.map(f=>[f.name,f]));
              $('families').replaceChildren(...data.faces.map(f=>new Option(f.name,f.name)));
              activeRows.forEach((r,i)=>{
                 if(!r.native){
                    r.native=document.createElement('img');r.native.style.cssText='max-width:96%;max-height:180px;object-fit:contain';
                    r.demo.after(r.native);
                    const redraw=()=>{
                       const value=r.input.value.trim(),f=window.deskLiveRows.get(value);
                       r.native.hidden=!f||r.input.disabled;r.demo.style.display=r.native.hidden?'':'none';
                       if(r.native.hidden)return;
                       r.ticket=-1;r.local=value;r.found=true;r.native.src=f.samples[i].src;
                       r.cap.textContent='本机试字';
                       const lost=f.samples[i].missing;
                       r.hint.className='hint '+(lost?'bad':'good');
                       r.hint.textContent=lost?'缺字 '+lost:'已读取 '+value;
                    };
                    r.redraw=redraw;r.input.addEventListener('input',redraw);r.check?.addEventListener('change',redraw);
                 }
                 r.redraw();
              });
              inform('已刷新 '+data.faces.length+' 款字体，保留已选方案。');
              return true;
            })()
            """.Replace("SLOT",token));
            if(ok!="true")throw new DeskError("校样已变化，请重新打开当前选字页。");
            state.Text=$"现有 {count} 款字体，已保留分组和选择。"+(skipped>0?$"有 {skipped} 款未能试排。":"");
            state.ToolTip="要添加下载的字体，可在「字体来源」中选择所在目录。";
            return true;
        }catch(Exception ex){if(!fontStop.IsCancellationRequested)state.Text=ex is DeskError?ex.Message:"未能刷新字体，已保留原方案。";return false;}
        finally{refreshFace.IsEnabled=true;}
    }
}
