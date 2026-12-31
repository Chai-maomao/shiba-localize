namespace Shiba;
internal partial class Desk {
    sealed record LocalFlow(SideCounts? N,int Read,int Returned,int DraftFiles,int Proof,int Choices,int Packages);
    static LocalFlow LocalFacts(Job j){
        var n=SideNumbers(j);
        int Count(string dir,string ext=""){
            string path=Combine(j.Workspace,dir);
            if(n==null||!SafeArtifact(j,path,true))return 0;
            try{return new DirectoryInfo(path).EnumerateFiles()
                .Where(f=>!f.Attributes.HasFlag(FileAttributes.ReparsePoint)&&f.Name.EndsWith(ext,StringComparison.OrdinalIgnoreCase))
                .Take(10000).Count();}catch{return 0;}
        }
        return new(n,Count(@"校对台账\通读",".ok"),Count(@"回稿\初译"),Count("译稿"),
            Count("工作台校样",".html"),Count("用户反馈"),Count("交付",".zip"));
    }
    StackPanel DetailRows(Job job,LocalFlow info,bool reached){
        var body=Stack();body.Width=338;
        var n=info.N;
        bool end=job.Phase is "DONE" or "MERGE"||job.Phase=="LOCALIZE"&&job.AtEnd;
        string step=end?"已完成":!reached?"尚未开始":StageState(job);
        var state=T(step,12,Accent,true);state.HorizontalAlignment=HorizontalAlignment.Right;
        body.Children.Add(Layer(T("简中汉化",16,Ink,true),state));
        if(reached&&sideSignals.TryGetValue(DraftKey(job),out var now)){
            var last=T("最近  "+now.Progress,12,Gray);last.Margin=Gap(top:5);body.Children.Add(last);
        }
        int i=0;
        void Row(string title,string note=""){
            var num=T((++i).ToString("00"),12,Gray);num.Width=28;
            var name=T(title,13,Ink);
            var values=T(note!=""?note:!reached?"待开始":"—",12,note!=""?Accent:Gray);
            DockPanel.SetDock(num,Dock.Left);DockPanel.SetDock(values,Dock.Right);
            var row=new DockPanel{Margin=Gap(top:9)};
            row.Children.Add(num);row.Children.Add(values);row.Children.Add(name);
            body.Children.Add(row);
        }
        if(job.SplitEditors){
            Row("通读、翻译与接句");
            Row("选字与校样");
            Row("嵌字、原文校对与版面校对");
            Row("主编核稿",end?"已交稿":job.Part);
            var note=T("进度由模型报告。各稿交齐后由收尾岗合稿、核对并交付。",12,Gray);
            note.Margin=Gap(top:12);note.TextWrapping=TextWrapping.Wrap;body.Children.Add(note);
            return body;
        }
        string Pages(int? count,int add=0)=>count==null?"":n?.Total is int total?$"{count} / {total+add} 页":$"{count} 页";
        Row(job.StudySheets?"合刊通读":"原稿通读",n==null?"":Pages(info.Read,n.Inserts));
        if(job.StudySheets){
            Row("资料页翻译",n==null?"":n.Stripped?"已移除":$"{n.Drafts} / {n.Inserts} 页");
            Row("资料页嵌字",n==null?"":n.Stripped?"已移除":$"{n.Printed} / {n.Inserts} 页");
        }
        Row("正文初译",info.Returned+info.DraftFiles>0?$"回稿 {info.Returned} · 译稿 {info.DraftFiles} 份":"");
        Row("选字与校样",info.Proof>0?$"校样 {info.Proof} · 反馈 {info.Choices} 份":"");
        Row("正文成图（含保留页）",Pages(n?.Exported));
        void Summary(string title,Signoffs? stamps,int? count){
            Row(title,stamps?.OneLine??(count!=null?"回执 "+Pages(count):""));
            if(stamps is {Pending:>0}){
                var note=T("待修页  "+stamps.Pages,12,Gray);
                note.TextWrapping=TextWrapping.Wrap;note.Margin=new(28,3,0,0);body.Children.Add(note);
            }
        }
        Summary("原文校对",n?.Copy,n?.Source);Summary("版面校对",n?.Art,n?.Layout);
        Row("打包与交付",end?"已交付":info.Packages>0?$"{info.Packages} 个阅读包":"");
        var footer=T(!reached?"开始后显示本版的实际进度。":n?.Copy==null||n.Art==null?"回执数含待修页，不能据此推断已通过的页号。":"未审含未出图页。改稿后需重审，提交前校验文件版本。",12,Gray);
        footer.Margin=Gap(top:12);footer.TextWrapping=TextWrapping.Wrap;body.Children.Add(footer);
        return body;
    }
    void BindLocalizeTip(Job j,Button btn,bool reached){
        var empty=new LocalFlow(null,0,0,0,0,0,0);
        var tip=new ToolTip{Background=ColorOf(Paper),BorderBrush=ColorOf(BorderColor),Padding=new(14,11,14,12),
            Placement=System.Windows.Controls.Primitives.PlacementMode.Bottom,VerticalOffset=4,
            FontFamily=FontFamily,Content=DetailRows(j,empty,reached)};
        btn.ToolTip=tip;
        ToolTipService.SetShowOnDisabled(btn,true);ToolTipService.SetInitialShowDelay(btn,200);ToolTipService.SetShowDuration(btn,60000);
        if(!reached)return;
        var timer=new DispatcherTimer{Interval=TimeSpan.FromSeconds(3)};
        bool working=false;
        async Task Paint(){
            if(working)return;
            working=true;
            try{
                var facts=await Task.Run(()=>LocalFacts(j));
                if(tip.IsOpen&&btn.IsLoaded)tip.Content=DetailRows(j,facts,reached);
            }catch{timer.Stop();}finally{working=false;}
        }
        timer.Tick+=(_,_)=>{if(!tip.IsOpen||!btn.IsLoaded)timer.Stop();else _=Paint();};
        tip.Opened+=(_,_)=>{timer.Start();_=Paint();};tip.Closed+=(_,_)=>timer.Stop();
        btn.Unloaded+=(_,_)=>{timer.Stop();tip.IsOpen=false;};
    }
}
