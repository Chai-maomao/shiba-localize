namespace Shiba;

internal sealed class ApiKeyPrompt : Window {
    internal readonly Button Accept,Cancel;
    internal ApiKeyPrompt(Window owner,string from,string to){
        Owner=owner;Title="确认 API 地址";ShowInTaskbar=false;
        FontFamily=owner.FontFamily;UseLayoutRounding=true;Background=Brushes.White;
        ResizeMode=ResizeMode.NoResize;WindowStartupLocation=WindowStartupLocation.CenterOwner;
        Width=Math.Min(462,SystemParameters.WorkArea.Width);SizeToContent=SizeToContent.Height;
        TextBlock Text(string value,string color,bool bold=false){
            var t=T(value,14,color,bold);t.TextWrapping=TextWrapping.Wrap;t.TextTrimming=TextTrimming.None;
            t.LineHeight=21;return t;
        }
        var heading=T("在新地址继续使用这把密钥？",19,Ink,true);
        var oldLabel=T("原地址",12,Gray);oldLabel.Margin=Gap(bottom:2);
        var newLabel=T("新地址",12,Gray);newLabel.Margin=Gap(top:9,bottom:2);
        var endpoints=Box(Stack(oldLabel,Text(from,Ink),newLabel,Text(to,Accent,true)),Rail,"Transparent",8,12);
        endpoints.Margin=Gap(top:14,bottom:12);
        var note=Text("新服务会在请求时收到这把密钥。请确认你信任上面的新地址。",Ink);
        Cancel=ButtonFor("取消",()=>DialogResult=false);Cancel.IsCancel=true;Cancel.Margin=Gap(right:10);
        Accept=ButtonFor("继续使用",()=>DialogResult=true,true);
        var buttons=Row(Cancel,Accept);buttons.HorizontalAlignment=HorizontalAlignment.Right;buttons.Margin=Gap(top:20);
        var content=Stack(heading,endpoints,note,buttons);content.Margin=new(22,19,22,20);
        Content=content;Loaded+=(_,_)=>Cancel.Focus();
    }
}

internal sealed class ApiSettings : Window {
    readonly Engine engine;
    readonly ApiProfile? saved;
    internal readonly TextBox Address=new(){MaxLength=1024};
    internal readonly PasswordBox Secret=new(){MaxLength=4096};
    internal readonly ComboBox Model=new(){IsEditable=true,IsTextSearchEnabled=false,MaxDropDownHeight=230};
    readonly TextBlock keyHint=T("",13,Gray);
    readonly TextBlock status=T("",13,Gray);
    internal string Feedback=>status.Text;
    readonly Button fetch,test,apply,forget;
    CancellationTokenSource? request;
    bool closed;
    string[] choices=[];
    string choiceOrigin="",typedOrigin="";
    readonly HashSet<string> typedDestinations=new(StringComparer.Ordinal);
    readonly HashSet<string> savedDestinations=new(StringComparer.Ordinal);
    internal readonly CheckBox Reuse=new(){Content="沿用已存密钥",FontSize=12,Foreground=ColorOf(Gray),
        HorizontalAlignment=HorizontalAlignment.Right,VerticalContentAlignment=VerticalAlignment.Center,Margin=Gap(top:14,bottom:6)};
    internal ApiSettings(Desk owner,Engine source){
        Owner=owner;engine=source;saved=source.SavedApi;
        Title="API 设置";FontFamily=owner.FontFamily;Background=Brushes.White;
        ShowInTaskbar=false;UseLayoutRounding=true;WindowStartupLocation=WindowStartupLocation.CenterOwner;
        Width=Math.Min(536,SystemParameters.WorkArea.Width);Height=Math.Min(528,SystemParameters.WorkArea.Height);
        MinHeight=330;MinWidth=414;
        var page=new DockPanel{Margin=new(26,20,26,20)};
        var heading=T("自定义 API",22,Ink,true);
        forget=ButtonFor("清除配置",Forget,false,true);
        forget.FontSize=13;forget.Foreground=ColorOf(Rose);forget.Padding=new(6,3,6,3);forget.MinHeight=30;
        forget.HorizontalAlignment=HorizontalAlignment.Right;
        forget.Visibility=saved!=null||source.ApiBroken?Visibility.Visible:Visibility.Collapsed;
        var header=Layer(heading,forget);
        var intro=Hint("使用支持 OpenAI Responses API 的服务。");
        intro.Margin=Gap(top:6,bottom:2);
        var top=Stack(header,intro);
        DockPanel.SetDock(top,Dock.Top);page.Children.Add(top);
        static TextBlock Hint(string line){
            var t=T(line,13,Gray);t.TextWrapping=TextWrapping.Wrap;t.LineHeight=20;return t;
        }
        static TextBlock Label(string name,Control field){
            System.Windows.Automation.AutomationProperties.SetName(field,name);
            var t=T(name,13,Ink,true);t.Margin=Gap(top:14,bottom:6);return t;
        }
        static Border Input(Control c){
            c.FontSize=14;c.Foreground=ColorOf(Ink);c.Background=Brushes.White;c.BorderThickness=new(0);
            c.VerticalContentAlignment=VerticalAlignment.Center;c.Padding=new(8,5,8,5);c.MinHeight=36;
            var frame=Box(c,Paper,BorderColor,7,1);
            c.IsKeyboardFocusWithinChanged+=(_,_)=>frame.BorderBrush=ColorOf(c.IsKeyboardFocusWithin?Accent:BorderColor);
            return frame;
        }
        test=ButtonFor("测试连接",()=>_=Run(true));
        test.ToolTip="用所选模型请求一条简短回复。服务商可能收取少量费用。";
        test.HorizontalAlignment=HorizontalAlignment.Left;
        var cancel=ButtonFor("取消",()=>DialogResult=false);cancel.IsCancel=true;cancel.Margin=Gap(right:9);
        apply=ButtonFor("保存并启用",Save,true);
        var actions=Row(cancel,apply);actions.HorizontalAlignment=HorizontalAlignment.Right;
        var foot=Layer(test,actions);foot.Margin=Gap(top:10);
        status.TextWrapping=TextWrapping.Wrap;status.LineHeight=19;status.MinHeight=38;
        var bottom=Stack(status,foot);bottom.Margin=Gap(top:7);
        DockPanel.SetDock(bottom,Dock.Bottom);page.Children.Add(bottom);
        Address.Text=saved?.BaseUrl??ApiProfile.DefaultUrl;
        Address.ToolTip="例如 https://api.openai.com/v1，按服务商提供的路径填写。";
        keyHint.Margin=Gap(left:10);keyHint.IsHitTestVisible=false;
        keyHint.HorizontalAlignment=HorizontalAlignment.Left;
        System.Windows.Automation.AutomationProperties.SetHelpText(Secret,"密钥由当前 Windows 账户加密保存");
        var secretBox=Layer(Input(Secret),keyHint);
        Reuse.IsChecked=saved?.Key.Length>0;
        Reuse.Click+=(_,_)=>{RefreshHint();ResetStatus();};
        choiceOrigin=CurrentOrigin();choices=saved?.Models??[];
        Model.ItemsSource=choices;Model.Text=saved?.Model??"";
        Model.ToolTip="可直接输入模型 ID，也可点击获取模型。";
        fetch=ButtonFor("获取模型",()=>_=Run(false));fetch.Padding=new(13,6,13,6);
        fetch.Margin=Gap(left:10);fetch.FontSize=13;
        var line=new DockPanel();DockPanel.SetDock(fetch,Dock.Right);line.Children.Add(fetch);line.Children.Add(Input(Model));
        var info=Hint("任务素材将按岗位权限发送给服务商，费用由服务商收取。\n密钥由当前 Windows 账户加密保存在本机。");
        info.Margin=Gap(top:15);
        var manual=Hint("可手动输入");manual.Margin=Gap(left:10,top:14,bottom:6);
        var form=Stack(Label("基础地址",Address),Input(Address),Layer(Label("API 密钥",Secret),Reuse),secretBox,
            Row(Label("模型 ID",Model),manual),line,info);
        page.Children.Add(new ScrollViewer{Content=form,VerticalScrollBarVisibility=ScrollBarVisibility.Auto,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled});
        Content=page;
        Address.TextChanged+=(_,_)=>{
            var text=Model.Text;
            Model.ItemsSource=choiceOrigin==CurrentOrigin()?choices:Array.Empty<string>();
            Model.Text=text;
            RefreshHint();ResetStatus();
        };
        Secret.PasswordChanged+=(_,_)=>{
            if(closed)return;
            typedDestinations.Clear();typedOrigin=CurrentOrigin();
            RefreshHint();ResetStatus();
        };
        Model.AddHandler(TextBox.TextChangedEvent,new TextChangedEventHandler((_,_)=>ResetStatus()));
        Closed+=(_,_)=>{closed=true;request?.Cancel();Secret.Clear();};
        RefreshHint();
        if(engine.ApiBroken)Message("已保存的配置无法解密。请重新填写，或清除配置后使用 Codex。",true);
        else ResetStatus();
    }
    string CurrentOrigin(){
        try{return ApiProfile.Origin(ApiProfile.Address(Address.Text));}catch(DeskError){return "";}
    }
    bool ConfirmDestination(ApiProfile profile,bool savedKey){
        if(profile.Key=="")return true;
        var destination=ApiProfile.Origin(profile.BaseUrl);
        var origin=savedKey?ApiProfile.Origin(saved!.BaseUrl):typedOrigin;
        if(origin==""){typedOrigin=destination;return true;}
        var granted=savedKey?savedDestinations:typedDestinations;
        if(origin==destination||granted.Contains(destination))return true;
        var prompt=new ApiKeyPrompt(this,origin,destination);
        if(prompt.ShowDialog()!=true)return false;
        granted.Add(destination);
        return true;
    }
    void RefreshHint(){
        using var password=Secret.SecurePassword;
        keyHint.Visibility=password.Length==0?Visibility.Visible:Visibility.Hidden;
        Reuse.Visibility=saved?.Key.Length>0&&password.Length==0?Visibility.Visible:Visibility.Collapsed;
        keyHint.Text=Reuse.IsChecked==true?"已加密保存，输入新密钥可替换":"粘贴密钥，本机免鉴权服务可留空";
    }
    void ResetStatus(){
        if(!closed&&request==null)Message("测试仅发送一句短消息，可能产生少量费用。");
    }
    void Message(string text,bool error=false,bool ok=false){
        status.Text=text;status.Foreground=ColorOf(error?Rose:ok?Accent:Gray);
    }
    internal ApiProfile Draft(bool needModel){
        string address=ApiProfile.Address(Address.Text);
        var origin=ApiProfile.Origin(address);
        var current=saved!=null&&ApiProfile.Origin(saved.BaseUrl)==origin?saved:null;
        var key=Secret.Password.Trim();
        if(key==""&&Reuse.IsChecked==true&&saved!=null)key=saved.Key;
        var p=new ApiProfile{Enabled=true,BaseUrl=address,Key=key,Model=Model.Text.Trim(),Models=choiceOrigin==origin?choices:[],
            Effort=current!=null&&current.Model==Model.Text.Trim()?current.Effort:ApiProfile.DefaultEffort,
            Roles=current==null?new():new(current.Roles)};
        p.Validate(needModel);
        // All three actions pass through this gate before network access or writing a new default.
        if(!ConfirmDestination(p,saved!=null&&key==saved.Key))
            throw new DeskError("已取消。密钥仍保留，未向新地址发送请求或保存更改。");
        return p;
    }
    internal async Task Run(bool probe){
        if(request!=null)return;
        ApiProfile profile;
        try{profile=Draft(probe);}
        catch(DeskError e){Message(e.Message,true);return;}
        using var cts=new CancellationTokenSource(TimeSpan.FromSeconds(probe?40:15));request=cts;
        void Enable(bool value){
            foreach(Control c in new Control[]{Address,Secret,Reuse,Model,apply,test,fetch,forget})c.IsEnabled=value;
        }
        Enable(false);Message(probe?"正在通过 Codex CLI 测试模型…":"正在获取模型列表…");
        try{
            if(probe){
                await engine.TestConnection(profile,cts.Token);
                if(!closed)Message("连接成功，已收到模型回复。",ok:true);
            }else{
                var items=await profile.ListModels(cts.Token);
                if(closed)return;
                choiceOrigin=ApiProfile.Origin(profile.BaseUrl);choices=items;
                var prior=Model.Text;Model.ItemsSource=choices;
                Model.Text=prior==""&&items.Length==1?items[0]:prior;
                Message($"已获取 {items.Length} 个模型。请选用支持 Responses 的模型。",ok:true);
            }
        }catch(OperationCanceledException){if(!closed)Message("请求超时，请检查服务地址和网络。",true);}
        catch(DeskError e){if(!closed)Message(e.Message,true);}
        catch{if(!closed)Message(probe?"连接失败，请检查 CLI、网络和服务地址。":"无法读取模型列表，可以直接填写模型 ID。",true);}
        finally{request=null;if(!closed)Enable(true);}
    }
    void Save(){
        if(request!=null)return;
        try{
            var profile=Draft(true);
            profile.Save();
            DialogResult=true;
        }catch(DeskError e){Message(e.Message,true);}
        catch{Message("无法加密保存配置，请检查本机账户和目录权限。",true);}
    }
    void Forget(){
        if(request!=null||MessageBox.Show(this,"清除本机保存的 API 密钥、模型和岗位分配，并切回 Codex？",Title,MessageBoxButton.YesNo,MessageBoxImage.Question,MessageBoxResult.No)!=MessageBoxResult.Yes)return;
        try{File.Delete(ApiProfile.FileName);DialogResult=true;}
        catch{Message("无法清除配置，请检查本机文件权限。",true);}
    }
}
internal partial class Desk {
    readonly Button apiSettings=ButtonFor("API 设置",()=>{});
    void ProviderLabel(){
        bool api=engine.ActiveApi!=null;
        signIn.Content=api?"切回 Codex":ready?"重新登录":"登录 Codex";
        signIn.ToolTip=api?"保留自定义 API 配置，恢复 Codex 账户的模型和岗位分配":"登录本机 Codex CLI";
        models.ToolTip=api?"在 API 设置中获取列表或输入模型 ID":"来自当前 Codex CLI 的可用模型";
        levels.ToolTip=api?"默认由服务商决定。手动选择的档位需要模型支持。":"Reasoning effort，修改后在下一轮执行时生效";
    }
    async Task ChooseProvider(bool account){
        if(busy||checking||loginCts!=null)return;
        if(account){
            if(engine.ActiveApi is not ApiProfile profile)return;
            profile.Enabled=false;
            try{profile.Save();}
            catch{profile.Enabled=true;MessageBox.Show(this,"无法切换账户，请检查配置文件权限。",Title);return;}
        }else{
            var dialog=new ApiSettings(this,engine);
            if(dialog.ShowDialog()!=true)return;
        }
        ready=false;ReadPreferences();Populate();ProviderLabel();Draw();
        await Check();
    }
    void SavePreferences(){
        if(engine.ApiBroken)throw new DeskError("API 配置无法读取。");
        if(engine.ActiveApi is ApiProfile profile){
            profile.Model=engine.Model!;profile.Effort=engine.Effort!;profile.Roles=new(engine.RoleModels);
            profile.Save();return;
        }
        SaveAccountPreferences();
    }
}
