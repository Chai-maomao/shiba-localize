using System.Windows.Documents;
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

        static Run Limit(string text)=>new(text){Foreground=ColorOf("#BD242C"),FontWeight=FontWeights.SemiBold};
        static TextBlock WithRuns(TextBlock block,params Run[] parts){
            foreach(var part in parts)block.Inlines.Add(part);
            return block;
        }
        static TextBlock Copy(string color,params Run[] parts){
            var t=WithRuns(T("",14,color),parts);t.TextWrapping=TextWrapping.Wrap;t.TextTrimming=TextTrimming.None;
            t.LineHeight=23;t.Margin=Gap(top:4);return t;
        }
        static StackPanel Topic(string title,params Run[] parts){
            var group=Stack(T(title,15,Ink,true),Copy("#455B55",parts));
            group.Margin=Gap(top:16);return group;
        }
        var route=apiHost==null
            ?Topic("模型与分工",new("工作台使用本机 Codex CLI，基座按左侧模型设置派工。\n你"),
                Limit("无法在 App 侧栏逐个打开岗位对话"),new("。两种方式的"),Limit("工具和上下文可能不同"),new("。"))
            :Topic("模型与分工",new("工作台会把各岗所需的"),Limit("文字和图片发给 "+apiHost),
                new("，"),Limit("由该服务商计费"),new("。\n可用工具和上下文长度"),Limit("取决于所选模型与服务商"),new("。"));
        var usage=apiHost==null
            ?Topic("用量与耗时",new("在工作台中继续会"),Limit("消耗 Codex 额度"),new("。同稿试跑中，工作台曾比 App "),
                Limit("消耗更多 tokens"),new("。重复读图、交接和重试都"),Limit("可能增加用量与耗时"),
                new("。总量含缓存，"),Limit("无法直接换算成扣费"),new("。"))
            :Topic("用量与耗时",new("开始后会产生 API 请求。多岗重复读图、交接和重试都会"),Limit("增加用量和耗时"),
                new("。\n工作台显示的 tokens "),Limit("以服务商上报为准"),new("，实际费用请看服务商账单。"));
        var app=Box(Stack(T("交给 Codex APP 后",15,Accent,true),
            Copy(Accent,new("登记后将打开新对话。在 App "),Limit("点「发送」后才开工"),
                new("，模型和权限以 App 为准。\n这里可查进度、文件和校样。定稿或提交回执后，"),Limit("需回 App 通知对应岗位"),new("。"))),
            Light,"Transparent",10,14);
        app.Margin=Gap(top:18);
        var body=Stack(WithRuns(T("",21,Ink,true),new("工作台有哪些"),Limit("局限"),new("？")),
            Copy(Gray,new Run("尚未创建任务。点「退出」可返回新建页，保留已选原稿和设置。")),
            route,usage,
            Topic("中断与恢复",new("在工作台可直接回复岗位、交回校样。收进托盘后仍能继续运行。\n彻底退出或重启后，文件和进度仍在，但"),
                Limit("原会话、缓存和未发送的消息可能无法恢复"),new("。")),
            app);
        body.Margin=new(24,20,24,20);
        Details=new ScrollViewer{Content=body,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,
            VerticalScrollBarVisibility=ScrollBarVisibility.Auto};

        void Pick(ProductionTarget destination){Target=destination;DialogResult=true;}
        Back=ButtonFor("退出",()=>DialogResult=false);Back.MinWidth=76;Back.IsCancel=true;
        AppButton=ButtonFor("交给 Codex APP",()=>Pick(ProductionTarget.App),primary:true);
        DeskButton=ButtonFor("在工作台中继续",()=>Pick(ProductionTarget.Desk));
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
