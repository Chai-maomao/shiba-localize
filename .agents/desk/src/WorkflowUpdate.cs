using System.Net;
using System.Net.Http;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
namespace Shiba;

// Only the desktop entry point calls this client. No checkout, GitHub token,
// project file, or assistant is required. Pin every download to the same commit.
internal sealed class WorkflowUpdate {
    const string Repo="Chai-maomao/shiba-localize";
    const string Api="https://api.github.com/repos/"+Repo+"/";
    const string Raw="https://raw.githubusercontent.com/"+Repo+"/";
    const string Bin=".agents/desk/bin/";
    static readonly string[] Required=[
        "AGENTS.md","shiba.cmd",Bin+"柴猫猫工作台.exe",Bin+"ShibaDesk.dll",Bin+"ShibaDesk.runtimeconfig.json",
        ".agents/skills/koharu-lettering-zh/SKILL.md",".agents/skills/shiba-localize/SKILL.md",
        ".agents/skills/koharu-lettering-zh/scripts/cast_flow.py"
    ];
    static readonly HashSet<string> Programs=new(StringComparer.Ordinal){
        "柴猫猫工作台.exe","cat.ico","ShibaDesk.dll","ShibaDesk.runtimeconfig.json","CommunityBoard.exe",
        "Microsoft.Web.WebView2.Core.dll","Microsoft.Web.WebView2.Wpf.dll","WebView2Loader.dll",
        "THIRD_PARTY_NOTICES.txt","WebView2-LICENSE.txt","topics.json","desk_access.py","desk_cli.py",
        "feedback.py","local_letter.py","system_fonts.py","workspace_tools.py"
    };
    internal sealed record Revision(string Commit,Dictionary<string,string> Blobs);
    internal sealed record Change(string Path,string? Old,string? Next);
    internal sealed record Plan(string Id,Revision Target,Change[] Changes);
    internal sealed record Result(string Commit,int Count,bool Restart);
    readonly string root,store;
    readonly HttpClient http;
    readonly Action<string> status;
    internal WorkflowUpdate(string root,HttpClient http,Action<string> status){
        this.root=TrimEndingDirectorySeparator(GetFullPath(root));this.http=http;this.status=status;
        store=Combine(this.root,".agents","desk","updates");
    }
    internal static HttpClient Client()=>new(new HttpClientHandler{
        AllowAutoRedirect=false,UseCookies=false,AutomaticDecompression=DecompressionMethods.All
    }){Timeout=Timeout.InfiniteTimeSpan};
    static void Require(bool ok,string message){
        if(!ok)throw new InvalidDataException(message);
    }
    static bool Oid(string? value)=>value!=null&&Regex.IsMatch(value,@"\A[0-9a-f]{40}\z");
    internal static bool Managed(string path){
        if(path=="AGENTS.md"||path=="shiba.cmd"||path==".agents/desk/使用说明.md"||path==".agents/desk/工作台CLI.md")return true;
        if(path.StartsWith(Bin,StringComparison.Ordinal))return Programs.Contains(path[Bin.Length..]);
        if(!path.StartsWith(".agents/skills/koharu-lettering-zh/",StringComparison.Ordinal)
            &&!path.StartsWith(".agents/skills/shiba-localize/",StringComparison.Ordinal)
            &&!path.StartsWith(".agents/desk/src/",StringComparison.Ordinal))return false;
        if(GetExtension(path) is not (".md" or ".cs" or ".py" or ".ps1" or ".go" or ".html" or ".css" or ".js" or ".yaml"
            or ".json" or ".txt" or ".mod" or ".sum" or ".csv" or ".cjs"))return false;
        foreach(var piece in path.Split('/').Skip(1)){
            if(piece.Length==0||piece[0]=='.'||piece.EndsWith('.')||piece.EndsWith(' ')||piece.IndexOfAny(GetInvalidFileNameChars())>=0
                ||piece.StartsWith("README",StringComparison.OrdinalIgnoreCase)||piece is "release" or "sdkWV" or "__pycache__"
                ||Regex.IsMatch(piece,@"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\.|$)",RegexOptions.IgnoreCase|RegexOptions.CultureInvariant))return false;
        }
        return true;
    }
    // Reject redirected parents as well as links at the file itself.
    string Safe(string absolute){
        var path=GetFullPath(absolute);
        Require(path.StartsWith(root+DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase),"更新文件路径无效");
        for(string? p=path;p!=null&&!p.Equals(root,StringComparison.OrdinalIgnoreCase);p=GetDirectoryName(p)){
            try{Require(!File.GetAttributes(p).HasFlag(FileAttributes.ReparsePoint),"更新位置包含文件链接");}
            catch(FileNotFoundException){}catch(DirectoryNotFoundException){}
        }
        return path;
    }
    string FileAt(string dir,string relative){
        Require(Managed(relative),"更新清单中有不支持的路径");
        return Safe(Combine(dir,relative));
    }
    string State=>Safe(Combine(store,"installed.json"));
    string Pending=>Safe(Combine(store,"pending.json"));
    string Folder(string id){
        Require(Guid.TryParseExact(id,"N",out _),"无效的更新批次");
        return Safe(Combine(store,id));
    }
    static void WriteJson<T>(string path,T data){
        Directory.CreateDirectory(GetDirectoryName(path)!);
        var tmp=path+"."+Guid.NewGuid().ToString("N");
        try{
            using(var file=new FileStream(tmp,FileMode.CreateNew,FileAccess.Write,FileShare.None)){
                JsonSerializer.Serialize(file,data);file.Flush(true);
            }
            File.Move(tmp,path,true);
        }finally{if(File.Exists(tmp))File.Delete(tmp);}
    }
    internal static string GitBlob(byte[] bytes){
        // GitHub's tree API identifies Git blob objects including this header.
        using var digest=IncrementalHash.CreateHash(HashAlgorithmName.SHA1);
        digest.AppendData(Encoding.ASCII.GetBytes(FormattableString.Invariant($"blob {bytes.Length}\0")));
        digest.AppendData(bytes);
        return Convert.ToHexStringLower(digest.GetHashAndReset());
    }
    static bool Same(byte[] data,string id){
        if(GitBlob(data)==id)return true;
        if(data.AsSpan().IndexOf("\r\n"u8)<0||data.AsSpan().Contains((byte)0))return false;
        // A normal Windows checkout can have CRLF where Git stores LF.
        var n=0;
        for(int i=0;i<data.Length;i++)if(data[i]!=13||i+1==data.Length||data[i+1]!=10)data[n++]=data[i];
        return GitBlob(data[..n])==id;
    }
    static string? Hash(string path){
        if(!File.Exists(path))return null;
        using var stream=File.OpenRead(path);
        return Convert.ToHexString(SHA256.HashData(stream));
    }
    async Task<byte[]> Get(string address,int limit,int seconds,CancellationToken stop){
        using var timeout=CancellationTokenSource.CreateLinkedTokenSource(stop);
        timeout.CancelAfter(TimeSpan.FromSeconds(seconds));
        using var request=new HttpRequestMessage(HttpMethod.Get,address);
        request.Headers.UserAgent.ParseAdd("ShibaDesk-Workflow/1.0");
        request.Headers.CacheControl=new(){NoCache=true};
        using var response=await http.SendAsync(request,HttpCompletionOption.ResponseHeadersRead,timeout.Token);
        Require(response.StatusCode==HttpStatusCode.OK,"GitHub 暂时不可用");
        Require(response.Content.Headers.ContentLength.GetValueOrDefault()<=limit,"更新内容超出预期大小");
        await using var stream=await response.Content.ReadAsStreamAsync(timeout.Token);
        using var data=new MemoryStream();var block=new byte[65536];int read;
        while((read=await stream.ReadAsync(block,timeout.Token))>0){
            Require(data.Length+read<=limit,"更新响应过大");
            data.Write(block,0,read);
        }
        return data.ToArray();
    }
    async Task<JsonElement> Json(string url,int limit,int seconds,CancellationToken stop){
        using var doc=JsonDocument.Parse(await Get(Api+url,limit,seconds,stop));
        return doc.RootElement.Clone();
    }
    static string Text(JsonElement e,string key)=>e.GetProperty(key).GetString()??"";
    async Task<Dictionary<string,(string Id,int Size)>> Index(string commit,CancellationToken stop){
        var tree=await Json($"git/trees/{commit}?recursive=1",4*1024*1024,12,stop);
        Require(!tree.GetProperty("truncated").GetBoolean()&&Text(tree,"sha")==commit,"远端版本清单不完整");
        var names=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var files=new Dictionary<string,(string,int)>(StringComparer.Ordinal);
        long sum=0;
        foreach(var file in tree.GetProperty("tree").EnumerateArray()){
            var p=Text(file,"path");
            if(!Managed(p))continue;
            var oid=Text(file,"sha");
            Require(Text(file,"type")=="blob"&&Text(file,"mode") is "100644" or "100755"&&Oid(oid)&&names.Add(p),"更新清单有重复或无效文件");
            var bytes=file.GetProperty("size").GetInt32();
            Require(bytes is >=0 and <=67108864&&(sum+=bytes)<=134217728&&files.Count<2500,"工作流发布大小异常");
            files.Add(p,(oid,bytes));
        }
        Require(Required.All(f=>files.TryGetValue(f,out var item)&&item.Item2>0),"工作流发布不完整");
        return files;
    }
    string? Checkout(){
        var metadata=Safe(Combine(root,".git"));
        if(!Path.Exists(metadata))return null;
        Require(Directory.Exists(metadata),"开发工作树保留本地版本");
        var head=Safe(Combine(metadata,"HEAD"));
        Require(File.ReadAllText(head).Trim()=="ref: refs/heads/main","当前检出的是其他分支，保持本地版本");
        var branch=Safe(Combine(root,".git","refs","heads","main"));
        if(File.Exists(branch))return File.ReadAllText(branch).Trim();
        var packed=Safe(Combine(root,".git","packed-refs"));
        if(File.Exists(packed)){
            var id=File.ReadLines(packed).FirstOrDefault(l=>l.EndsWith(" refs/heads/main",StringComparison.Ordinal))?.Split(' ')[0];
            if(id!=null)return id;
        }
        throw new InvalidDataException("无法识别本地检出，保持当前版本");
    }
    Revision? Installed(){
        if(!File.Exists(State))return null;
        var rev=JsonSerializer.Deserialize<Revision>(File.ReadAllBytes(State));
        Require(rev?.Blobs!=null&&Oid(rev.Commit),"本地工作流版本记录不可用");
        return rev;
    }
    internal async Task<Result?> Run(CancellationToken stop,Func<string,bool> relaunch){
        Recover();
        var installed=Installed();
        var checkout=Checkout();
        var previous=installed?.Commit??checkout;
        var head=await Json("git/ref/heads/main",32768,5,stop);
        var obj=head.GetProperty("object");
        string target=Text(obj,"sha");
        Require(Text(head,"ref")=="refs/heads/main"&&Text(obj,"type")=="commit"&&Oid(target),"无法确定远端工作流版本");
        if(previous==target)return null;
        if(previous!=null){
            Require(Oid(previous),"本地版本号无效");
            var diff=await Json($"compare/{previous}...{target}?per_page=1",16*1024*1024,12,stop);
            if(Text(diff,"status")!="ahead"||Text(diff.GetProperty("merge_base_commit"),"sha")!=previous)return null;
        }
        var remote=await Index(target,stop);
        // Older checkouts can supply the baseline. An unpacked new client must
        // not silently install a pre-updater version on its first launch.
        Require(remote.ContainsKey(".agents/desk/src/WorkflowUpdate.cs"),"远端版本不支持自动更新");
        var next=new Revision(target,remote.ToDictionary(f=>f.Key,f=>f.Value.Id));
        // On the first launch from a checkout the Git objects are the baseline.
        // An unpacked ZIP needs no Git installation: compare its bytes once.
        if(installed==null&&previous!=null){
            var origin=await Index(previous,stop);
            installed=new Revision(previous,origin.ToDictionary(f=>f.Key,f=>f.Value.Id));
        }
        var changes=new List<Change>();
        foreach(var (name,item) in remote){
            stop.ThrowIfCancellationRequested();
            var path=FileAt(root,name);
            if(File.Exists(path)&&(installed?.Blobs.GetValueOrDefault(name)==item.Id||
                Same(File.ReadAllBytes(path),item.Id)))continue;
            changes.Add(new(name,Hash(path),item.Id));
        }
        if(installed!=null){
            var names=new HashSet<string>(remote.Keys,StringComparer.OrdinalIgnoreCase);
            foreach(var (name,oid) in installed.Blobs){
                if(names.Contains(name)||!Managed(name)||!Oid(oid))continue;
                var path=FileAt(root,name);
                if(File.Exists(path)&&Same(File.ReadAllBytes(path),oid))changes.Add(new(name,Hash(path),null));
            }
        }
        if(changes.Count==0){WriteJson(State,next);return null;}
        var plan=new Plan(Guid.NewGuid().ToString("N"),next,changes.ToArray());
        var batch=Folder(plan.Id);
        var fetch=changes.Where(c=>c.Next!=null).ToArray();
        var completed=0;
        status($"正在下载工作流更新　0 / {fetch.Length}");
        try{
            await Parallel.ForEachAsync(fetch,new ParallelOptions{MaxDegreeOfParallelism=4,CancellationToken=stop},async (file,ct)=>{
                var escaped=string.Join('/',file.Path.Split('/').Select(Uri.EscapeDataString));
                int size=remote[file.Path].Size;
                var data=await Get(Raw+target+"/"+escaped,size,45,ct);
                Require(data.Length==size&&GitBlob(data)==file.Next,"下载与发布版本不符");
                var tmp=FileAt(Combine(batch,"new"),file.Path);
                Directory.CreateDirectory(GetDirectoryName(tmp)!);
                await using(var stream=new FileStream(tmp,FileMode.CreateNew,FileAccess.Write,FileShare.None)){
                    await stream.WriteAsync(data,ct);stream.Flush(true);
                }
                status($"正在下载工作流更新　{Interlocked.Increment(ref completed)} / {fetch.Length}");
            });
            stop.ThrowIfCancellationRequested();
            status("正在安装工作流更新");
            return Apply(plan,relaunch);
        }finally{
            CleanDownloads(batch,fetch);
        }
    }
    void CleanDownloads(string batch,IEnumerable<Change> files){
        var empty=new HashSet<string>(StringComparer.OrdinalIgnoreCase){batch};
        foreach(var f in files){
            try{
                var tmp=FileAt(Combine(batch,"new"),f.Path);
                File.Delete(tmp);
                for(var p=GetDirectoryName(tmp);p!=null&&p.StartsWith(batch+DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase);p=GetDirectoryName(p))empty.Add(p);
            }catch{}
        }
        // Remove empty staging directories only. Keep every saved original.
        foreach(var folder in empty.OrderByDescending(x=>x.Length)){
            try{Directory.Delete(Safe(folder),false);}catch{}
        }
    }
    Result Apply(Plan plan,Func<string,bool> relaunch){
        var batch=Folder(plan.Id);
        WriteJson(Pending,plan);
        try{
            foreach(var file in plan.Changes){
                string dest=FileAt(root,file.Path);
                string saved=FileAt(Combine(batch,"before"),file.Path);
                Require(Hash(dest)==file.Old,"更新时本地文件有变化");
                Directory.CreateDirectory(GetDirectoryName(saved)!);
                if(file.Next==null){File.Move(dest,saved);continue;}
                string tmp=FileAt(Combine(batch,"new"),file.Path);
                Require(GitBlob(File.ReadAllBytes(tmp))==file.Next,"下载内容校验失败");
                if(file.Old!=null){
                    var flags=File.GetAttributes(dest);
                    File.Replace(tmp,dest,saved);
                    if((flags&FileAttributes.Hidden)!=0)File.SetAttributes(dest,File.GetAttributes(dest)|FileAttributes.Hidden);
                }else{
                    Directory.CreateDirectory(GetDirectoryName(dest)!);File.Move(tmp,dest);
                }
            }
            var restart=plan.Changes.Any(f=>f.Path.StartsWith(Bin,StringComparison.Ordinal)&&
                (f.Path.EndsWith(".dll",StringComparison.OrdinalIgnoreCase)||f.Path==Bin+"柴猫猫工作台.exe"||f.Path==Bin+"ShibaDesk.runtimeconfig.json"));
            if(restart)Require(relaunch(plan.Target.Commit),"新版工作台未能启动");
            WriteJson(State,plan.Target);
            try{File.Delete(Pending);}catch{}
            return new Result(plan.Target.Commit,plan.Changes.Length,restart);
        }catch{Recover();throw;}
    }
    // A journal survives power loss between replacing the first and last file.
    // Never undo somebody's edit made after the interrupted installation.
    internal void Recover(){
        if(!File.Exists(Pending))return;
        var plan=JsonSerializer.Deserialize<Plan>(File.ReadAllBytes(Pending))??throw new InvalidDataException();
        if(Installed()?.Commit!=plan.Target.Commit){
            status("正在恢复上次更新前的工作流");
            var batch=Folder(plan.Id);
            foreach(var file in plan.Changes.Reverse()){
                var dest=FileAt(root,file.Path);
                var saved=FileAt(Combine(batch,"before"),file.Path);
                if(file.Old!=null&&!File.Exists(saved))continue;
                if(file.Old==null&&File.Exists(FileAt(Combine(batch,"new"),file.Path)))continue;
                if(Hash(dest)==file.Old)continue;
                Require(file.Next==null?!File.Exists(dest):File.Exists(dest)&&GitBlob(File.ReadAllBytes(dest))==file.Next,
                    "文件在安装中途被改动，已保留备份");
                if(file.Old==null){File.Delete(dest);continue;}
                Require(Hash(saved)==file.Old,"备份文件校验失败");
                if(File.Exists(dest))File.Replace(saved,dest,null);
                else File.Move(saved,dest);
            }
        }
        File.Delete(Pending);
    }
    internal void Note(string message){
        try{
            var file=Safe(Combine(store,"last-check.txt"));
            Directory.CreateDirectory(store);
            File.WriteAllText(file,DateTimeOffset.Now.ToString("u")+"  "+message,Encoding.UTF8);
        }catch{}
    }
}
