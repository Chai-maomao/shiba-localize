using System.Net;
using System.Net.Http;
using System.Collections.Concurrent;
namespace Shiba;

// Local, synthetic GitHub responses. Never uses a book, network, Git credentials
// or the installed user's profile. This file is not part of the desktop build.
internal static class WorkflowUpdateTests {
    const string Bin=".agents/desk/bin/", Ui=Bin+"ShibaDesk.dll", Host=Bin+"柴猫猫工作台.exe";
    const string Main="AGENTS.md", Marker=".agents/desk/src/WorkflowUpdate.cs";
    const string Skill=".agents/skills/shiba-localize/SKILL.md";
    const string Old=".agents/skills/shiba-localize/references/旧页.md";
    const string New=".agents/skills/shiba-localize/references/新页.md";
    static readonly string A=new('a',40),B=new('b',40),C=new('c',40);
    static void Check(bool ok,string why){if(!ok)throw new Exception(why);}
    static byte[] Bytes(string text)=>Encoding.UTF8.GetBytes(text);
    sealed class Fixture:HttpMessageHandler {
        public string Head=A;
        public bool Ahead=true,Truncated,Offline;
        public string? Corrupt;
        public int Calls;
        public readonly ConcurrentBag<string> Raw=new();
        public readonly Dictionary<string,byte[]> Files=new(){
            [Main]=Bytes("one\n"),["shiba.cmd"]=Bytes("launch\n"),
            [Host]=Bytes("host"),[Ui]=Bytes("ui"),[Bin+"ShibaDesk.runtimeconfig.json"]=Bytes("{}"),
            [Skill]=Bytes("skill\n"),[".agents/skills/koharu-lettering-zh/SKILL.md"]=Bytes("lettering"),
            [".agents/skills/koharu-lettering-zh/scripts/cast_flow.py"]=Bytes("pass"),
            [Marker]=Bytes("client"),[Old]=Bytes("old")
        };
        public Dictionary<string,byte[]>? Initial;
        public void Write(string dir){
            foreach(var (path,content) in Files){
                var name=Combine(dir,path);Directory.CreateDirectory(GetDirectoryName(name)!);
                if(!File.Exists(name))File.WriteAllBytes(name,content);
            }
        }
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken ct){
            ct.ThrowIfCancellationRequested();Interlocked.Increment(ref Calls);
            if(Offline)throw new HttpRequestException("synthetic offline");
            var uri=request.RequestUri!;var path=Uri.UnescapeDataString(uri.AbsolutePath);
            Check(uri.Scheme=="https"&&request.Headers.Authorization==null,"unexpected authorization");
            byte[] result;
            if(uri.Host=="raw.githubusercontent.com"){
                string prefix="/Chai-maomao/shiba-localize/"+Head+"/";
                Check(path.StartsWith(prefix),"unpinned download");
                var name=path[prefix.Length..];Raw.Add(name);result=Files[name].ToArray();
                if(name==Corrupt)result[0]^=1;
            }else{
                Check(uri.Host=="api.github.com","unexpected endpoint");
                if(path.EndsWith("/git/ref/heads/main"))result=JsonSerializer.SerializeToUtf8Bytes(new {
                    @ref="refs/heads/main",@object=new{type="commit",sha=Head}});
                else if(path.Contains("/compare/"))result=JsonSerializer.SerializeToUtf8Bytes(new{
                    status=Ahead?"ahead":"behind",merge_base_commit=new{sha=GetFileName(path)[..40]}});
                else{
                    Check(path.Contains("/git/trees/"),"unexpected route");var sha=GetFileName(path);
                    var files=sha==A&&Initial!=null?Initial:Files;
                    result=JsonSerializer.SerializeToUtf8Bytes(new{sha,truncated=Truncated,tree=files.Select(f=>new{
                        path=f.Key,type="blob",mode="100644",size=f.Value.Length,sha=WorkflowUpdate.GitBlob(f.Value)})});
                }
            }
            return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK){Content=new ByteArrayContent(result)});
        }
    }
    static async Task Rejected(Func<Task> run,string label){
        try{await run();}catch(Exception e)when(e is IOException or InvalidDataException or OperationCanceledException or UnauthorizedAccessException){return;}
        throw new Exception("expected failure: "+label);
    }
    static async Task Cases(string root){
        string At(string name)=>Combine(root,name);
        string Read(string name)=>File.ReadAllText(At(name));
        var f=new Fixture();f.Write(root);
        File.WriteAllText(At(Main),"one\r\n");File.SetAttributes(At(Main),FileAttributes.Hidden);
        string[] ignored=[".cast-jobs/1/log.txt",".agents/资源/本地字体/foo.txt",".agents/desk/updates/key.json",
            ".agents/desk/bin/dev-tests.enabled",".agents/desk/bin/other.exe",".git/config","README.md",
            ".agents/skills/shiba-localize/README.md",".agents/desk/src/../bad.cs",".agents/desk/src/a.cs:evil.cs"];
        foreach(var path in ignored)Check(!WorkflowUpdate.Managed(path),"unexpected update of "+path);
        foreach(var name in ignored.Take(3)){
            Directory.CreateDirectory(GetDirectoryName(At(name))!);File.WriteAllText(At(name),"keep");f.Files[name]=Bytes("remote");
        }
        using var client=new HttpClient(f);var update=new WorkflowUpdate(root,client,_=>{});
        Task<WorkflowUpdate.Result?> Run()=>update.Run(default,_=>false);
        Check(await Run()==null&&f.Raw.Count==0,"first ZIP launch / CRLF");
        var calls=f.Calls;
        Check(await Run()==null&&f.Calls==calls+1,"unchanged revision must use one request");
        f.Offline=true;
        try{await Run();throw new Exception("missing offline error");}
        catch(HttpRequestException){update.Note("offline");}
        Check(Read(Main)=="one\r\n"&&Read(".agents/desk/updates/last-check.txt").Contains("offline"),"offline must preserve installed version");
        f.Offline=false;
        f.Head=B;f.Files[Main]=Bytes("two");f.Files[New]=Bytes("created");f.Files.Remove(Old);
        File.WriteAllText(At(Skill),"local customization");
        f.Ahead=false;Check(await Run()==null&&f.Raw.Count==0,"downgrade");f.Ahead=true;
        f.Truncated=true;await Rejected(Run,"truncated tree");f.Truncated=false;
        f.Corrupt=New;await Rejected(Run,"damaged blob");f.Corrupt=null;
        Check(Read(Main)=="one\r\n"&&Read(Old)=="old"&&!File.Exists(At(New)),"partial download applied");
        f.Files[Ui]=Bytes("updated UI");await Rejected(Run,"start failed");
        Check(Read(Main)=="one\r\n"&&Read(Ui)=="ui"&&Read(Old)=="old"&&!File.Exists(At(New)),"relaunch rollback");
        using(var hold=File.Open(At(Ui),FileMode.Open,FileAccess.Read,FileShare.Read))await Rejected(Run,"locked DLL");
        Check(Read(Main)=="one\r\n"&&Read(Ui)=="ui","locked file rollback");
        f.Files[Ui]=Bytes("ui");f.Raw.Clear();
        var r=await Run();
        Check(r is {Count:3,Restart:false}&&Read(Main)=="two"&&Read(New)=="created"&&!File.Exists(At(Old)),"incremental update");
        Check(f.Raw.Count==2&&Read(Skill)=="local customization","unnecessary overwrites");
        Check(File.GetAttributes(At(Main)).HasFlag(FileAttributes.Hidden),"hidden attribute");
        foreach(var name in ignored.Take(3))Check(Read(name)=="keep","user file touched");
        var store=At(".agents/desk/updates");
        Check(!File.Exists(Combine(store,"pending.json")),"pending not cleared");
        Check(Directory.GetDirectories(store).Any(d=>File.Exists(Combine(d,"before",Main))),"backup missing");
        f.Head=C;f.Files[Skill]=Bytes("updated\n");
        using var cancel=new CancellationTokenSource();
        var canceled=new WorkflowUpdate(root,client,s=>{if(s.StartsWith("正在下载"))cancel.Cancel();});
        await Rejected(()=>canceled.Run(cancel.Token,_=>false),"user skip");
        Check(Read(Skill)=="local customization","skipped update applied");
        // Simulate power loss after a replace and before the installed marker.
        var id=Guid.NewGuid().ToString("N");var saved=Combine(store,id,"before",Skill);
        Directory.CreateDirectory(GetDirectoryName(saved)!);File.Move(At(Skill),saved);File.WriteAllBytes(At(Skill),f.Files[Skill]);
        var hash=Convert.ToHexString(System.Security.Cryptography.SHA256.HashData(File.ReadAllBytes(saved)));
        var pending=new WorkflowUpdate.Plan(id,new(C,new()),[new(Skill,hash,WorkflowUpdate.GitBlob(f.Files[Skill]))]);
        File.WriteAllBytes(Combine(store,"pending.json"),JsonSerializer.SerializeToUtf8Bytes(pending));
        update.Recover();Check(Read(Skill)=="local customization","interrupted recovery");
        string checkout=At("old checkout");var older=new Fixture();older.Files.Remove(Marker);older.Write(checkout);
        var git=Combine(checkout,".git");Directory.CreateDirectory(Combine(git,"refs/heads"));
        File.WriteAllText(Combine(git,"HEAD"),"ref: refs/heads/main");File.WriteAllText(Combine(git,"refs/heads/main"),A);
        older.Initial=new(older.Files);older.Head=B;older.Files[Marker]=Bytes("new client");
        using var http=new HttpClient(older);
        var up=new WorkflowUpdate(checkout,http,_=>{});
        Check((await up.Run(default,_=>false))?.Count==1&&older.Raw.Single()==Marker,"pre-updater checkout");
        var before=older.Calls;
        File.WriteAllText(Combine(git,"HEAD"),"ref: refs/heads/local");
        await Rejected(()=>up.Run(default,_=>false),"development branch");
        Check(before==older.Calls,"must not update another branch");
    }
    static async Task Handoff(string root){
        if(!WorkflowStartup.Reopened(root,out var version))throw new Exception("parent/child handoff rejected");
        if(version!=null){File.WriteAllText(Combine(root,"child-ok"),version);return;}
        var f=new Fixture();
        foreach(var name in new[]{Host,Ui,Bin+"ShibaDesk.runtimeconfig.json"})f.Files[name]=File.ReadAllBytes(Combine(root,name));
        f.Write(root);using var client=new HttpClient(f);var up=new WorkflowUpdate(root,client,_=>{});
        await up.Run(default,_=>false);f.Head=B;
        foreach(var name in new[]{Host,Ui})f.Files[name]=[..f.Files[name],0];
        var result=await up.Run(default,sha=>WorkflowStartup.Reopen(root,sha));
        Check(result is {Restart:true, Count:2},"expected real relaunch");
    }
    public static async Task<int> MainAsync(string[] args){
        if(args.Length==0){
            var dir=GetFullPath(Combine(AppContext.BaseDirectory,"../../.."));
            try{await Handoff(dir);return 0;}catch(Exception e){File.WriteAllText(Combine(dir,"handoff-error"),e.ToString());return 1;}
        }
        var root=GetFullPath(args[0]);await Cases(Combine(root,"fixtures"));
        var live=Combine(root,"relaunch");var bin=Combine(live,Bin);Directory.CreateDirectory(bin);
        foreach(var part in new[]{Host,Ui,Bin+"ShibaDesk.runtimeconfig.json"})File.Copy(Combine(AppContext.BaseDirectory,GetFileName(part)),Combine(live,part));
        using var parent=Process.Start(new ProcessStartInfo(Combine(live,Host)){WorkingDirectory=bin,UseShellExecute=false,CreateNoWindow=true})!;
        Check(parent.WaitForExit(30000),"parent did not exit");
        var child=Combine(live,"child-ok");var error=Combine(live,"handoff-error");
        for(int n=0;n<100&&!File.Exists(child)&&!File.Exists(error);n++)await Task.Delay(100);
        if(File.Exists(error))throw new Exception(File.ReadAllText(error));
        Check(parent.ExitCode==0&&File.Exists(child)&&File.ReadAllText(child)==B,"child did not load installed revision");
        Console.WriteLine("PASS  ZIP, checkout, no-op, paths, skip, bad download, lock, rollback, journal, backups, true Windows relaunch");
        return 0;
    }
}
internal static class TestHost {
    public static Task<int> Main(string[] args)=>WorkflowUpdateTests.MainAsync(args);
}
