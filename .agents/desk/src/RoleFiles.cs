namespace Shiba;
internal partial class Desk {
    static string? StageFolder(Job j)=>j.Phase switch{
        "READ" or "REVIEW"=>Combine(j.Dir,"A"),"DESIGN"=>Combine(j.Edition,"B"),
        "SPLIT" or "LOCALIZE" or "MERGE"=>j.Stage,_=>null
    };
    static bool FolderAllowed(Job j,string path){
        if(path!=j.Dir)return SafeArtifact(j,path,true);
        try{return Regular(GetDirectoryName(path)!,true)&&Regular(path,true);}catch{return false;}
    }
    void VisitFolder(Job j,string path){
        if(FolderAllowed(j,path))Open(path);
        else MessageBox.Show(this,"目录已移动或不可用，请刷新任务文件。",Title);
    }
    Button BlueFolder(Job j,string path,string text){
        var caption=T(text,13,"#1263AA");caption.TextDecorations=TextDecorations.Underline;
        var link=ButtonFor(caption,()=>VisitFolder(j,path),false,true);
        link.ToolTip=path;link.MinHeight=24;link.Padding=new(3,2,3,2);link.Margin=Gap(right:8);
        System.Windows.Automation.AutomationProperties.SetName(link,"打开"+text);
        return link;
    }
    static readonly Dictionary<string,string[]> DeskFolders=new(){
        ["SPLIT"]=["原稿","附页"],["MERGE"]=[],
        ["READ"]=["原稿","avatars"],["REVIEW"]=["avatars"],["DESIGN"]=["pages","工作台校样","input"],
        ["LOCALIZE"]=["字体","原稿","工作台校样","译稿","校对台账","回稿","工程","交付","交付/zh-cn","用户反馈","临时","归档"]
    };
    FrameworkElement? FolderLinks(Job j,string message,bool waiting){
        if(!j.DeskTools||StageFolder(j) is not string home||!DeskFolders.TryGetValue(j.Phase,out var folders))return null;
        var panel=new WrapPanel{Margin=Gap(top:3,bottom:2)};
        if(waiting&&FolderAllowed(j,home))panel.Children.Add(BlueFolder(j,home,"本岗位工作区"));
        // An explicit link already opens the right object. Its parent path must
        // not also create shortcuts for a different, currently active object.
        string clean=InlineFile.Replace(message,m=>MessageTarget(j,m.Groups["path"].Value)!=null?"":m.Value).Replace('\\','/');
        foreach(var folder in folders){
            if(!clean.Contains(folder+"/",StringComparison.OrdinalIgnoreCase)&&!clean.Contains("「"+folder+"」")&&
               !clean.Contains(folder+"目录")&&!clean.Contains(folder+"文件夹")&&!clean.Contains("“"+folder+"”")&&
               !(folder=="字体"&&message.Contains("字体")&&waiting))continue;
            // Never turn a path supplied in a message into an executable or an external link.
            var path=Combine(home,folder.Replace('/',DirectorySeparatorChar));
            if(FolderAllowed(j,path))panel.Children.Add(BlueFolder(j,path,folder+"/"));
        }
        return panel.Children.Count>0?panel:null;
    }
    void MessageFolders(Panel parent,Job j,string title,string raw,string journal){
        if(!j.DeskTools||title=="你"||!journalName.IsMatch(GetFileName(journal)))return;
        bool stopped=title is "待机" or "暂停" or "错误" or "发送失败";
        if(!stopped&&!ModelLine(title))return;
        var links=FolderLinks(MessageJob(j,journal,title),raw,stopped);
        if(links!=null)parent.Children.Add(links);
    }
    Button OpenStageButton(Job job){
        var home=StageFolder(job)??job.Dir;
        var b=ButtonFor(Glyph("\uE8B7",16,Accent),()=>VisitFolder(job,home),false,true);
        b.ToolTip="打开本岗位工作区\n"+home;b.MinHeight=31;b.Width=31;b.Padding=new(4);
        System.Windows.Automation.AutomationProperties.SetName(b,"打开本岗位工作区");
        return b;
    }
    static Grid RuledTitle(string text,DateTime? time=null){
        var row=new Grid{Margin=Gap(top:10,bottom:10)};
        row.ColumnDefinitions.Add(new(){Width=GridLength.Auto});
        row.ColumnDefinitions.Add(new());row.ColumnDefinitions.Add(new(){Width=GridLength.Auto});
        var name=T(text,14,Ink,true);
        var rule=new Border{Height=1,Background=ColorOf("#D7E2DF"),Margin=new(12,0,12,0)};
        Grid.SetColumn(rule,1);row.Children.Add(name);row.Children.Add(rule);
        if(time.HasValue){
            var at=T(time.Value.ToLocalTime().ToString("MM.dd  HH:mm"),12,Gray);Grid.SetColumn(at,2);row.Children.Add(at);
        }
        return row;
    }
    sealed record FileEntry(string Role,string Title,string File,DateTime Edited,string Type);
    static DateTime LastFileTime(string path,bool directory){
        var time=File.GetLastWriteTimeUtc(path);
        if(directory)try{
            foreach(var item in new DirectoryInfo(path).EnumerateFileSystemInfos().Take(3000)){
                if(!item.Attributes.HasFlag(FileAttributes.ReparsePoint)&&item.LastWriteTimeUtc>time)time=item.LastWriteTimeUtc;
            }
        }catch(IOException){}catch(UnauthorizedAccessException){}
        return time;
    }
    static string FileRole(Job j)=>j.Phase switch{"READ"=>"人物整理岗","DESIGN"=>"日文制页岗",_=>RoleName(j)};
    static FileEntry[] TaskArtifacts(Job j){
        var items=new List<FileEntry>();
        void Add(string category,string label,string path,string kind="folder"){
            if(!(kind=="folder"?FolderAllowed(j,path):SafeArtifact(j,path)))return;
            try{items.Add(new(category,label,path,LastFileTime(path,kind=="folder"),kind));}catch{}
        }
        if(j.Mode!="localize"){
            Add("人物整理岗",j.Phase=="REVIEW"?"编辑人物稿":"人物稿",j.Markdown,j.Phase=="REVIEW"?"edit":"text");
            Add("人物整理岗","头像",Combine(j.Dir,"A","avatars"));
        }
        if(j.Version>0&&j.Mode is "full" or "ja"){
            Add("日文制页岗","日文附页",Combine(j.Edition,"B","pages"));
            Add(j.SplitEditors?"分段岗":"日文制页岗","日文合刊",Combine(j.Edition,"日文合刊"));
            Add("日文制页岗","试排记录",Combine(j.Edition,"B","工作台校样"));
        }
        if(j.Version>0&&j.SplitEditors){
            Add("分段岗","分段工作区",Combine(j.Edition,"S"));
            foreach(var part in new[]{"对象一","对象二"}){
                var work=Combine(j.Edition,part,"C","临时","汉化工作区");
                var group="汉化主编 · "+part;
                Add(group,"工作区",work);
                foreach(var name in new[]{"译稿","工程","工作台校样","交付","用户反馈","校对台账","回稿","字体"})
                    Add(group,name,Combine(work,name));
                Add(group,"主编说明",Combine(work,"开工说明.txt"),"text");
            }
            Add("收尾岗","合稿工作区",Combine(j.Edition,"收尾"));
            Add("收尾岗","整书交付",Combine(j.Edition,"C","临时","汉化工作区","交付"));
            Add("收尾岗","成图",Combine(j.Edition,"C","临时","汉化工作区","交付","zh-cn"));
        }
        else if(j.Version>0&&j.Mode is "full" or "localize"){
            void C(string cat,string title,params string[] segments)=>Add(cat,title,Combine([j.Workspace,..segments]));
            C("汉化主编","汉化交付","交付");C("汉化主编","译稿","译稿");C("汉化主编","用户反馈","用户反馈");
            C("汉化主编","审校记录","校对台账");C("汉化主编","HTML 校样","工作台校样");
            Add("汉化主编","主编说明",Combine(j.Workspace,"开工说明.txt"),"text");
            C("初译岗","初译回稿","回稿","初译");
            C("嵌字岗","嵌字工程","工程");C("嵌字岗","中文成图","交付","zh-cn");
            C("嵌字岗","本书字体","字体");C("嵌字岗","嵌字回稿","回稿","嵌字");C("嵌字岗","内部附页","临时","资料附页");
            foreach(var role in new[]{"原文校对","版面校对"}){
                C(role+"岗","校对回稿","回稿",role);C(role+"岗","逐页记录","校对台账",role);
            }
        }
        if(j.Phase is "READ" or "DESIGN" or "SPLIT" or "LOCALIZE" or "MERGE"&&!j.AtEnd)
            Add(FileRole(j),"本岗问题",Combine(j.Stage,"待确认.txt"),"text");
        return items.OrderByDescending(x=>x.Edited).ThenBy(x=>x.Title,StringComparer.Ordinal).ToArray();
    }
    UIElement GroupedFiles(Job j,bool active){
        var body=Stack();
        var shortcuts=new WrapPanel{Margin=Gap(bottom:4)};
        if(StageFolder(j) is string folder&&FolderAllowed(j,folder))shortcuts.Children.Add(BlueFolder(j,folder,"本岗位工作区"));
        if(FolderAllowed(j,j.Dir))shortcuts.Children.Add(BlueFolder(j,j.Dir,"任务目录"));
        var refresh=SmallAction("刷新列表",Draw);refresh.MinHeight=25;refresh.Padding=new(5,1,5,1);shortcuts.Children.Add(refresh);
        if(DeskId.IsMatch(j.Id))shortcuts.Children.Add(SmallAction("空间管理",()=>ManageSpace(j)));
        if(!j.AppBase&&j.Phase=="LOCALIZE"&&!j.AtEnd)shortcuts.Children.Add(SmallAction("字体来源",()=>ManageFonts(j)));
        body.Children.Add(shortcuts);
        void Link(WrapPanel row,string title,string path,string type){
            var control=IconButton(type=="folder"?"\uE8B7":type=="edit"?"\uE70F":"\uE8A5",title,()=>{
                if(type=="folder")VisitFolder(j,path);
                else OpenArtifact(j,path,type);
            });
            control.ToolTip=path;control.MinHeight=35;control.Padding=new(12,6,12,6);control.Margin=Gap(right:9,bottom:7);
            row.Children.Add(control);
        }
        foreach(var group in TaskArtifacts(j).GroupBy(x=>x.Role)){
            body.Children.Add(RuledTitle(group.Key,group.First().Edited));
            var links=new WrapPanel();
            foreach(var f in group)Link(links,f.Title,f.File,f.Type);
            if(group.Key==FileRole(j)&&!active&&!j.AtEnd&&j.Phase is "READ" or "DESIGN" or "SPLIT" or "LOCALIZE" or "MERGE"&&Engine.PendingQuestion(j)!=null&&!PendingProof(j))
                links.Children.Add(SmallAction("填写答复",()=>WriteReply(j)));
            body.Children.Add(links);
        }
        var general=new WrapPanel();
        if(SafeArtifact(j,UsageBook.Report(j.Dir)))Link(general,"Token 用量",UsageBook.Report(j.Dir),"text");
        if(SafeArtifact(j,Combine(j.Dir,"开工说明.txt")))Link(general,"旧版开工说明",Combine(j.Dir,"开工说明.txt"),"text");
        if(FolderAllowed(j,Combine(j.Dir,"回退存档")))Link(general,"回退存档",Combine(j.Dir,"回退存档"),"folder");
        if(general.Children.Count>0){body.Children.Add(RuledTitle("任务记录"));body.Children.Add(general);}
        if(!j.AppBase&&DeskId.IsMatch(j.Id)){
            body.Children.Add(TerminalAccess(j));
            body.Children.Add(RuledTitle("对话记录"));body.Children.Add(DeleteHistoryButton(j,null,()=>this));
        }
        return body;
    }
}
