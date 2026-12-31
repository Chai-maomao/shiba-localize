namespace Shiba;
internal static class Styles {
    public const string Ink="#192D2A", Gray="#687772", Accent="#14604F", Light="#EDF6F0", BorderColor="#DEE5E1", Paper="#FFFFFF", Rail="#F3F6F3", Rose="#AC4835";
    public static SolidColorBrush ColorOf(string value){var b=(SolidColorBrush)new BrushConverter().ConvertFromString(value)!;b.Freeze();return b;}
    public static Thickness Gap(double top=0,double right=0,double bottom=0,double left=0)=>new(left,top,right,bottom);
    public static TextBlock T(string value,double size=14,string color=Ink,bool bold=false)=>new(){
        Text=value,FontSize=size,Foreground=ColorOf(color),FontWeight=bold?FontWeights.SemiBold:FontWeights.Normal,
        TextTrimming=TextTrimming.CharacterEllipsis,VerticalAlignment=VerticalAlignment.Center};
    public static StackPanel Stack(params UIElement[] items){var p=new StackPanel();foreach(var k in items)p.Children.Add(k);return p;}
    public static StackPanel Row(params UIElement[] items){var p=Stack(items);p.Orientation=Orientation.Horizontal;return p;}
    public static Grid Layer(params UIElement[] items){var g=new Grid();foreach(var i in items)g.Children.Add(i);return g;}
    public static Grid Pair(UIElement left,UIElement right,double gap=12){
        var g=new Grid();g.ColumnDefinitions.Add(new());g.ColumnDefinitions.Add(new(){Width=new GridLength(gap)});g.ColumnDefinitions.Add(new());
        g.Children.Add(left);g.Children.Add(right);Grid.SetColumn(right,2);return g;
    }
    public static Border Box(UIElement item,string bg=Paper,string stroke=BorderColor,int r=10,double pad=0)=>new(){
        Child=item,Background=ColorOf(bg),CornerRadius=new(r),BorderBrush=ColorOf(stroke),
        BorderThickness=new(stroke=="Transparent"?0:1),Padding=new(pad)};
    public static TextBlock Glyph(string value,double size=16,string color=Accent){
        var t=T(value,size,color);t.FontFamily=new("Segoe MDL2 Assets");return t;
    }
    public static Button ButtonFor(object label,Action action,bool primary=false,bool flat=false){
        var b=new Button{Content=label,Padding=new(16,9,16,9),FontSize=14,FontWeight=FontWeights.Medium,
            HorizontalContentAlignment=HorizontalAlignment.Center,VerticalContentAlignment=VerticalAlignment.Center,
            Background=ColorOf(primary?Accent:flat?"Transparent":Paper),Cursor=Cursors.Hand,
            BorderBrush=ColorOf(primary?Accent:BorderColor),BorderThickness=new(flat?0:1),
            Foreground=ColorOf(primary?Paper:Ink),MinHeight=39};
        var factory=new FrameworkElementFactory(typeof(Border));
        factory.SetValue(Border.CornerRadiusProperty,new CornerRadius(8));
        factory.SetValue(Border.BackgroundProperty,new TemplateBindingExtension(Control.BackgroundProperty));
        factory.SetValue(Border.BorderThicknessProperty,new TemplateBindingExtension(Control.BorderThicknessProperty));
        factory.SetValue(Border.BorderBrushProperty,new TemplateBindingExtension(Control.BorderBrushProperty));
        factory.SetValue(Border.PaddingProperty,new TemplateBindingExtension(Control.PaddingProperty));
        var presenter=new FrameworkElementFactory(typeof(ContentPresenter));
        presenter.SetValue(ContentPresenter.HorizontalAlignmentProperty,new TemplateBindingExtension(Control.HorizontalContentAlignmentProperty));
        presenter.SetValue(ContentPresenter.VerticalAlignmentProperty,VerticalAlignment.Center);
        factory.AppendChild(presenter);
        var template=new ControlTemplate(typeof(Button)){VisualTree=factory};
        foreach(var property in new[]{Button.IsMouseOverProperty,Button.IsKeyboardFocusedProperty,Button.IsPressedProperty}){
            var tr=new Trigger{Property=property,Value=true};
            tr.Setters.Add(new Setter(Control.BackgroundProperty,ColorOf(primary?"#0B493E":"#E7F0EA")));
            tr.Setters.Add(new Setter(Control.BorderBrushProperty,ColorOf(Accent)));template.Triggers.Add(tr);
        }
        var disabled=new Trigger{Property=Button.IsEnabledProperty,Value=false};disabled.Setters.Add(new Setter(UIElement.OpacityProperty,.47));template.Triggers.Add(disabled);
        b.Template=template;b.Click+=(_,_)=>action();return b;
    }
    public static Button IconButton(string icon,string text,Action action,bool primary=false,bool flat=false){
        FrameworkElement sym=icon switch {
            "\uE8B7" or "\uE8A5"=> new System.Windows.Shapes.Path{
                Data=Geometry.Parse(icon=="\uE8B7"?"M1,3 L7,3 L9,5 L17,5 L17,16 L1,16 Z M1,7 H17":"M3,1 H11 L16,6 V17 H3 Z M11,1 V6 H16 M6,10 H13 M6,13 H11"),
                Stroke=ColorOf(Accent),StrokeThickness=1.35,StrokeLineJoin=PenLineJoin.Round,
                VerticalAlignment=VerticalAlignment.Center,Width=17,Height=17,Stretch=Stretch.Uniform},
            _=>Glyph(icon,15,primary?Paper:Accent)};
        sym.Margin=Gap(right:8);
        return ButtonFor(Row(sym,T(text,14,primary?Paper:Ink,primary)),action,primary,flat);
    }
    public static Border StepDot(int n,bool done,bool active){
        var t=done?Glyph("\uE73E",13,Paper):T(n.ToString(),13,active?Paper:Gray,true);
        t.HorizontalAlignment=HorizontalAlignment.Center;
        return new Border{Child=t,CornerRadius=new(16),Background=ColorOf(active||done?Accent:"#EAF0EE"),Width=28,Height=28};
    }
}

