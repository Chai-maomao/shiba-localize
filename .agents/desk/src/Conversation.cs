namespace Shiba;

internal partial class Desk {
    // Track the journal for each row, including local-only messages, to clear one node precisely.
    sealed record FeedRow(string label,string msg,TurnStamp? stamp,string journal);
    readonly HashSet<string> focusJobs=new();
    readonly Dictionary<string,string> recentSent=new();
    readonly HashSet<string> loadedFeed=new();
    readonly Dictionary<string,double> readingOffset=new();
    string? activeFeed;
    static string DraftKey(Job j)=>j.Stage+"|"+j.Epoch;
    static string RoleName(Job j)=>j.Phase switch{
        "SCOPE"=>"调度","READ"=>"整理岗","DESIGN"=>"制页岗","SPLIT"=>"分段岗","MERGE"=>"收尾岗",
        "LOCALIZE"=>j.Part==""?"汉化主编":"汉化主编 · "+j.Part,_=>"Codex"
    };
    void AtKeyboard(object sender,KeyEventArgs e){
        if(e.IsRepeat||rollbackPending)return;
        if(e.Key==Key.F2&&Keyboard.Modifiers==ModifierKeys.None){
            var target=(Keyboard.FocusedElement as FrameworkElement)?.Tag as Job??current;
            if(target!=null){e.Handled=true;RenameTask(target);}
            return;
        }
        if(current is not Job j||j.AppBase)return;
        if(j.DeskTools&&Keyboard.Modifiers==(ModifierKeys.Control|ModifierKeys.Shift)&&e.Key==Key.S){
            e.Handled=true;
            if(sideJob==j)CloseSide();else OpenSide(j);
            return;
        }
        if(sideJob==j&&e.Key==Key.Escape&&Keyboard.Modifiers==ModifierKeys.None&&
            (sidePane.IsKeyboardFocusWithin||compose?.IsKeyboardFocusWithin!=true||compose.Text.Length==0)){
            e.Handled=true;CloseSide();return;
        }
        if(Keyboard.Modifiers==ModifierKeys.Control&&e.Key==Key.L&&!j.AtEnd&&j.Phase is "READ" or "DESIGN" or "SPLIT" or "LOCALIZE" or "MERGE"){
            e.Handled=true;
            if(compose==null)ShowTab(j,"工作动态");
            Dispatcher.BeginInvoke(()=>compose?.Focus(),DispatcherPriority.Input);
        }
        if(Keyboard.Modifiers==(ModifierKeys.Control|ModifierKeys.Shift)&&e.Key==Key.F){
            e.Handled=true;ToggleFocus(j);
        }
    }
    void ToggleFocus(Job j){
        var restore=compose?.IsKeyboardFocusWithin==true;
        if(!focusJobs.Remove(j.Dir))focusJobs.Add(j.Dir);
        tabs[j.Dir]="工作动态";Draw();
        if(restore)Dispatcher.BeginInvoke(()=>compose?.Focus(),DispatcherPriority.Input);
    }
    FrameworkElement TerminalAccess(Job job){
        var status=Info("复制后在 PowerShell 执行。对话会显示当前岗位的公开消息，诊断只显示任务状态。");
        var row=new WrapPanel();
        var launcher=Combine(engine.Root,"shiba.cmd");
        string command="& '"+launcher.Replace("'","''")+"' ";
        void Add(string title,string text){
            var button=IconButton("\uE8C8",title,()=>{
                try{Clipboard.SetText(text);status.Text="已复制"+title.Replace("复制","")+"。";}
                catch{status.Text="剪贴板正忙，请再试一次。";}
            });
            button.Margin=Gap(bottom:5,right:9);button.ToolTip=text;
            row.Children.Add(button);
        }
        Add("复制任务 ID",job.Id);
        Add("复制对话命令",command+"attach "+job.Id+" --messages");
        Add("复制诊断命令",command+"status "+job.Id);
        var heading=T("终端接入　·　"+job.Id[..8],14,Ink,true);
        heading.Margin=Gap(top:12,bottom:9);
        return Stack(heading,row,status);
    }
    Button FocusMode(Job j){
        var focused=focusJobs.Contains(j.Dir);
        var button=IconButton(focused?"\uE73F":"\uE740",focused?"展开阶段":"专注对话",()=>ToggleFocus(j),false,true);
        button.HorizontalAlignment=HorizontalAlignment.Right;
        button.Padding=new(10,3,10,3);button.MinHeight=31;
        button.ToolTip="收起或展开制作阶段　Ctrl+Shift+F";
        return button;
    }
    static UIElement Speaker(string who,string at,string content,bool mine){
        var title=T(who,13,mine?Ink:Accent,true);
        var time=T(at,12,Gray);time.Margin=Gap(left:10,right:6);
        var copy=ButtonFor(Glyph("\uE8C8",13,Gray),()=>{},false,true);
        copy.MinHeight=20;copy.MinWidth=26;copy.Padding=new(5,1,5,1);copy.ToolTip="复制这条消息";
        System.Windows.Automation.AutomationProperties.SetName(copy,"复制这条消息");
        copy.Click+=async(_,_)=>{
            try{
                Clipboard.SetText(content);copy.Content=Glyph("\uE73E",13);copy.ToolTip="已复制";
                await Task.Delay(1250);
            }catch{copy.ToolTip="剪贴板暂不可用";return;}
            copy.Content=Glyph("\uE8C8",13,Gray);copy.ToolTip="复制这条消息";
        };
        var cap=Row(title,time,copy);cap.Margin=Gap(bottom:3,left:1);return cap;
    }
    // Public messages are replayed only in the local UI, never sent into another role.
    void RestoreFeed(Job job){
        if(!loadedFeed.Add(job.Dir)||logs.ContainsKey(job.Dir))return;
        try{
            var hist=new List<FeedRow>();
            var stages=StageOrder(job);
            foreach(var stage in stages){
                var path=HistoryPath(job,stage);
                if(File.Exists(path)&&new FileInfo(path).Length<16*1024*1024){
                    foreach(var row in Previous(job,stage).TakeLast(120)){
                        if(row.At is null||row.At.Length<8||row.Body is null||row.Title is null||row.Title=="你")continue;
                        var title=row.Title=="Codex"?"Codex · "+RoleName(job with{Phase=stage}):row.Title;
                        hist.Add(new(row.At[^8..]+"   "+title,Fields.Brief(row.Body,10000),null,path));
                    }
                }
                if(stage==job.Phase)break;
            }
            if(hist.Count>0)logs[job.Dir]=hist.TakeLast(240).ToList();
        }catch(IOException){}catch(UnauthorizedAccessException){}
    }
    static bool ModelLine(string label)=>label=="Codex"||label.StartsWith("Codex · ")||label is "初译" or "嵌字" or "原文校对" or "版面校对";
    void RememberReading(){
        if(output is not ScrollViewer view||activeFeed==null)return;
        if(view.ScrollableHeight-view.VerticalOffset>44)readingOffset[activeFeed]=view.VerticalOffset;
        else readingOffset.Remove(activeFeed);
        activeFeed=null;
    }
    Grid ConversationFeed(Job j,ScrollViewer view){
        activeFeed=j.Dir;
        var down=IconButton("\uE74B","回到最新",()=>{readingOffset.Remove(j.Dir);view.ScrollToEnd();},true);
        down.VerticalAlignment=VerticalAlignment.Bottom;down.HorizontalAlignment=HorizontalAlignment.Right;
        down.Margin=new(5,3,26,7);down.Padding=new(11,5,11,5);down.MinHeight=32;
        down.Visibility=Visibility.Collapsed;
        view.ScrollChanged+=(_,e)=>{
            if(e.OriginalSource!=view||view!=output)return;
            double rest=view.ScrollableHeight-view.VerticalOffset;
            down.Visibility=rest>48?Visibility.Visible:Visibility.Collapsed;
            if(rest>48)readingOffset[j.Dir]=view.VerticalOffset;else readingOffset.Remove(j.Dir);
        };
        var bookmark=readingOffset.GetValueOrDefault(j.Dir,-1);
        view.Loaded+=(_,_)=>{
            if(view!=output)return;
            if(bookmark<0)view.ScrollToEnd();else view.ScrollToVerticalOffset(bookmark);
        };
        return Layer(view,down);
    }
}

