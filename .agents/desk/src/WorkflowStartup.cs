namespace Shiba;

// The desktop checks once, after single-instance arbitration and before any
// task can run. CLI commands and direct Codex sessions never enter this path.
internal static class WorkflowStartup {
    const string Launch="SHIBA_DESK_UPDATE_REOPEN";
    static string Signal(string token)=>@"Local\ShibaDesk-Update-"+token;
    internal static bool Reopened(string root,out string? revision){
        revision=null;
        var value=Environment.GetEnvironmentVariable(Launch);
        if(value==null)return true;
        Environment.SetEnvironmentVariable(Launch,null);
        try{
            var args=value.Split(':');
            if(args.Length!=3||!Guid.TryParseExact(args[0],"N",out _))return false;
            using var parent=Process.GetProcessById(int.Parse(args[1]));
            if(!string.Equals(parent.MainModule?.FileName,Environment.ProcessPath,StringComparison.OrdinalIgnoreCase))return false;
            using(var signal=EventWaitHandle.OpenExisting(Signal(args[0])))signal.Set();
            if(!parent.WaitForExit(20000))return false;
            var path=Combine(root,".agents","desk","updates","installed.json");
            var saved=JsonSerializer.Deserialize<WorkflowUpdate.Revision>(File.ReadAllBytes(path));
            if(saved?.Commit!=args[2]||args[2].Length!=40)return false;
            revision=args[2];return true;
        }catch{return false;}
    }
    internal static bool Reopen(string root,string revision){
        var exe=Combine(root,".agents","desk","bin","柴猫猫工作台.exe");
        var token=Guid.NewGuid().ToString("N");
        using var ready=new EventWaitHandle(false,EventResetMode.ManualReset,Signal(token));
        var info=new ProcessStartInfo(exe){WorkingDirectory=GetDirectoryName(exe)!,UseShellExecute=false};
        info.Environment[Launch]=$"{token}:{Environment.ProcessId}:{revision}";
        using var child=Process.Start(info);
        // The new CLR has entered Main. Only then mark the new revision installed.
        if(child==null)return false;
        for(int n=0;n<100&&!child.HasExited;n++)if(ready.WaitOne(100))return true;
        return false;
    }
    internal static WorkflowUpdate.Result? Check(Application app,string root){
        using var cancel=new CancellationTokenSource(TimeSpan.FromMinutes(3));
        using var http=WorkflowUpdate.Client();
        string message="正在检查工作流更新";
        var updater=new WorkflowUpdate(root,http,s=>Volatile.Write(ref message,s));
        var task=Task.Run(async()=>{
            try{
                var result=await updater.Run(cancel.Token,id=>Reopen(root,id));
                updater.Note(result==null?"没有需要安装的工作流更新":$"已更新 {result.Count} 个文件　{result.Commit}");
                return result;
            }catch(Exception ex){
                updater.Note(ex is OperationCanceledException?"本次检查已跳过或超时":$"继续使用当前工作流　{ex.GetType().Name}　{ex.Message}");
                return null;
            }
        });
        if(!task.Wait(1200)){
            // Slow or offline networks must not strand the user at startup.
            var saved=app.ShutdownMode;
            app.ShutdownMode=ShutdownMode.OnExplicitShutdown;
            try{
                var line=T(Volatile.Read(ref message),14,Ink,true);
                line.Margin=Gap(right:85);line.VerticalAlignment=VerticalAlignment.Center;
                var skip=ButtonFor("跳过本次",cancel.Cancel,false,true);
                skip.MinHeight=28;skip.Padding=new(6,3,6,3);skip.FontSize=12;
                skip.HorizontalAlignment=HorizontalAlignment.Right;
                var bar=new ProgressBar{IsIndeterminate=true,Height=3,Foreground=ColorOf(Accent),Background=ColorOf(Light),BorderThickness=Gap(),Margin=Gap(top:6)};
                var area=Stack(Layer(line,skip),bar);area.Margin=new(18,12,18,17);
                var win=new Window{Title="柴猫猫工作台",Width=410,SizeToContent=SizeToContent.Height,
                    WindowStartupLocation=WindowStartupLocation.CenterScreen,ResizeMode=ResizeMode.NoResize,
                    Background=Brushes.White,FontFamily=new("Microsoft YaHei UI"),Content=area};
                var poll=new DispatcherTimer{Interval=TimeSpan.FromMilliseconds(100)};
                poll.Tick+=(_,_)=>{
                    line.Text=Volatile.Read(ref message);
                    skip.IsEnabled=!cancel.IsCancellationRequested&&(line.Text.StartsWith("正在下载")||line.Text.StartsWith("正在检查"));
                    if(task.IsCompleted)win.Close();
                };
                win.Closing+=(_,e)=>{if(!task.IsCompleted){cancel.Cancel();e.Cancel=true;}};
                try{poll.Start();win.ShowDialog();}finally{poll.Stop();}
            }finally{app.ShutdownMode=saved;}
        }
        return task.GetAwaiter().GetResult();
    }
}
