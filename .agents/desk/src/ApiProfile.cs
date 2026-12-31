using System.Net;
using System.Net.Http;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
namespace Shiba;

// One profile per Windows user and workbench installation. Never put the secret in CLI args or model.json.
internal sealed class ApiProfile {
    internal const string Provider="shiba_api", DefaultUrl="https://api.openai.com/v1", DefaultEffort="默认";
    internal static readonly string[] Levels=[DefaultEffort,"none","minimal","low","medium","high","xhigh"];
    internal static string? WireEffort(string? value)=>value==DefaultEffort?null:value;
    internal static string FileName=>Combine(Engine.Storage,"api.dpapi");
    public bool Enabled {get;set;}
    public string BaseUrl {get;set;}="";
    public string Key {get;set;}="";
    public string Model {get;set;}="";
    public string[] Models {get;set;}=[];
    public string Effort {get;set;}=DefaultEffort;
    public Dictionary<string,Assignment> Roles {get;set;}=new();
    internal string Host=>new Uri(BaseUrl).Authority;
    // Compare the exact destination, not the path, text casing, or a suffix of the hostname.
    internal static string Origin(string baseUrl){
        var u=new Uri(baseUrl);
        var host=u.IdnHost.ToLowerInvariant();
        if(u.HostNameType==UriHostNameType.IPv6)host="["+host.Trim('[',']')+"]";
        return u.Scheme+"://"+host+(u.IsDefaultPort?"":":"+u.Port);
    }
    internal static bool Local(Uri u)=>u.Host.Equals("localhost",StringComparison.OrdinalIgnoreCase)||
        IPAddress.TryParse(u.Host.Trim('[',']'),out var ip)&&IPAddress.IsLoopback(ip);
    internal static string Address(string text){
        text=text.Trim();
        if(text.Length is 0 or >1024||text.Any(char.IsWhiteSpace)||text.Contains('\\')||text.Contains('@')||text.Contains('?')||text.Contains('#')||
           !Uri.TryCreate(text,UriKind.Absolute,out var url)||url.UserInfo!=""||url.Host==""||url.Port<=0||
           !(url.Scheme=="https"||url.Scheme=="http"&&Local(url)))
            throw new DeskError("请填写 HTTPS 基础地址，不要带账号、密钥或查询参数。仅本机可用 HTTP。");
        if(!Regex.IsMatch(url.AbsolutePath,@"^/[A-Za-z0-9._~:/+%-]*$")||url.AbsolutePath.Contains("sk-",StringComparison.OrdinalIgnoreCase))
            throw new DeskError("请检查基础地址的路径，密钥请填在下方。");
        string normalized=url.AbsoluteUri.TrimEnd('/');
        if(normalized.Equals("https://api.openai.com",StringComparison.OrdinalIgnoreCase))return DefaultUrl;
        if(normalized.EndsWith("/chat/completions",StringComparison.OrdinalIgnoreCase))
            throw new DeskError("此地址用于 Chat Completions。请选择支持 Responses 的服务，填写其基础地址。");
        foreach(var endpoint in new[]{"/responses","/models"})
            if(normalized.EndsWith(endpoint,StringComparison.OrdinalIgnoreCase))return normalized[..^endpoint.Length].TrimEnd('/');
        return normalized;
    }
    internal static bool IsModel(string? id,string key)=>id!=null&&id.Length is >0 and <=160&&
        Regex.IsMatch(id,@"\A[a-zA-Z0-9_][a-zA-Z0-9/_+.:@-]*\z")&&!id.StartsWith("sk-",StringComparison.OrdinalIgnoreCase)&&
        !(key.Length>=6&&id.Contains(key,StringComparison.Ordinal));
    internal void Validate(bool needModel=true){
        BaseUrl=Address(BaseUrl);
        if(Key.Length==0&&!Local(new Uri(BaseUrl)))throw new DeskError("请填写 API 密钥。");
        if(Key.Length>4096||Key.Any(ch=>ch<'!'||ch>'~')||Key.Length>=6&&BaseUrl.Contains(Key,StringComparison.Ordinal))
            throw new DeskError("请检查密钥，基础地址里不能包含密钥。");
        if(!needModel)return;
        if(!IsModel(Model,Key))throw new DeskError("请填写服务商提供的模型 ID，或从列表中选择。");
        if(!Levels.Contains(Effort))throw new DeskError("请重新选择推理强度。");
        if(Roles.Any(r=>!Engine.JobsByRole.Contains(r.Key)||!IsModel(r.Value.Model,Key)||!Levels.Contains(r.Value.Effort)))
            throw new DeskError("请检查岗位指定的模型和推理强度。");
        Models=new[]{Model}.Concat(Roles.Values.Select(r=>r.Model)).Concat(Models)
            .Where(m=>IsModel(m,Key)).Distinct(StringComparer.Ordinal).Take(1000).ToArray();
    }
    internal void Save(){
        Validate();
        Directory.CreateDirectory(Engine.Storage);
        var temp=FileName+"-"+Guid.NewGuid().ToString("N")+".tmp";
        var bytes=JsonSerializer.SerializeToUtf8Bytes(this);
        try{
            var encrypted=ProtectedData.Protect(bytes,null,DataProtectionScope.CurrentUser);
            File.WriteAllBytes(temp,encrypted);
            File.Move(temp,FileName,true);
        }finally{
            CryptographicOperations.ZeroMemory(bytes);
            if(File.Exists(temp))File.Delete(temp);
        }
    }
    internal static ApiProfile? Load(){
        byte[] encrypted;
        try{encrypted=File.ReadAllBytes(FileName);}
        catch(FileNotFoundException){return null;}
        catch(DirectoryNotFoundException){return null;}
        var bytes=ProtectedData.Unprotect(encrypted,null,DataProtectionScope.CurrentUser);
        try{
            var profile=JsonSerializer.Deserialize<ApiProfile>(bytes)??throw new InvalidDataException();
            profile.Validate();
            return profile;
        }finally{CryptographicOperations.ZeroMemory(bytes);}
    }
    internal void Configure(ProcessStartInfo si,bool probe){
        Validate();
        var env=si.Environment;
        foreach(var name in new[]{"OPENAI_API_KEY","OPENAI_BASE_URL","CODEX_API_KEY","CODEX_ACCESS_TOKEN","CODEX_THREAD_ID","SHIBA_DESK_API_KEY"})
            env.Remove(name);
        env["CODEX_HOME"]=Directory.CreateDirectory(Combine(Engine.Storage,"api-runtime")).FullName;
        if(Local(new Uri(BaseUrl))){
            // Do not send loopback requests through a configured HTTP proxy.
            foreach(var name in new[]{"ALL_PROXY","HTTP_PROXY","HTTPS_PROXY"})env.Remove(name);
            env["NO_PROXY"]="127.0.0.1,localhost,::1,"+new Uri(BaseUrl).Host;
        }
        void Config(string setting){si.ArgumentList.Add("-c");si.ArgumentList.Add(setting);}
        Config("model_provider=\""+Provider+"\"");
        const string prefix="model_providers."+Provider+".";
        Config(prefix+"name=\"Shiba API\"");
        Config(prefix+"base_url="+JsonSerializer.Serialize(BaseUrl));
        if(Key.Length>0){
            env["SHIBA_DESK_API_KEY"]=Key;
            Config(prefix+"env_key=\"SHIBA_DESK_API_KEY\"");
        }
        Config(prefix+"wire_api=\"responses\"");
        Config(prefix+"requires_openai_auth=false");
        Config(prefix+"supports_websockets=false");
        if(probe){Config(prefix+"request_max_retries=0");Config(prefix+"stream_max_retries=0");}
        Config("analytics.enabled=false");
        Config("feedback.enabled=false");
    }
    internal static void Verify(JsonElement result,string model){
        var provider=result.S("modelProvider");
        var thread=result.Get("thread").S("modelProvider");
        if((provider==""&&thread=="")||provider!=""&&provider!=Provider||thread!=""&&thread!=Provider||result.S("model")!=model)
            throw new DeskError("CLI 未确认使用指定 API 和模型，已在发送内容前停止。");
    }
    internal static string Failure(string reason){
        if(reason.Contains("401")||reason.Contains("403")||reason.Contains("unauthorized",StringComparison.OrdinalIgnoreCase))return "鉴权失败，请检查 API 密钥和模型权限。";
        if(reason.Contains("429"))return "请求受限，请检查服务商额度或稍后重试。";
        if(reason.Contains("404")||reason.Contains("405"))return "找不到模型或 Responses 接口，请检查模型 ID 和基础地址。";
        if(reason.Contains("400")||reason.Contains("422"))return "服务商拒绝了请求，请检查模型的 Responses 和推理参数支持。";
        return "未收到有效回复，请检查地址、网络及模型是否支持 Responses 流式输出。";
    }
    internal async Task<string[]> ListModels(CancellationToken ct){
        Validate(false);
        using var client=new HttpClient(new HttpClientHandler{AllowAutoRedirect=false,UseCookies=false,UseProxy=!Local(new Uri(BaseUrl))}){MaxResponseContentBufferSize=2*1024*1024};
        if(Key!="")client.DefaultRequestHeaders.Authorization=new("Bearer",Key);
        using var resp=await client.GetAsync(BaseUrl+"/models",ct);
        if(!resp.IsSuccessStatusCode){
            int code=(int)resp.StatusCode;
            throw new DeskError(code is 401 or 403 or 429?Failure(code.ToString()):$"模型列表不可用（HTTP {code}），可以手填模型 ID。");
        }
        using var doc=JsonDocument.Parse(await resp.Content.ReadAsByteArrayAsync(ct));
        var data=doc.RootElement.Get("data");
        var items=data.ValueKind!=JsonValueKind.Array?[]:data.EnumerateArray().Select(m=>m.S("id"))
            .Where(m=>IsModel(m,Key)).Distinct(StringComparer.Ordinal).Take(1000).Order(StringComparer.OrdinalIgnoreCase).ToArray();
        if(items.Length==0)throw new DeskError("没有可选模型，请手填模型 ID。");
        return items;
    }
}
internal sealed partial class Engine {
    internal ApiProfile? SavedApi {get;private set;}
    internal bool ApiBroken {get;private set;}
    internal ApiProfile? ActiveApi=>SavedApi is {Enabled:true}?SavedApi:null;
    internal bool ReadApi(){
        SavedApi=null;ApiBroken=false;
        try{SavedApi=ApiProfile.Load();}
        catch{ApiBroken=true;return true;}
        if(ActiveApi is not ApiProfile profile)return false;
        Model=profile.Model;Effort=profile.Effort;RoleModels=new(profile.Roles);
        Catalog=profile.Models.Select(m=>new ModelInfo(m,ApiProfile.DefaultEffort,ApiProfile.Levels,m==Model)).ToList();
        Plan=AccountPlan.Unknown;LoginKind="custom-api";AutoRoute=false;
        return true;
    }
    internal async Task TestConnection(ApiProfile profile,CancellationToken ct){
        profile.Validate();
        var exe=codex??(await FindClients()).FirstOrDefault()?.Exe;
        if(exe==null)throw new DeskError("未找到 Codex CLI，请先安装 Codex。");
        ct.ThrowIfCancellationRequested();
        using var rpc=new Rpc(exe,Empty,true,api:profile,probe:true);
        bool replied=false;
        var done=new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        rpc.Lost+=_=>done.TrySetException(new DeskError("CLI 连接已关闭，请检查 CLI 版本。"));
        rpc.Notice+=(method,p)=>{
            if(method=="item/completed"&&p.Get("item").S("type")=="agentMessage"&&!string.IsNullOrWhiteSpace(p.Get("item").S("text")))replied=true;
            if(method=="turn/completed"){
                var turn=p.Get("turn");
                if(turn.S("status")=="completed"&&replied)done.TrySetResult(true);
                else done.TrySetException(new DeskError(ApiProfile.Failure(turn.Get("error").S("message"))));
            }
        };
        await rpc.Init(ct,true);
        var res=await rpc.Ask("thread/start",new{cwd=Empty,ephemeral=true,model=profile.Model,modelProvider=ApiProfile.Provider,
            approvalPolicy="never",sandbox="read-only",isolatedDynamicTools=true,environments=Array.Empty<object>(),dynamicTools=Array.Empty<object>(),
            baseInstructions="Connection test.",developerInstructions="Reply OK."},ct);
        ApiProfile.Verify(res,profile.Model);
        var id=res.Get("thread").S("id");
        if(id==""||res.Get("isolatedDynamicTools").ValueKind!=JsonValueKind.True||
           res.Get("sandbox").S("type")!="readOnly"||res.Get("sandbox").Get("networkAccess").ValueKind!=JsonValueKind.False||
           res.Get("instructionSources").ValueKind!=JsonValueKind.Array||res.Get("instructionSources").GetArrayLength()!=0)
            throw new DeskError("当前 CLI 未确认隔离测试，已停止。");
        await rpc.Ask("turn/start",new{threadId=id,input=Input("Reply OK."),model=profile.Model,effort=ApiProfile.WireEffort(profile.Effort)},ct);
        await done.Task.WaitAsync(ct);
    }
}
