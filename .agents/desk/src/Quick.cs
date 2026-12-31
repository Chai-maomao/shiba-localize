using System.Windows.Controls.Primitives;
namespace Shiba;
internal partial class Desk {
    void BindCommands(Job j,TextBox editor){
        if(!j.DeskTools)return;
        var items=new StackPanel();
        var list=new ScrollViewer{Content=items,VerticalScrollBarVisibility=ScrollBarVisibility.Auto,MaxHeight=274,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled};
        var pop=new Popup{PlacementTarget=editor,Placement=PlacementMode.Top,StaysOpen=true,AllowsTransparency=true,
            Child=Box(list,Paper,BorderColor,9,5),VerticalOffset=-6};
        int selected=0;
        string[] names=[];
        void Paint(){
            for(int i=0;i<items.Children.Count;i++){
                var button=(Button)items.Children[i];
                button.Background=ColorOf(i==selected?Light:Paper);
                if(i==selected)button.BringIntoView();
            }
        }
        void Pick(int i){
            if(i<0||i>=names.Length||current!=j||editor!=compose)return;
            pop.IsOpen=false;var command=names[i];editor.Clear();_=SideCommand(j,command);
        }
        void Filter(){
            var text=editor.Text.TrimStart().Replace('／','/');
            if(!editor.IsKeyboardFocusWithin||!text.StartsWith('/')||text.Any(char.IsWhiteSpace)){pop.IsOpen=false;return;}
            var hits=QuickCommands.Where(x=>x.Command.StartsWith(text,StringComparison.OrdinalIgnoreCase)).ToArray();
            names=hits.Select(x=>x.Command).ToArray();selected=0;
            if(names.Length==0){pop.IsOpen=false;return;}
            items.Children.Clear();
            int index=0;
            foreach(var hit in hits){
                var left=T(hit.Command,13,Accent,true);left.Width=90;
                int row=index++;
                var b=ButtonFor(Row(left,T(hit.Hint,13)),()=>Pick(row),false,true);
                b.Padding=new(9,6,9,6);b.MinHeight=32;b.Focusable=false;b.HorizontalContentAlignment=HorizontalAlignment.Left;
                items.Children.Add(b);
            }
            pop.Width=Math.Clamp(editor.ActualWidth,272,364);
            pop.IsOpen=true;Paint();list.ScrollToTop();
        }
        editor.TextChanged+=(_,_)=>Filter();editor.GotKeyboardFocus+=(_,_)=>Filter();
        editor.LostKeyboardFocus+=(_,_)=>pop.IsOpen=false;editor.Unloaded+=(_,_)=>pop.IsOpen=false;
        editor.PreviewKeyDown+=(_,e)=>{
            if(!pop.IsOpen||Keyboard.Modifiers!=ModifierKeys.None||names.Length==0)return;
            if(e.Key is Key.Up or Key.Down){e.Handled=true;selected=(selected+(e.Key==Key.Up?-1:1)+names.Length)%names.Length;Paint();}
            else if(e.Key==Key.Escape){e.Handled=true;pop.IsOpen=false;}
            else if(e.Key==Key.Tab){e.Handled=true;editor.Text=names[selected]+" ";editor.CaretIndex=editor.Text.Length;}
            else if(e.Key==Key.Enter){e.Handled=true;if(!e.IsRepeat)Pick(selected);}
        };
    }
}
