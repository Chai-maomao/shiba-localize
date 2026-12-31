namespace Shiba;
internal partial class Desk {
    sealed record PastMessage(string At,string Title,string Body);
    static string HistoryPath(Job job,string phase){
        if(!Engine.StageNames.ContainsKey(phase))throw new DeskError("未知节点。");
        int version=phase is "SCOPE" or "READ"?0:job.Version;
        return Combine(job.Dir,$".desk-{version:000}-{phase}.jsonl");
    }
    void Record(Job job,string label,string message){
        if(label is "流式" or "用量" or "你")return;
        try{
            string file=HistoryPath(job,job.Phase);
            if(File.Exists(file)&&File.GetAttributes(file).HasFlag(FileAttributes.ReparsePoint))return;
            var entry=new PastMessage(DateTime.Now.ToString("MM-dd HH:mm:ss"),label,Fields.Brief(message,10000));
            File.AppendAllText(file,JsonSerializer.Serialize(entry)+Environment.NewLine);
        }catch{notices[job.Dir]="本次节点记录未能保存。";}
    }
    static IEnumerable<PastMessage> Previous(Job job,string phase){
        var file=HistoryPath(job,phase);
        if(!File.Exists(file)||File.GetAttributes(file).HasFlag(FileAttributes.ReparsePoint))yield break;
        foreach(var line in File.ReadLines(file)){
            PastMessage? row;
            try{row=JsonSerializer.Deserialize<PastMessage>(line);}catch(JsonException){continue;}
            if(row!=null)yield return row;
        }
    }
    // Link targets are derived here from the job and the trusted workflow step.
    // Do not interpret paths, URLs or Markdown embedded in a model response.
    static bool SafeArtifact(Job j,string path,bool folder=false){
        try{
            var root=GetFullPath(j.Dir);
            if(!GetFullPath(path).StartsWith(root+DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase))return false;
            if(!Regular(GetDirectoryName(root)!,true)||!Regular(root,true))return false;
            var dir=root;
            foreach(string part in GetRelativePath(root,GetDirectoryName(path)!).Split(DirectorySeparatorChar)){
                if(part==".")continue;
                if(part==".."||part==""||!Regular(dir=Combine(dir,part),true,true))return false;
            }
            return Regular(path,folder,true);
        }catch{return false;}
    }
    void OpenArtifact(Job job,string file,string kind){
        if(!SafeArtifact(job,file,kind=="folder")){
            MessageBox.Show(this,"这份文件已移动或不可用，请在任务文件中检查。",Title);return;
        }
        try{
            var now=Job.Read(job.Dir);
            if(kind=="folder")Open(file);
            else if(kind=="proof")ViewProof(null,file);
            else if(kind=="review")ViewProof(now.Version==job.Version&&now.Phase=="LOCALIZE"&&!now.AtEnd&&now.Epoch==job.Epoch?now:null,file);
            else if(kind=="edit"&&now.Phase=="REVIEW"&&file==now.Markdown)Open(file,true);
            else if(kind=="picture"){
                var pic=new BitmapImage();
                using(var f=File.OpenRead(file)){
                    pic.BeginInit();pic.CacheOption=BitmapCacheOption.OnLoad;pic.DecodePixelWidth=1280;pic.StreamSource=f;pic.EndInit();
                }
                pic.Freeze();
                MessageWindow("日文附页 · "+GetFileName(file),new Image{Source=pic,Stretch=Stretch.Uniform},false);
            }
            else if(new FileInfo(file).Length<=4*1024*1024)
                MessageWindow(GetFileName(file)+" · 只读",Selectable(File.ReadAllText(file)),false);
            else Open(GetDirectoryName(file)!);
        }catch{MessageBox.Show(this,"未能打开交接文件，请核对文件是否仍然可用。",Title);}
    }
    FrameworkElement ArtifactLinks(Job job,string journal,string role,string at){
        var row=new WrapPanel{Margin=new(4,4,3,6)};
        var fields=role.Split('·',2,StringSplitOptions.TrimEntries);
        var part=fields.Length==2&&fields[1] is "对象一" or "对象二"?fields[1]:"";
        if(part!="")role=fields[0];
        var label=T(at+"   "+(part==""?"":part+" · ")+(role=="校样"?"校样":Engine.RoleLabel(role)+"交稿"),12,Gray);
        label.Margin=Gap(right:9);row.Children.Add(label);
        var name=GetFileName(journal);
        var parts=name.Split('-');
        if(!journalName.IsMatch(name)||!int.TryParse(parts[1],out int version))return row;
        var j=job with{Version=version,Part=part};
        void Add(string caption,string path,string kind="folder"){
            if(!SafeArtifact(j,path,kind=="folder"))return;
            var text=T(caption,13,"#1263AA");text.TextDecorations=TextDecorations.Underline;text.MaxWidth=196;
            var link=ButtonFor(text,()=>OpenArtifact(j,path,kind),false,true);
            link.ToolTip=path;link.MinHeight=25;link.Padding=new(2,2,2,2);link.Margin=Gap(right:10);
            System.Windows.Automation.AutomationProperties.SetName(link,"打开"+caption);
            row.Children.Add(link);
        }
        IEnumerable<string> Options(string dir,params string[] extensions){
            if(!SafeArtifact(j,dir,true))return [];
            try{return Directory.EnumerateFiles(dir).Where(f=>extensions.Contains(GetExtension(f).ToLowerInvariant()))
                .OrderByDescending(File.GetLastWriteTimeUtc).Take(3).ToArray();}catch{return [];}
        }
        if(role=="整理"){
            Add("人物.md",j.Markdown,"edit");
            Add("头像",Combine(j.Dir,"A","avatars"));
        }else if(role=="制页"){
            var b=Combine(j.Edition,"B");var pages=Combine(b,"pages");
            Add("日文校样",Combine(b,"proof.html"),"proof");
            try{
                var manifest=Combine(pages,"manifest.json");
                if(SafeArtifact(j,manifest)&&new FileInfo(manifest).Length<=262144){
                    using var doc=JsonDocument.Parse(File.ReadAllBytes(manifest));
                    foreach(var (id,title) in new[]{("notice","扉页"),("people","人物介绍"),("relations","人物关系")}){
                        var set=doc.RootElement.Get("placement").Get(id);
                        if(set.ValueKind!=JsonValueKind.Array||set.GetArrayLength()==0||set[0].ValueKind!=JsonValueKind.String)continue;
                        var file=set[0].GetString()!;
                        if(System.Text.RegularExpressions.Regex.IsMatch(file,@"\A[0-9]{3}\.jpg\z"))
                            Add(title+(set.GetArrayLength()>1?$" 1/{set.GetArrayLength()}":""),Combine(pages,file),"picture");
                    }
                }
            }catch{/* A missing or older manifest can still be inspected via the folder. */}
            Add("全部附页",pages);Add("日文合刊",Combine(j.Edition,"日文合刊"));
        }else if(role=="分段"){
            foreach(var key in new[]{"对象一","对象二"})
                Add(key,Combine(j.Edition,key,"C","临时","汉化工作区","原稿"));
            Add("日文合刊",Combine(j.Edition,"日文合刊"));
        }else if(role=="收尾"){
            Add("整书成图",Combine(j.Workspace,"交付","zh-cn"));
            Add("交付目录",Combine(j.Workspace,"交付"));
        }else if(role=="汉化"||role=="校样"){
            var deliver=Combine(j.Workspace,"交付");
            if(role=="汉化"){
                Add("简中成品",Combine(deliver,"zh-cn"));Add("交付目录",deliver);
                Add("校对记录",Combine(j.Workspace,"校对台账"));
            }
            foreach(var f in new[]{Combine(j.Workspace,"工作台校样"),deliver,j.Workspace}
                .SelectMany(folder=>Options(folder,".html",".htm")).Take(3))Add(GetFileName(f),f,"review");
        }else if(role is "初译" or "嵌字" or "原文校对" or "版面校对"){
            var dir=Combine(j.Workspace,"回稿",role);
            foreach(var f in Options(dir,".md",".txt",".json"))Add(GetFileName(f),f,"text");
            Add(role+"回稿",dir);
            if(role=="嵌字")Add("嵌字成图",Combine(j.Workspace,"交付","zh-cn"));
            if(role is "原文校对" or "版面校对")Add("校对记录",Combine(j.Workspace,"校对台账"));
        }
        if(row.Children.Count==1)row.Children.Add(T("文件暂不可用",12,Gray));
        return row;
    }
    FrameworkElement HistoryView(Job job,string phase){
        var name=Engine.StageNames[phase];
        var panel=Stack(T(name,22,Ink,true),Info("只读回看　·　"+(phase is "SCOPE" or "READ"?"项目记录":$"第 {job.Version} 版")));
        var files=new WrapPanel{Margin=Gap(top:10,bottom:6)};
        void ShowDir(string title,string path){
            if(!Directory.Exists(path))return;
            var button=IconButton("\uE8B7",title,()=>Open(path));button.Margin=Gap(bottom:4,right:8);
            files.Children.Add(button);
        }
        if(phase is "READ" or "REVIEW"){
            var approved=Combine(job.Edition,"B","input");
            var path=phase=="REVIEW"&&job.Phase!="REVIEW"&&Directory.Exists(approved)?approved:Combine(job.Dir,"A");
            ShowDir("头像",Combine(path,"avatars"));
            string md=Combine(path,"人物.md");
            if(File.Exists(md))files.Children.Add(ButtonFor("查看人物稿",()=>{
                try{MessageWindow("人物稿 · 只读",Selectable(File.ReadAllText(md)),false);}
                catch{MessageBox.Show(this,"人物稿暂不可读。");}
            }));
        }
        if(phase is "DESIGN" or "DONE"){
            ShowDir("试排记录",Combine(job.Edition,"B","工作台校样"));
            ShowDir("日文附页",Combine(job.Edition,"B","pages"));ShowDir("日文合刊",Combine(job.Edition,"日文合刊"));
        }
        if(job.SplitEditors&&phase is "SPLIT" or "LOCALIZE" or "MERGE" or "DONE"){
            foreach(var key in new[]{"对象一","对象二"})
                ShowDir(key,Combine(job.Edition,key,"C","临时","汉化工作区"));
            if(phase is "MERGE" or "DONE")ShowDir("整书交付",Combine(job.Edition,"C","临时","汉化工作区","交付"));
        }else if(phase is "LOCALIZE" or "DONE"){
            ShowDir("回稿",Combine(job.Workspace,"回稿"));ShowDir("校样",Combine(job.Workspace,"工作台校样"));ShowDir("交付",Combine(job.Workspace,"交付"));
        }
        panel.Tag=new HistoryTarget(job.Dir,HistoryPath(job,phase));
        var erase=DeleteHistoryButton(job,phase,()=>Window.GetWindow(panel));
        files.Children.Add(erase);
        panel.Children.Add(files);
        if(phase=="DONE")panel.Children.Add(Info(UsageBook.Summary(job.Dir)));
        int count=0;
        try{
            foreach(var row in Previous(job,phase)){
                if(row.Title=="交接文件"){panel.Children.Add(ArtifactLinks(job,HistoryPath(job,phase),row.Body,row.At));count++;continue;}
                if(ToolRow(row.Title)){FoldTool(panel,row.Title,row.At,row.Body);count++;continue;}
                var info=T(row.At+"　"+row.Title,12,Gray,true);info.Margin=Gap(top:12,bottom:4);
                panel.Children.Add(info);panel.Children.Add(Selectable(row.Body));count++;
                MessageFolders(panel,job,row.Title,row.Body,HistoryPath(job,phase));
            }
        }catch{panel.Children.Add(Info("部分记录暂不可读。",true));}
        if(count==0)panel.Children.Add(Info("这个节点暂无已保存的公开消息。"));
        panel.Margin=new(20,12,20,18);return panel;
    }
    void MessageWindow(string title,FrameworkElement content,bool history,Job? job=null,string? phase=null){
        var win=new Window{Title=title,Owner=this,ShowInTaskbar=!history,Width=648,Height=Math.Min(660,SystemParameters.WorkArea.Height),
            WindowStartupLocation=WindowStartupLocation.CenterOwner,Background=Brushes.White,FontFamily=FontFamily};
        var panel=new DockPanel();
        var close=ButtonFor(history?"退出":"关闭",()=>win.Close(),!history);
        close.IsCancel=true;var actions=Row(close);
        if(history&&job!=null&&phase!=null){
            var back=ButtonFor("返回当前节点",()=>_=Rollback(job,phase,win),true);
            back.IsEnabled=Affected(job,phase).Length>0;
            back.Margin=Gap(left:10);
            back.ToolTip=back.IsEnabled?"回到「"+StageTitle(phase)+"」末尾，确认后撤回后续阶段。":"只能返回已完成的较早节点。";
            ToolTipService.SetShowOnDisabled(back,true);
            actions.Children.Add(back);
        }
        actions.HorizontalAlignment=HorizontalAlignment.Right;actions.Margin=new(12);
        DockPanel.SetDock(actions,Dock.Bottom);panel.Children.Add(actions);
        panel.Children.Add(new ScrollViewer{Content=content,VerticalScrollBarVisibility=ScrollBarVisibility.Auto,Margin=new(10)});
        win.Tag=content.Tag;win.Content=panel;win.Show();
    }
    Button ReviewStep(Job job,string phase,FrameworkElement content,bool reached){
        var btn=ButtonFor(content,()=>MessageWindow("回看 · "+Engine.StageNames[phase],HistoryView(job,phase),true,job,phase),false,true);
        btn.HorizontalContentAlignment=HorizontalAlignment.Stretch;btn.Padding=new(0,3,0,3);
        btn.IsEnabled=reached;btn.ToolTip=reached?"回看"+Engine.StageNames[phase]:"尚未开始";
        if(job.DeskTools&&phase=="LOCALIZE")BindLocalizeTip(job,btn,reached);
        System.Windows.Automation.AutomationProperties.SetName(btn,"回看"+Engine.StageNames[phase]);
        return btn;
    }
}
