namespace Shiba;

internal sealed record CliLocation(string Exe,bool Desktop,string Version=""){
    public string Label=>Desktop?"桌面内置 CLI":"独立 CLI（备用）";
    public string Caption=>Version==""?Label:Label+" "+Version;
    internal CliLocation WithVersion(string output){
        var token=output.Split((char[]?)null,StringSplitOptions.RemoveEmptyEntries).ElementAtOrDefault(1)??"";
        return this with{Version=token.Length<=64&&System.Text.RegularExpressions.Regex.IsMatch(token,
            @"^[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.+-]+)?$")?token:""};
    }
}
internal sealed partial class Engine {
    internal CliLocation? SelectedCli {get;private set;}
    internal string CliInfo {get;private set;}="";
    string? codex=>SelectedCli?.Exe;

    internal static async Task<List<CliLocation>> FindClients(){
        var clients=new List<CliLocation>();
        void Add(string file,bool desktop){
            if(File.Exists(file)&&!clients.Any(x=>StringComparer.OrdinalIgnoreCase.Equals(x.Exe,file)))
                clients.Add(new(file,desktop));
        }
        // Explorer-launched shortcuts need not inherit the desktop app's PATH.
        try{
            using var timeout=new CancellationTokenSource(TimeSpan.FromSeconds(6));
            var ps=Combine(Environment.SystemDirectory,@"WindowsPowerShell\v1.0\powershell.exe");
            const string query="[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-AppxPackage -Name OpenAI.Codex | Sort-Object Version -Descending | Select-Object -ExpandProperty InstallLocation";
            var r=await Run(ps,Empty,["-NoProfile","-NonInteractive","-Command",query],timeout.Token);
            if(r.Code==0)foreach(var path in r.Out.Split('\n',StringSplitOptions.TrimEntries|StringSplitOptions.RemoveEmptyEntries)){
                if(IsPathFullyQualified(path))Add(Combine(path,"app","resources","codex.exe"),true);
            }
        }catch(Exception e) when(e is OperationCanceledException or System.ComponentModel.Win32Exception or IOException or DeskError){}
        var pathDirs=(Environment.GetEnvironmentVariable("PATH")??"").Split(';',StringSplitOptions.TrimEntries)
            .Select(x=>x.Trim('"')).Where(IsPathFullyQualified).Select(TrimEndingDirectorySeparator).ToArray();
        foreach(var path in pathDirs)
            if(path.EndsWith(@"\app\resources",StringComparison.OrdinalIgnoreCase)
                &&path.Contains(@"\OpenAI.Codex_",StringComparison.OrdinalIgnoreCase))Add(Combine(path,"codex.exe"),true);
        var npm=Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
            "npm","node_modules","@openai","codex","node_modules","@openai","codex-win32-x64","vendor","x86_64-pc-windows-msvc");
        Add(Combine(npm,"bin","codex.exe"),false);
        Add(Combine(npm,"codex.exe"),false);
        foreach(var path in pathDirs)
            if(!path.EndsWith(@"\WindowsApps",StringComparison.OrdinalIgnoreCase))Add(Combine(path,"codex.exe"),false);
        return clients;
    }
    internal async Task<string?> SelectClient(IEnumerable<CliLocation> candidates){
        if(ApiBroken)return "API 配置无法读取，请打开 API 设置";
        var errors=new List<string>();
        CliLocation? signedOut=null;
        SelectedCli=null;CliInfo="";
        foreach(var candidate in candidates){
            using var timeout=new CancellationTokenSource(TimeSpan.FromSeconds(25));
            try{
                var ct=timeout.Token;
                var version=await Run(candidate.Exe,Empty,["--version"],ct);
                if(version.Code!=0||!version.Out.StartsWith("codex-cli ",StringComparison.OrdinalIgnoreCase))
                    throw new DeskError("无法识别 CLI 版本");
                var client=candidate.WithVersion(version.Out);
                if(ActiveApi is ApiProfile profile){
                    SelectedCli=client;
                    CliInfo=client.Label+"   "+Fields.Brief(version.Out,80)+"\n"+profile.Host+"   "+Model;
                    return null;
                }
                if((await Run(client.Exe,Empty,["login","status"],ct)).Code!=0){
                    signedOut??=client;
                    errors.Add(client.Label+" 未登录");
                    continue;
                }
                await Discover(client.Exe,ct);
                SelectedCli=client;
                CliInfo=string.Join("\n",new[]{client.Label+"   "+Fields.Brief(version.Out,80),client.Exe}.Concat(errors));
                return null;
            }catch(Exception e){
                var reason=e switch{DeskError=>e.Message,OperationCanceledException=>"连接超时",_=>"无法启动或读取模型列表"};
                errors.Add(candidate.Label+" "+reason);
            }
        }
        SelectedCli=signedOut;
        CliInfo=string.Join("\n",errors);
        if(signedOut!=null)return "请登录"+signedOut.Label;
        return errors.Count==0?"找不到 Codex CLI":CliInfo;
    }
}
