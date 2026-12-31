using System.Windows.Media.Animation;
namespace Shiba;

internal sealed class TurnStamp {
    public long Total;
    public bool Closed;
    public string Text=>Total>0?$"本条 {Total:N0} tokens":Closed?"本条用量未单独上报":"等待用量";
    public Action? Changed;
    public Action? Saved;
    public void Close(){
        if(Closed)return;
        Closed=true;Changed?.Invoke();Saved?.Invoke();
    }
}
// A meter belongs to one isolated CLI thread. Streaming fragments are never a boundary.
internal sealed class MessageMeter {
    long accrued;
    TurnStamp? pending;
    public TurnStamp Text(){
        Close();
        var mark=new TurnStamp{Total=accrued};
        accrued=0;pending=mark;return mark;
    }
    public void Add(long delta){
        if(delta<=0)return;
        if(pending==null){accrued+=delta;return;}
        pending.Total+=delta;
        Close();
    }
    public void Close(){pending?.Close();pending=null;}
    public void Finish(){Close();accrued=0;}
}
internal sealed partial class Engine {
    public Action<Job,long>? UsageTick;
    public TurnStamp? SendingCost;
    void ModelReply(Rpc rpc,Job job,string role,string text){
        if(string.IsNullOrWhiteSpace(System.Text.RegularExpressions.Regex.Replace(text,@"(?m)^(?:READY|USER_ACTION|BLOCKED)\s*$","")))return;
        SendingCost=rpc.Meter.Text();
        try{Activity?.Invoke(job,role,text);}
        finally{SendingCost=null;}
    }
}
internal sealed class RollingTotal : StackPanel {
    public long Number{get;private set;}
    bool first=true;
    public RollingTotal(long n){
        Orientation=Orientation.Horizontal;
        VerticalAlignment=VerticalAlignment.Center;
        ToolTip="本项目所有会话的 CLI 累计用量，含工具相关请求、子岗和返修。缺报不估算。";
        Set(n);
    }
    static TextBlock Digit(char c){
        var t=T(c.ToString(),16,Accent,true);
        t.FontFamily=new FontFamily("Consolas");t.Height=22;t.TextAlignment=TextAlignment.Center;
        t.TextTrimming=TextTrimming.None;t.LineHeight=22;t.LineStackingStrategy=LineStackingStrategy.BlockLineHeight;
        return t;
    }
    public void Set(long n){
        if(!first&&Number==n)return;
        var now=n.ToString("N0",System.Globalization.CultureInfo.InvariantCulture);
        var prev=Number.ToString("N0",System.Globalization.CultureInfo.InvariantCulture).PadLeft(now.Length);
        bool animate=!first&&n>Number&&SystemParameters.ClientAreaAnimation;
        Number=n;first=false;
        Children.Clear();
        for(int i=0;i<now.Length;i++){
            char c=now[i],before=prev[i];
            if(c==','){
                var separator=Digit(c);
                separator.Width=10;
                Children.Add(separator);
                continue;
            }
            var clip=new Grid{Height=22,Width=10,ClipToBounds=true};
            var strip=new StackPanel{VerticalAlignment=VerticalAlignment.Top};
            bool slide=animate&&c!=before&&char.IsDigit(c);
            if(slide){
                strip.Children.Add(Digit(before));
                strip.Children.Add(Digit((char)('0'+(c-'0'+9)%10)));
            }
            strip.Children.Add(Digit(c));
            var canvas=new Canvas();canvas.Children.Add(strip);strip.Width=clip.Width;
            if(slide){
                var shift=new TranslateTransform(0,-44);
                strip.RenderTransform=shift;
                var move=new DoubleAnimation(0,-44,TimeSpan.FromMilliseconds(270+14*(now.Length-i))){
                    EasingFunction=new CubicEase{EasingMode=EasingMode.EaseOut},FillBehavior=FillBehavior.Stop};
                shift.BeginAnimation(TranslateTransform.YProperty,move);
            }
            clip.Children.Add(canvas);Children.Add(clip);
        }
        System.Windows.Automation.AutomationProperties.SetName(this,"项目累计 "+now+" tokens");
    }
}
internal partial class Desk {
    RollingTotal? totalDigits;
    static bool ToolRow(string label)=>label is "工具" or "命令" or "活动";
    static void FoldTool(StackPanel panel,string label,string time,string message){
        var last=panel.Children.Count==0?null:panel.Children[panel.Children.Count-1] as Expander;
        if(last==null){
            last=new Expander{IsExpanded=false,Foreground=ColorOf(Gray),FontSize=12,Margin=new(4,4,2,4),Content=new StackPanel{Margin=new(21,3,6,4)}};
            panel.Children.Add(last);
        }
        var rows=(StackPanel)last.Content;
        rows.Children.Add(Selectable(time+"   "+label+"   "+message,Gray,12));
        last.Header=$"工具活动 · {rows.Children.Count} 条　"+Fields.Brief(message.Replace('\n',' '),42);
    }
    static void StampView(StackPanel content,TurnStamp stamp){
        var note=T(stamp.Text,12,Gray);
        note.ToolTip="本智能体相邻两次文字输出间的 CLI 用量增量，含工具相关请求。按上报时点归属，子岗单独统计。";
        note.HorizontalAlignment=HorizontalAlignment.Right;note.Margin=Gap(top:4);
        stamp.Changed=()=>note.Text=stamp.Text;
        content.Children.Add(note);
    }
}
