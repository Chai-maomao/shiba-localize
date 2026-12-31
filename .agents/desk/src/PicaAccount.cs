namespace Shiba;

internal sealed partial class CommunityWindow {
    static string PicaProfile=>Combine(Engine.Storage,"Community","Account");
    static bool HasSession=>File.Exists(Combine(PicaProfile,"pica-session.bin"));
    readonly TextBlock accountState=T("",13,Gray);
    readonly StackPanel accountRow=Row();
    Button signIn=null!,signOut=null!;
    bool expired;
    bool RequiresPica=>site.SelectedIndex is 0 or 2;
    void AddAccountControls(){
        signIn=ButtonFor("登录哔咔",()=>ManageAccount(),false,false);
        signOut=ButtonFor("退出登录",()=>_=Logout(),false,true);
        accountState.Margin=Gap(right:12);
        foreach(var b in new[]{signIn,signOut}){
            b.MinHeight=32;b.Padding=new(12,5,12,5);b.FontSize=13;
        }
        accountRow.Children.Add(accountState);accountRow.Children.Add(signIn);accountRow.Children.Add(signOut);
        accountRow.HorizontalAlignment=HorizontalAlignment.Right;
        site.SelectionChanged+=(_,_)=>UpdateAccount();
        UpdateAccount();
    }
    void UpdateAccount(){
        accountRow.Visibility=RequiresPica?Visibility.Visible:Visibility.Collapsed;
        bool saved=HasSession;
        accountState.Text=expired?"哔咔 · 需要重新验证":saved?"哔咔 · 已保存登录":"哔咔 · 联网更新需登录";
        accountState.Foreground=ColorOf(expired?Rose:saved?Accent:Gray);
        signIn.Content=expired?"重新登录":saved?"切换账号":"登录哔咔";
        signOut.Visibility=saved?Visibility.Visible:Visibility.Collapsed;
        signIn.IsEnabled=signOut.IsEnabled=!active;
    }
    bool ManageAccount(bool forUpdate=false){
        if(active||disposed)return false;
        if(!File.Exists(Exe)){status.Text="未找到社区榜单组件。";return false;}
        var dialog=new PicaLogin(this,forUpdate,expired);
        var success=dialog.ShowDialog()==true;
        if(success){expired=false;status.Text="已登录哔咔。";}
        else if(forUpdate)status.Text="已取消更新。可查看本地榜单，或将来源切换为 E-Hentai。";
        UpdateAccount();
        return success;
    }
    async Task Logout(){
        if(active||disposed||MessageBox.Show(this,"移除当前 Windows 用户在这个工作台保存的哔咔登录？本地榜单、旧版账号配置和 Codex 登录均保留。",
            "退出哔咔",MessageBoxButton.OKCancel,MessageBoxImage.Question,MessageBoxResult.Cancel)!=MessageBoxResult.OK)return;
        active=true;IsEnabled=false;
        try{
            var result=await AccountCommand("logout",null,CancellationToken.None);
            if(result.Ok)expired=false;
            status.Text=result.Text;
        }finally{active=false;IsEnabled=true;UpdateAccount();}
    }
    internal static async Task<(bool Ok,string Text)> AccountCommand(string operation,byte[]? form,CancellationToken cancel){
        var start=new ProcessStartInfo(Exe){WorkingDirectory=AppContext.BaseDirectory,UseShellExecute=false,
            CreateNoWindow=true,RedirectStandardOutput=true,RedirectStandardError=true,
            RedirectStandardInput=true,StandardOutputEncoding=Encoding.UTF8};
        start.Environment["SHIBA_BOARD_DESKTOP"]="1";
        start.Environment["SHIBA_BOARD_PROFILE"]=PicaProfile;
        start.ArgumentList.Add("-account");start.ArgumentList.Add(operation);
        try{
            using var p=Process.Start(start)??throw new InvalidOperationException();
            using var timeout=CancellationTokenSource.CreateLinkedTokenSource(cancel);
            timeout.CancelAfter(TimeSpan.FromSeconds(32));
            using var stop=timeout.Token.Register(()=>{try{if(!p.HasExited)p.Kill(true);}catch{}});
            var error=p.StandardError.BaseStream.CopyToAsync(Stream.Null);
            var output=p.StandardOutput.ReadToEndAsync();
            if(form!=null){
                try{await p.StandardInput.BaseStream.WriteAsync(form,timeout.Token);}
                finally{Array.Clear(form);}
            }
            p.StandardInput.Close();
            await p.WaitForExitAsync(timeout.Token);await error;
            var message=Fields.Brief(await output,180);
            return (p.ExitCode==0,message!=""?message:"没有收到登录结果，请稍后再试。");
        }catch(OperationCanceledException){return (false,"登录已取消或超时。");}
        catch{return (false,"无法使用哔咔账号组件，请检查工作台文件。");}
        finally{if(form!=null)Array.Clear(form);}
    }
}

internal sealed class PicaLogin : Window {
    readonly TextBox account=new(){FontSize=15,Padding=new(9,8,9,8),MaxLength=256};
    readonly PasswordBox password=new(){FontSize=15,Padding=new(9,8,9,8),MaxLength=512};
    readonly TextBlock feedback=T("",13,Rose);
    readonly Button submit,legacy;
    readonly CancellationTokenSource lifetime=new();
    bool waiting;
    internal PicaLogin(Window owner,bool forUpdate,bool expired){
        Owner=owner;Title="登录哔咔";WindowStartupLocation=WindowStartupLocation.CenterOwner;
        Width=460;SizeToContent=SizeToContent.Height;MaxHeight=SystemParameters.WorkArea.Height;
        ResizeMode=ResizeMode.NoResize;ShowInTaskbar=false;FontFamily=owner.FontFamily;Background=ColorOf(Paper);
        TextBlock Note(string text,int gap=12){
            var t=T(text,13,Gray);t.TextWrapping=TextWrapping.Wrap;t.LineHeight=21;t.Margin=Gap(top:gap,bottom:6);return t;
        }
        var title=T(expired?"重新登录哔咔":"登录哔咔",22,Ink,true);
        var hint=Note(forUpdate?"当前来源包含哔咔。登录后会再请你确认本次更新。":"仅更新哔咔榜单需要登录。请使用哔咔账号，和 Codex 登录无关。",7);
        submit=ButtonFor("登录哔咔",()=>_=Submit(false),true);submit.IsDefault=true;
        var close=ButtonFor("取消",()=>DialogResult=false);close.IsCancel=true;close.Margin=Gap(right:10);
        legacy=ButtonFor("使用本机旧版配置登录",()=>_=Submit(true),false,true);
        legacy.Padding=new(0,4,0,4);legacy.HorizontalAlignment=HorizontalAlignment.Left;legacy.FontSize=13;
        legacy.ToolTip="仅点击时读取当前 Windows 用户之前配置的哔咔账号和加密密码。";
        feedback.TextWrapping=TextWrapping.Wrap;feedback.Margin=Gap(bottom:10);
        var actions=Row(close,submit);actions.HorizontalAlignment=HorizontalAlignment.Right;
        var body=Stack(title,hint,Note("哔咔账号 / 邮箱"),account,Note("密码"),password,
            Note("账号与密码仅用于向哔咔验证，不会发送给模型。工作台只保存由 Windows 加密的登录凭据，可随时退出登录。"),
            legacy,feedback,actions);
        body.Margin=new(24);Content=new ScrollViewer{Content=body,VerticalScrollBarVisibility=ScrollBarVisibility.Auto};
        Loaded+=(_,_)=>account.Focus();
        Closed+=(_,_)=>{lifetime.Cancel();password.Clear();account.Clear();};
    }
    async Task Submit(bool old){
        if(waiting)return;
        using var secret=password.SecurePassword;
        if(!old&&(string.IsNullOrWhiteSpace(account.Text)||secret.Length==0)){
            feedback.Text="请输入哔咔账号和密码。";return;
        }
        waiting=true;submit.IsEnabled=legacy.IsEnabled=account.IsEnabled=password.IsEnabled=false;
        feedback.Foreground=ColorOf(Gray);feedback.Text="正在向哔咔验证…";
        var body=old?null:JsonSerializer.SerializeToUtf8Bytes(new{user=account.Text.Trim(),password=password.Password});
        password.Clear();
        var result=await CommunityWindow.AccountCommand(old?"legacy":"login",body,lifetime.Token);
        if(lifetime.IsCancellationRequested)return;
        if(result.Ok){DialogResult=true;return;}
        waiting=false;submit.IsEnabled=legacy.IsEnabled=account.IsEnabled=password.IsEnabled=true;
        feedback.Foreground=ColorOf(Rose);feedback.Text=result.Text;password.Focus();
    }
}
