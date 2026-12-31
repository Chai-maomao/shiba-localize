namespace Shiba;
internal partial class Desk {
    bool? savedAuto;
    bool syncPlan;
    readonly CheckBox byPlan=new(){Content="按套餐分配",VerticalContentAlignment=VerticalAlignment.Center,FontSize=13,Padding=new(5,0,0,0)};
    readonly TextBlock planStatus=T("检测套餐中…",12,Gray);
    UIElement manualPanel=null!;
    UIElement RoutingPanel(UIElement manual){
        manualPanel=manual;
        byPlan.IsEnabled=false;
        var info=ButtonFor(T("高级设置",12,Accent),ShowAssignments,false,true);
        System.Windows.Automation.AutomationProperties.SetName(info,"高级设置");
        info.ToolTip="为每个岗位指定模型和推理强度";
        info.Padding=new(2,4,2,4);info.HorizontalAlignment=HorizontalAlignment.Right;
        byPlan.VerticalAlignment=VerticalAlignment.Center;byPlan.HorizontalAlignment=HorizontalAlignment.Left;
        planStatus.Margin=Gap(top:3,bottom:6);
        byPlan.Click+=(_,_)=>{
            if(syncPlan)return;
            savedAuto=byPlan.IsChecked==true;
            SyncRouting(true);
            Remember();
        };
        engine.OnPlan=()=>SyncRouting(false);
        apiMode.HorizontalAlignment=HorizontalAlignment.Left;apiMode.Visibility=engine.ActiveApi!=null?Visibility.Visible:Visibility.Collapsed;
        return Stack(Layer(byPlan,apiMode,info),planStatus,manual);
    }
    readonly TextBlock apiMode=T("自定义 API",13,Accent,true);
    void SyncRouting(bool reset){
        var plan=engine.Plan;
        syncPlan=true;
        if(reset)engine.AutoRoute=plan.Supported&&(savedAuto??true);
        byPlan.IsChecked=engine.AutoRoute;
        byPlan.IsEnabled=plan.Supported||engine.AutoRoute;
        manualPanel.Visibility=engine.AutoRoute?Visibility.Collapsed:Visibility.Visible;
        var state=plan.Allowed==false?"暂不可用":plan.Used is int used?$"最高已用 {used}%":"额度未知";
        planStatus.Text=plan.Supported?plan.Label+" · "+(engine.AutoRoute?(plan.Reserve?"节省":plan.Plus?"保守":"推荐"):"手动")+" · "+state:"未识别套餐 · 手动";
        if(engine.RoleModels.Count>0)planStatus.Text=plan.Label+" · "+engine.RoleModels.Count+" 岗自定 · "+state;
        planStatus.ToolTip="多个限额窗口取最高已用比例。点击下方 CLI 状态刷新。";
        bool api=engine.ActiveApi!=null;
        byPlan.Visibility=api?Visibility.Hidden:Visibility.Visible;
        apiMode.Visibility=api?Visibility.Visible:Visibility.Collapsed;
        if(engine.ActiveApi is ApiProfile profile){
            planStatus.Text=profile.Host;planStatus.ToolTip=profile.Host+"\n"+engine.RoleModels.Count+" 个岗位单独指定模型";
            planStatus.MaxWidth=186;planStatus.HorizontalAlignment=HorizontalAlignment.Left;
        }
        syncPlan=false;
    }
    void ShowAssignments(){
        var dialog=new RoleSettings(this,engine);
        if(dialog.ShowDialog()!=true)return;
        engine.RoleModels=dialog.Picks;
        SyncRouting(false);
        if(!Remember())MessageBox.Show(this,"设置在本次运行中生效，但未能写入本机。",Title);
    }
}
internal sealed class RoleSettings : Window {
    readonly Engine engine;
    internal readonly Dictionary<string,(ComboBox Model,ComboBox Effort)> Rows=new();
    internal Dictionary<string,Assignment> Picks=new();
    readonly TextBlock notice=T("",12,Gray);
    internal readonly Button Apply;
    internal readonly Button Reset;
    static Grid Columns(UIElement left,UIElement middle,UIElement right){
        var grid=new Grid();
        grid.ColumnDefinitions.Add(new(){Width=new GridLength(125)});
        grid.ColumnDefinitions.Add(new(){Width=new GridLength(1,GridUnitType.Star)});
        grid.ColumnDefinitions.Add(new(){Width=new GridLength(138)});
        grid.Children.Add(left);grid.Children.Add(middle);grid.Children.Add(right);
        Grid.SetColumn(middle,1);Grid.SetColumn(right,2);
        return grid;
    }
    static ComboBox Choice(string label){
        var picker=new ComboBox{FontSize=13,MinHeight=32,VerticalContentAlignment=VerticalAlignment.Center,
            Padding=new(8,5,4,5),Margin=new(0,0,12,0)};
        System.Windows.Automation.AutomationProperties.SetName(picker,label);
        return picker;
    }
    internal RoleSettings(Desk owner,Engine source){
        engine=source;Owner=owner;Title="高级设置";Background=Brushes.White;FontFamily=owner.FontFamily;
        ShowInTaskbar=false;WindowStartupLocation=WindowStartupLocation.CenterOwner;UseLayoutRounding=true;
        Width=Math.Min(660,SystemParameters.WorkArea.Width);Height=Math.Min(638,SystemParameters.WorkArea.Height);
        MinWidth=500;MinHeight=330;
        var content=new DockPanel{Margin=new(24,19,21,18)};
        string mode=source.ActiveApi!=null?"自定义 API":source.AutoRoute?"套餐分配":"全局手动设置";
        var title=T("岗位模型",21,Ink,true);
        var badge=Box(T("默认 · "+mode,12,Accent,true),Light,"Transparent",6,6);badge.HorizontalAlignment=HorizontalAlignment.Right;
        var guide=T("单独选择模型后可改推理强度。保存后从各岗位的下一次会话生效。",13,Gray);
        guide.TextWrapping=TextWrapping.Wrap;guide.Margin=Gap(top:9,bottom:18);
        var headers=Columns(T("岗位",12,Gray,true),T("模型",12,Gray,true),T("推理强度",12,Gray,true));
        headers.Margin=new(10,0,10,7);
        var head=Stack(Layer(title,badge),guide,headers);
        DockPanel.SetDock(head,Dock.Top);content.Children.Add(head);
        Reset=ButtonFor("全部跟随默认",()=>{foreach(var row in Rows.Values)row.Model.SelectedIndex=0;},false,true);
        Reset.Padding=new(6,6,6,6);Reset.Foreground=ColorOf(Accent);
        var cancel=ButtonFor("取消",()=>DialogResult=false);cancel.IsCancel=true;cancel.Margin=Gap(right:10);
        Apply=ButtonFor("保存设置",()=>{if(Validate())DialogResult=true;},true);
        var footer=new DockPanel{Margin=Gap(top:10)};DockPanel.SetDock(Reset,Dock.Left);footer.Children.Add(Reset);
        var actions=Row(cancel,Apply);actions.HorizontalAlignment=HorizontalAlignment.Right;footer.Children.Add(actions);
        notice.Margin=Gap(top:8);notice.TextWrapping=TextWrapping.Wrap;
        var bottom=Stack(notice,footer);DockPanel.SetDock(bottom,Dock.Bottom);content.Children.Add(bottom);
        var list=new StackPanel();
        foreach(string role in Engine.JobsByRole)list.Children.Add(MakeRow(role));
        content.Children.Add(new ScrollViewer{Content=list,VerticalScrollBarVisibility=ScrollBarVisibility.Auto});
        Content=content;RefreshHint();
    }
    FrameworkElement MakeRow(string role){
        var label=Engine.RoleLabel(role);
        var models=Choice(label+"模型");var levels=Choice(label+"推理强度");
        Assignment inherited;
        try{inherited=engine.DefaultFor(role);}catch(DeskError){inherited=new("暂不可用","");}
        var saved=engine.RoleModels.GetValueOrDefault(role);
        models.Items.Add("跟随默认  ·  "+inherited.Model);
        foreach(var item in engine.Catalog.Select(m=>m.Id).Distinct())models.Items.Add(item);
        if(saved!=null&&!models.Items.Contains(saved.Model))models.Items.Add(saved.Model);
        var name=T(label,14,Ink);
        var row=Columns(name,models,levels);row.Margin=new(10,7,0,7);
        var card=Box(row,Paper,"Transparent",7);card.Margin=Gap(bottom:3);
        Rows[role]=(models,levels);
        bool init=true;
        void Adjust(){
            bool custom=models.SelectedIndex>0;
            string id=custom?(string)models.SelectedItem:inherited.Model;
            var info=engine.Catalog.FirstOrDefault(m=>m.Id==id);
            var choices=info?.Levels.Distinct().ToList()??new List<string>();
            var pick=!custom?inherited.Effort:init&&saved!=null?saved.Effort:info?.Default;
            if(custom&&!init&&!choices.Contains(pick??""))pick=choices.FirstOrDefault();
            if(!string.IsNullOrEmpty(pick)&&!choices.Contains(pick))choices.Add(pick);
            levels.ItemsSource=choices;levels.SelectedItem=pick;levels.IsEnabled=custom&&info!=null;
            levels.ToolTip=custom?(engine.ActiveApi!=null?"默认由服务商决定。手动选择需模型支持。":"仅列出当前 CLI 为此模型提供的推理档位。"):"选择具体模型后可单独调整推理强度。";
            models.ToolTip=models.SelectedItem;name.Foreground=ColorOf(custom?Accent:Ink);
            name.FontWeight=custom?FontWeights.SemiBold:FontWeights.Normal;card.Background=ColorOf(custom?Light:Paper);
            RefreshHint();
        }
        models.SelectionChanged+=(_,_)=>Adjust();
        levels.SelectionChanged+=(_,_)=>RefreshHint();
        if(saved==null)models.SelectedIndex=0;else models.SelectedItem=saved.Model;
        init=false;
        return card;
    }
    bool Validate(){
        var picks=new Dictionary<string,Assignment>();
        foreach(var (role,row) in Rows){
            if(row.Model.SelectedIndex<=0)continue;
            var setting=new Assignment(row.Model.SelectedItem as string??"",row.Effort.SelectedItem as string??"");
            if(!engine.Available(setting)){
                notice.Text=Engine.RoleLabel(role)+"的模型或推理强度不可用，请重新选择或跟随默认。";
                notice.Foreground=ColorOf(Rose);return false;
            }
            picks.Add(role,setting);
        }
        Picks=picks;return true;
    }
    void RefreshHint(){
        bool ok=Validate();Apply.IsEnabled=ok;
        Reset.IsEnabled=Rows.Values.Any(r=>r.Model.SelectedIndex>0);
        if(!ok)return;
        notice.Foreground=ColorOf(Gray);
        notice.Text=engine.Catalog.Count==0?"连接本机 Codex CLI 后可选择模型。":
            Picks.Count==0?"全部岗位跟随默认设置。":$"已单独指定 {Picks.Count} 个岗位，其余岗位跟随默认设置。";
    }
}
