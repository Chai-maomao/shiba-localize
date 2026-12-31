namespace Shiba;

internal enum ProductionTarget { Cancel, App, Desk }

internal sealed class StartChoice : Window {
    internal ProductionTarget Target { get; private set; } = ProductionTarget.Cancel;
    internal readonly Button Back, AppButton, DeskButton;
    internal readonly ScrollViewer Details;

    internal StartChoice(Window parent,string? apiHost){
        Owner=parent;Title="选择制作方式";Icon=parent.Icon;FontFamily=parent.FontFamily;
        FontSize=14;UseLayoutRounding=true;ShowInTaskbar=false;Background=Brushes.White;
        ResizeMode=ResizeMode.NoResize;WindowStartupLocation=WindowStartupLocation.CenterOwner;
        Width=Math.Min(620,SystemParameters.WorkArea.Width);
        MaxHeight=SystemParameters.WorkArea.Height;SizeToContent=SizeToContent.Height;

        static TextBlock Copy(string text,string color=Ink){
            var t=T(text,14,color);t.TextWrapping=TextWrapping.Wrap;t.TextTrimming=TextTrimming.None;
            t.LineHeight=23;t.Margin=Gap(top:4);return t;
        }
        static StackPanel Topic(string title,string text){
            var group=Stack(T(title,15,Ink,true),Copy(text,"#455B55"));
            group.Margin=Gap(top:16);return group;
        }
        var route=apiHost==null
            ?"工作台使用本机 Codex CLI 和左侧模型设置。基座在 CLI 内派工，你无法在 App 侧栏逐个打开岗位对话。两种方式可用的工具和上下文可能不同。"
            :"工作台会按左侧设置把各岗所需的文字和图片发给 "+apiHost+"，由该服务商计费。可用工具和上下文长度取决于所选模型与服务商。";
        var usage=apiHost==null
            ?"在工作台中继续会消耗 Codex 额度。同稿试跑中，工作台曾比 App 用掉更多 tokens。重复读图、交接和重试都可能增加用量与耗时。总量含缓存，无法直接换算成扣费。"
            :"开始后会产生 API 请求。多岗重复读图、交接和重试都会增加用量和耗时。工作台显示的 tokens 以服务商上报为准，实际费用请看服务商账单。";
        var app=Box(Stack(T("交给 Codex APP 后",15,Accent,true),
            Copy("工作台先登记任务并打开新对话。你在 App 点「发送」后才开工，模型和权限以 App 设置为准。仍可在工作台查看进度、文件和校样，定稿或提交回执后需回 App 通知对应岗位。",Accent)),
            Light,"Transparent",10,14);
        app.Margin=Gap(top:18);
        var body=Stack(T("工作台有哪些局限？",21,Ink,true),
            Copy("尚未创建任务。点「退出」可返回新建页，保留已选原稿和设置。",Gray),
            Topic("模型与分工",route),Topic("用量与耗时",usage),
            Topic("中断与恢复","在工作台里可以直接回复岗位、交回校样。收进托盘可继续运行。彻底退出或重启后，已保存的阶段和文件会保留，但原会话、缓存和未发送的消息可能无法恢复。"),
            app);
        body.Margin=new(24,20,24,20);
        Details=new ScrollViewer{Content=body,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,
            VerticalScrollBarVisibility=ScrollBarVisibility.Auto};

        void Pick(ProductionTarget destination){Target=destination;DialogResult=true;}
        Back=ButtonFor("退出",()=>DialogResult=false);Back.MinWidth=76;Back.IsCancel=true;
        AppButton=ButtonFor("交给 Codex APP",()=>Pick(ProductionTarget.App));
        DeskButton=ButtonFor("在工作台中继续",()=>Pick(ProductionTarget.Desk),true);
        var actions=new WrapPanel{HorizontalAlignment=HorizontalAlignment.Right};
        foreach(var button in new[]{AppButton,DeskButton}){
            button.Margin=Gap(left:10,top:3,bottom:3);actions.Children.Add(button);
        }
        var buttons=new DockPanel();DockPanel.SetDock(Back,Dock.Left);
        Back.VerticalAlignment=VerticalAlignment.Center;
        buttons.Children.Add(Back);buttons.Children.Add(actions);
        var footer=new Border{BorderBrush=ColorOf(BorderColor),BorderThickness=Gap(top:1),
            Padding=new(24,12,24,12),Child=buttons};
        var layout=new DockPanel{Background=Brushes.White};DockPanel.SetDock(footer,Dock.Bottom);
        layout.Children.Add(footer);layout.Children.Add(Details);Content=layout;
        // Enter must never start a paid turn just by opening this dialog.
        Loaded+=(_,_)=>Back.Focus();
    }
}

internal partial class Desk {
    async Task ChooseProduction(){
        if(busy||rollbackPending||current!=null)return;
        if(source==""){error="请先选择原稿。";Draw();return;}
        var dialog=new StartChoice(this,engine.ActiveApi?.Host);
        if(preview){dialog.WindowStartupLocation=WindowStartupLocation.Manual;dialog.Left=Left;dialog.Top=Top;}
        if(dialog.ShowDialog()!=true)return;
        switch(dialog.Target){
            case ProductionTarget.App:await BeginApp();break;
            case ProductionTarget.Desk:await Begin();break;
        }
    }
}
