using System.IO.Pipes;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Runtime.InteropServices;

namespace Shiba;

internal sealed partial class Engine {
    // Kept inside this process. The client only receives an unrelated one-time ticket.
    internal string? BridgeTurn(Job job) =>
        job.Phase is "READ" or "DESIGN" or "SPLIT" or "LOCALIZE" or "MERGE" && owner==job &&
        active!=null && turn!="" && !WaitingFor(job) ? thread+"\n"+turn : null;
}

internal partial class Desk {
    const int BridgeSchema=1;
    const int RequestLimit=128*1024;
    static readonly Regex DeskId=new(@"\A[0-9a-f]{32}\z");
    readonly Dictionary<string,Permit> permits=new();
    sealed record Permit(string Action,Job? Job,string Context,string Ticket,long Expires);
    sealed class BridgeFailure(string code):Exception(code);

    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool GetNamedPipeClientSessionId(Microsoft.Win32.SafeHandles.SafePipeHandle pipe,
                                                   out uint id);
    static void Demand(bool valid,string code="PROTOCOL"){
        if(!valid)throw new BridgeFailure(code);
    }
    static object Failed(string code)=>new{schema=BridgeSchema,ok=false,code};

    // Wire once from Desk's non-preview constructor, after ControlsPanel().
    void EnableDeskBridge(){
        if(preview)return;
        var stop=new CancellationTokenSource();
        Closed+=(_,_)=>stop.Cancel();
        engine.StandbyChanged+=(_,_)=>permits.Clear();
        string dir=TrimEndingDirectorySeparator(GetFullPath(engine.Root)).ToUpperInvariant();
        string tag=Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(dir)))[..24];
        _=Task.Run(()=>ServeDeskPipe("ShibaDesk-v1-"+tag,stop.Token));
    }

    async Task ServeDeskPipe(string name,CancellationToken stop){
        using var process=Process.GetCurrentProcess();
        int session=process.SessionId;
        while(!stop.IsCancellationRequested){
            try{
                using var pipe=new NamedPipeServerStream(name,PipeDirection.InOut,1,
                    PipeTransmissionMode.Byte,PipeOptions.Asynchronous|PipeOptions.CurrentUserOnly);
                while(!stop.IsCancellationRequested){
                    await pipe.WaitForConnectionAsync(stop);
                    try{
                        if(GetNamedPipeClientSessionId(pipe.SafePipeHandle,out var id)&&id==session)
                            await ServeDeskRequest(pipe,stop);
                    }catch(Exception){ /* A disconnected client never stops a job or the listener. */ }
                    finally{if(pipe.IsConnected)pipe.Disconnect();}
                }
            }catch(OperationCanceledException) when(stop.IsCancellationRequested){return;}
            catch(Exception){if(!stop.IsCancellationRequested)await Task.Delay(1200,stop);}
        }
    }

    async Task ServeDeskRequest(NamedPipeServerStream pipe,CancellationToken stop){
        using var timeout=CancellationTokenSource.CreateLinkedTokenSource(stop);
        timeout.CancelAfter(5000);
        var ct=timeout.Token;
        object reply;
        try{
            using var bytes=new MemoryStream();
            var block=new byte[4096];
            while(true){
                int n=await pipe.ReadAsync(block.AsMemory(),ct);
                if(n==0)return;
                Demand(bytes.Length+n<=RequestLimit);
                int end=Array.IndexOf(block,(byte)'\n',0,n);
                Demand(end<0||end==n-1);
                bytes.Write(block,0,n);
                if(end>=0)break;
            }
            using var doc=JsonDocument.Parse(bytes.ToArray(),new JsonDocumentOptions{MaxDepth=4});
            var query=doc.RootElement.Clone();
            reply=await Dispatcher.InvokeAsync(()=>BridgeRequest(query),DispatcherPriority.Background,ct)
                .Task.Unwrap().WaitAsync(ct);
        }catch(BridgeFailure err){reply=Failed(err.Message);}
        catch(JsonException){reply=Failed("PROTOCOL");}
        catch(OperationCanceledException){return;}
        catch(Exception){reply=Failed("UNCERTAIN");}
        var output=Encoding.UTF8.GetBytes(JsonSerializer.Serialize(reply)+"\n");
        await pipe.WriteAsync(output.AsMemory(),ct);
        await pipe.FlushAsync(ct);
    }

    // Query metadata without requesting read access to the file's contents.
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,ExactSpelling=true,SetLastError=true)]
    static extern Microsoft.Win32.SafeHandles.SafeFileHandle CreateFileW(string path,uint access,
        uint share,IntPtr security,uint disposition,uint flags,IntPtr template);
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool GetFileInformationByHandle(Microsoft.Win32.SafeHandles.SafeFileHandle file,
        [Out] uint[] info);
    static void SingleFile(string path){
        using var handle=CreateFileW(path,0,7,IntPtr.Zero,3,0x00200000,IntPtr.Zero);
        var info=new uint[13]; // BY_HANDLE_FILE_INFORMATION, number of links at byte 40
        Demand(!handle.IsInvalid&&GetFileInformationByHandle(handle,info)&&info[10]==1&&
               (info[0]&(uint)(FileAttributes.Directory|FileAttributes.ReparsePoint))==0,"UNSAFE");
    }
    internal static bool Regular(string path,bool directory,bool optional=false){
        FileAttributes attrs;
        try{attrs=File.GetAttributes(path);}
        catch(FileNotFoundException) when(optional){return false;}
        catch(DirectoryNotFoundException) when(optional){return false;}
        Demand(!attrs.HasFlag(FileAttributes.ReparsePoint)&&
               attrs.HasFlag(FileAttributes.Directory)==directory,"UNSAFE");
        if(!directory)SingleFile(path);
        return true;
    }
    Job BridgeJob(string key){
        Demand(DeskId.IsMatch(key));
        var dir=Combine(engine.Jobs,key);
        try{
            Regular(engine.Jobs,true);Regular(dir,true);
            var path=Combine(dir,"status.json");
            Regular(path,false);
            Demand(new FileInfo(path).Length<=524288,"INVALID_DATA");
            var j=Job.Read(dir);
            Demand(!j.AtEnd||Engine.StageNames.ContainsKey(j.ResumePhase),"INVALID_DATA");
            return j;
        }catch(BridgeFailure){throw;}
        catch{throw new BridgeFailure("INVALID_DATA");}
    }
    static bool NeedsDesk(Job j){
        if(j.Phase is "DONE" or "REVIEW"||j.AtEnd&&j.ResumePhase=="DONE")return true;
        if(j.AtEnd)return false;
        if(j.Phase=="SCOPE")return false;
        if(j.Phase!="READ"){
            Regular(j.Edition,true);
            if(j.Phase=="LOCALIZE"){
                if(Regular(Engine.WaitMarker(j),false,true)&&PendingProof(j))return true;
                Regular(Combine(j.PartDir,"C"),true);
                Regular(Combine(j.PartDir,"C","临时"),true);
            }
        }
        Regular(j.Stage,true);
        Regular(Combine(j.Stage,"待确认.txt"),false,true);
        return Engine.PendingQuestion(j)!=null;
    }

    // A local Downloads junction may point to another local volume. Resolve each
    // parent in order and vet the destination before following it. Never follow a leaf link.
    static string LocalSource(string value,int hops=0){
        Demand(hops<=12 && value.Length is >3 and <=32000 &&
               Regex.IsMatch(value,@"\A[A-Za-z]:[\\/]")&&!value[2..].Contains(':'),"SOURCE");
        string root=value[..2]+@"\";
        Demand(new DriveInfo(root).DriveType==DriveType.Fixed,"SOURCE");
        var parts=value[3..].Split(new[]{'\\','/'},StringSplitOptions.RemoveEmptyEntries);
        Demand(parts.Length>0,"SOURCE");
        string path=root;
        for(int i=0;i<parts.Length;i++){
            string part=parts[i];
            Demand(!part.EndsWith('.')&&!part.EndsWith(' ')&&
                   part.IndexOfAny(GetInvalidFileNameChars())<0&&
                   !part.Equals(".cast-jobs",StringComparison.OrdinalIgnoreCase)&&
                   !part.Equals(".agents",StringComparison.OrdinalIgnoreCase),"SOURCE");
            path=Combine(path,part);
            var attrs=File.GetAttributes(path);
            bool folder=attrs.HasFlag(FileAttributes.Directory);
            if(attrs.HasFlag(FileAttributes.ReparsePoint)){
                Demand(folder&&i+1<parts.Length,"SOURCE");
                var destination=Directory.ResolveLinkTarget(path,false)?.FullName??"";
                return LocalSource(Combine(destination,Join(parts[(i+1)..])),hops+1);
            }
            if(!folder)SingleFile(path);
            if(!folder)Demand(i==parts.Length-1&&GetExtension(path).ToLowerInvariant() is
                ".zip" or ".cbz" or ".pdf" or ".jpg" or ".jpeg" or ".png" or ".webp"
                or ".tif" or ".tiff" or ".bmp","SOURCE");
        }
        return path;
    }

    bool BridgeReady=>ready&&!checking&&loginCts==null&&!rollbackPending&&!posting&&!exit&&IsEnabled;
    string? BridgeAction(Job? job){
        if(!BridgeReady)return null;
        if(job==null)return !busy&&current==null&&source!=""&&mode=="full"?"start":null;
        if(job.AppBase)return null;
        if(busy){
            if(job!=running||cancel==null||cancel.IsCancellationRequested||
               job.Phase is not ("READ" or "DESIGN" or "SPLIT" or "LOCALIZE" or "MERGE")||job.AtEnd)return null;
            if(engine.WaitingFor(job))return engine.WaitingForHtml?null:"reply";
            return engine.BridgeTurn(job)!=null?"steer":null;
        }
        return NeedsDesk(job)?null:"continue";
    }
    string ContextFor(string action,Job? job)=>action switch{
        "start"=>source+"\n"+translateCover+"\n"+translateSfx,
        "steer"=>engine.BridgeTurn(job!)??"",
        _=>""
    };
    string? TicketFor(string? action,Job? job){
        if(action==null)return null;
        string key=job?.Id??"",context=ContextFor(action,job);
        long now=Environment.TickCount64;
        if(permits.TryGetValue(key,out var old)&&old.Action==action&&old.Job==job&&
           old.Context==context&&old.Expires>now)return old.Ticket;
        if(permits.Count>=128)permits.Clear();
        var ticket=Guid.NewGuid().ToString("N");
        permits[key]=new Permit(action,job,context,ticket,now+600000);
        return ticket;
    }
    void UseTicket(JsonElement q,string action,Job? job){
        string key=job?.Id??"";
        Demand(permits.TryGetValue(key,out var stored)&&stored.Action==action&&stored.Job==job&&
               stored.Ticket==q.S("ticket")&&stored.Context==ContextFor(action,job)&&
               stored.Expires>Environment.TickCount64,"STALE");
        Demand(BridgeAction(job)==action,"GATE");
        permits.Remove(key);
    }
    object LiveStatus(string key){
        Job? selected=running??current;
        if(key==""&&selected!=null&&DeskId.IsMatch(selected.Id))key=selected.Id;
        var job=key==""?null:BridgeJob(key);
        var action=BridgeAction(job);
        bool active=busy&&job!=null&&job==running;
        string state=job==null?(busy?"starting":"idle"):
            active?(engine.WaitingFor(job)?(engine.WaitingForHtml?"html":"standby"):"running"):
            job.Phase=="REVIEW"?"review":job.Phase=="DONE"?"done":job.AtEnd?"boundary":
            job.AppBase?"app":NeedsDesk(job)?"question":"paused";
        object? reported=null;
        if(active&&counts.TryGetValue(job!.Dir,out var c)&&c.total>0&&c.count>=0&&c.count<=c.total)
            reported=new{current=c.count,total=c.total};
        var cli=engine.SelectedCli is {} client ? new{channel=client.Desktop?"desktop":"standalone",
            version=client.Version,backend=engine.ActiveApi==null?"codex":"api"}:null;
        return new{schema=BridgeSchema,ok=true,ready=BridgeReady,busy,state,id=job?.Id,cli,appBase=job?.AppBase==true,
                   phase=job?.Phase,version=job?.Version,action,ticket=TicketFor(action,job),reported};
    }
    static bool Flag(JsonElement q,string key){
        if(!q.TryGetProperty(key,out var value))return false;
        Demand(value.ValueKind is JsonValueKind.False or JsonValueKind.True);
        return value.ValueKind==JsonValueKind.True;
    }
    async Task<object> BridgeRequest(JsonElement q){
        Demand(q.ValueKind==JsonValueKind.Object&&q.Get("schema").ValueKind==JsonValueKind.Number&&
               q.Get("schema").TryGetInt32(out var schema)&&schema==BridgeSchema);
        string action=q.S("command"),key=q.S("job");
        string[] allowed=action switch{
            "live"=>["job"],
            "start"=>["ticket","source","translate_cover","translate_sfx","confirm"],
            "reply" or "steer"=>["job","phase","version","ticket","message"],
            "continue"=>["job","phase","version","ticket","confirm"],
            _=>throw new BridgeFailure("PROTOCOL")
        };
        var seen=new HashSet<string>();
        foreach(var field in q.EnumerateObject())
            Demand(seen.Add(field.Name)&&(field.Name is "schema" or "command"||allowed.Contains(field.Name)));
        if(action=="live")return LiveStatus(key);
        Demand(BridgeReady,"NOT_READY");
        if(action is "continue" or "start"){
            Demand(Flag(q,"confirm"),"CONFIRM");
            Demand(!busy,"BUSY");
        }
        if(action=="start"){
            try{
                Regular(engine.Jobs,true,true);
                bool specified=q.TryGetProperty("source",out _);
                if(!specified){
                    Demand(!q.TryGetProperty("translate_cover",out _)&&!q.TryGetProperty("translate_sfx",out _));
                    UseTicket(q,action,null);
                }
                string local=LocalSource(specified?q.S("source"):source);
                Demand(!GetFullPath(engine.Jobs).StartsWith(local+DirectorySeparatorChar,
                       StringComparison.OrdinalIgnoreCase),"SOURCE");
                bool cover=specified?Flag(q,"translate_cover"):translateCover;
                bool sfx=specified?(!q.TryGetProperty("translate_sfx",out _)||Flag(q,"translate_sfx")):translateSfx;
                current=null;mode="full";error="";source=local;translateCover=cover;translateSfx=sfx;
            }catch(BridgeFailure){throw;}
            catch{throw new BridgeFailure("SOURCE");}
            permits.Clear();
            _=Begin();
        }else{
            var j=BridgeJob(key);
            Demand(q.S("phase")==j.Phase&&q.Get("version").ValueKind==JsonValueKind.Number&&
                   q.Get("version").TryGetInt32(out int version)&&version==j.Version,"STALE");
            UseTicket(q,action,j);
            if(action=="continue"){
                _=ProcessJob(j,j.AtEnd?"continue":"resume");
            }else{
                string message=q.S("message").Trim();
                Demand(message.Length is >0 and <=16000&&!message.Contains('\0'),"INPUT");
                if(action=="reply"){
                    Demand(engine.WaitingFor(j)&&!engine.WaitingForHtml&&engine.Wake(j,message),"STALE");
                    Activity(j,"你",message);
                }else{
                    Demand(engine.BridgeTurn(j)!=null,"STALE");
                    posting=true;
                    try{await engine.Steer(j,message);}
                    catch{Activity(j,"发送失败","请在工作台核对当前轮次是否收到补充。");return Failed("UNCERTAIN");}
                    finally{posting=false;}
                }
            }
        }
        return new{schema=BridgeSchema,ok=true,accepted=true,action};
    }


    static readonly Dictionary<string,string> EventCodes=new(){
        ["工具"]="workspace",["派工"]="dispatch",["工具提示"]="tool_hint",
        ["权限"]="access_denied",["重试"]="retry",["错误"]="error",
        ["试排未通过"]="trial_failed",["暂停"]="paused",["发送失败"]="send_failed",
        ["连接问题"]="connection",["自动修正"]="autofix",["待机"]="standby",["审校"]="review"
    };
    // Called from Activity(j,label,msg). No message, file name or account reaches this API.
    void NoteDeskEvent(Job j,string label){
        if(preview)return;
        if(label is "启动" or "待机" or "状态" or "暂停")permits.Clear();
        bool baseline=label=="启动";
        if(!baseline&&!EventCodes.ContainsKey(label))return;
        string? tmp=null;
        bool created=false;
        try{
            if(!DeskId.IsMatch(j.Id)||!Engine.StageNames.ContainsKey(j.Phase)||
               j.Version is <0 or >9999||
               !string.Equals(GetFullPath(j.Dir),Combine(engine.Jobs,j.Id),
                              StringComparison.OrdinalIgnoreCase))return;
            Regular(engine.Jobs,true);Regular(j.Dir,true);
            var file=Combine(j.Dir,".desk-metrics.json");
            var stages=new Dictionary<string,Dictionary<string,long>>();
            if(Regular(file,false,true)){
                if(new FileInfo(file).Length>1048576)return;
                using var doc=JsonDocument.Parse(File.ReadAllBytes(file));
                var existing=doc.RootElement;
                if(existing.GetProperty("schema").GetInt32()!=BridgeSchema)return;
                foreach(var stage in existing.GetProperty("stages").EnumerateObject()){
                    if(!Regex.IsMatch(stage.Name,@"\A[0-9]{1,4}:(SCOPE|READ|REVIEW|DESIGN|SPLIT|LOCALIZE|MERGE|DONE)\z"))return;
                    var row=stages[stage.Name]=new();
                    foreach(var entry in stage.Value.EnumerateObject()){
                        if(!EventCodes.ContainsValue(entry.Name)||!entry.Value.TryGetInt64(out long n)||n<0)return;
                        row[entry.Name]=n;
                    }
                }
            }
            string key=$"{j.Version}:{j.Phase}";
            if(!stages.TryGetValue(key,out var counters))stages[key]=counters=new();
            if(!baseline){
                string code=EventCodes[label];
                counters[code]=checked(counters.GetValueOrDefault(code)+1);
            }
            tmp=file+"."+Guid.NewGuid().ToString("N")+".tmp";
            string last_event=baseline?"started":EventCodes[label];
            using(var stream=new FileStream(tmp,FileMode.CreateNew,FileAccess.Write,FileShare.None)){
                created=true;
                JsonSerializer.Serialize(stream,new{schema=BridgeSchema,stages,last_event});
            }
            File.Move(tmp,file,true);
            tmp=null;
        }catch(Exception){ /* Diagnostics must not prevent delivery or transition. */ }
        finally{if(created&&tmp!=null)try{File.Delete(tmp);}catch{}}
    }
}

