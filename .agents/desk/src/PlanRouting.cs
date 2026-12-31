namespace Shiba;

// Policy for the workbench alone. No account identifiers or credentials are retained.
internal sealed record AccountPlan(string Kind,int? Used,bool? Allowed){
    internal static readonly AccountPlan Unknown=new("",null,null);
    public bool Plus=>Kind=="plus";
    public bool Pro=>Kind is "pro" or "promax" or "prolite";
    public bool Supported=>Plus||Pro;
    public bool Reserve=>Used>=80;
    public string Label=>Kind switch{"plus"=>"Plus","pro"=>"Pro","promax"=>"Pro Max","prolite"=>"Pro Lite",_=>"手动配置"};
    public static AccountPlan Parse(JsonElement account,JsonElement response){
        if(account.S("type")!="chatgpt")return Unknown;
        var kind=account.S("planType");
        var rate=response.Get("rateLimitsByLimitId").Get("codex");
        if(rate.ValueKind!=JsonValueKind.Object)rate=response.Get("rateLimits");
        if(rate.S("limitId") is not ("" or "codex"))rate=default;
        var other=rate.S("planType");
        if(other!=""&&other!="unknown"&&other!=kind)return Unknown;
        int? used=null;
        foreach(var key in new[]{"primary","secondary"}){
            var n=rate.Get(key).Get("usedPercent");
            if(n.ValueKind==JsonValueKind.Number&&n.TryGetInt32(out var percent)&&percent is >=0 and <=100)
                used=Math.Max(used??0,percent);
        }
        bool? allowed=response.Get("ordinaryUsageAllowed").ValueKind switch{
            JsonValueKind.True=>true,JsonValueKind.False=>false,_=>null};
        return new(kind,used,allowed);
    }
}
internal sealed record Assignment(string Model,string Effort);
internal sealed partial class Engine {
    internal static readonly string[] JobsByRole=["调度","整理","制页","分段","汉化","初译","嵌字","原文校对","版面校对","收尾"];
    internal AccountPlan Plan=AccountPlan.Unknown;
    internal bool AutoRoute;
    internal Action? OnPlan;
    internal const string Terra="gpt-6.1-terra", Astra="gpt-6.3-astra";
    internal static Assignment Recommend(AccountPlan plan,string role,IEnumerable<ModelInfo> catalog){
        if(!plan.Supported)throw new DeskError("未识别适用的订阅套餐，请使用手动配置。");
        if(!JobsByRole.Contains(role))throw new DeskError("未知岗位。");
        if(plan.Allowed==false||plan.Used==100)throw new DeskError("套餐可用额度不足，自动分配已暂停。请刷新额度后继续。");
        var critical=role is "汉化" or "原文校对";
        var best=plan.Pro&&!plan.Reserve&&plan.Used.HasValue&&(critical||role=="嵌字")?Astra:Terra;
        var effort=role=="调度"?"low":plan.Reserve?"medium":critical?"high":plan.Plus||!plan.Used.HasValue?"medium":"high";
        // Fallbacks can only reduce effort and cost. Manual mode is always available.
        foreach(var id in best==Astra?new[]{Astra,Terra}:new[]{Terra}){
            var row=catalog.FirstOrDefault(x=>x.Id==id);
            if(row==null)continue;
            if(id==Astra&&role=="嵌字"&&row.Levels.Contains("xhigh"))return new(id,"xhigh");
            string[] order=effort switch{"low"=>["low"],"medium"=>["medium","low"],_=>["high","medium","low"]};
            foreach(var level in order)if(row.Levels.Contains(level))return new(id,level);
        }
        throw new DeskError("当前 CLI 缺少推荐模型或推理档位。自动分配已暂停，可切换为手动配置。");
    }
    async Task UpdatePlan(Rpc rpc,JsonElement account,CancellationToken ct){
        JsonElement rates=default;
        if(account.S("type")=="chatgpt"){
            using var wait=CancellationTokenSource.CreateLinkedTokenSource(ct);
            wait.CancelAfter(TimeSpan.FromSeconds(5));
            try{rates=await rpc.Ask("account/rateLimits/read",new{},wait.Token);}
            catch(DeskError){}
            catch(OperationCanceledException) when(!ct.IsCancellationRequested){}
        }
        ct.ThrowIfCancellationRequested();
        Plan=AccountPlan.Parse(account,rates);
        OnPlan?.Invoke();
    }
    internal Dictionary<string,Assignment> RoleModels=new();
    internal void LoadRoles(JsonElement obj){
        RoleModels.Clear();
        if(obj.ValueKind!=JsonValueKind.Object)return;
        foreach(var role in JobsByRole){
            var entry=obj.Get(role);
            var model=entry.S("Model");var effort=entry.S("Effort");
            if(model.Length is >0 and <=160&&effort.Length is >0 and <=40)
                RoleModels[role]=new(model,effort);
        }
    }
    internal static string RoleLabel(string role)=>role switch{
        "调度"=>"基座调度","整理"=>"人物整理","制页"=>"日文制图","分段"=>"分段插页","收尾"=>"合稿收尾","汉化"=>"汉化主编",_=>role
    };
    internal bool Available(Assignment pick)=>Catalog.Any(m=>m.Id==pick.Model&&m.Levels.Contains(pick.Effort));
    internal Assignment DefaultFor(string role)=>AutoRoute?Recommend(Plan,role,Catalog):
        new(Model??"未选择",Effort??"");
    internal async Task<(string Model,string Effort,bool Auto,string Source)> ForSession(Rpc rpc,string role,CancellationToken ct){
        if(!JobsByRole.Contains(role))throw new DeskError("未知岗位。");
        // Take one snapshot. Saving settings during a turn must not change this session.
        if(ApiBroken)throw new DeskError("API 配置无法读取，请先打开 API 设置。");
        bool auto=AutoRoute&&ActiveApi==null;
        var manual=Model;var strength=Effort;
        var custom=RoleModels.GetValueOrDefault(role);
        var before=Plan.Kind;
        await rpc.Init(ct,true);
        if(auto){
            var acc=await rpc.Ask("account/read",new{refreshToken=false},ct);
            await UpdatePlan(rpc,acc.Get("account"),ct);
            if(before!=Plan.Kind)throw new DeskError("登录套餐已变化，请重新检测 CLI 后确认分配方案。");
            if(Plan.Allowed==false||Plan.Used==100)throw new DeskError("套餐可用额度不足，请刷新额度后继续。");
        }
        if(custom!=null){
            if(!Available(custom))throw new DeskError(RoleLabel(role)+"指定的 "+custom.Model+" / "+custom.Effort+" 当前不可用。请打开左侧「高级设置」重新选择或改为跟随默认。");
            return (custom.Model,custom.Effort,auto,"岗位指定");
        }
        if(!auto){
            if(string.IsNullOrEmpty(manual)||string.IsNullOrEmpty(strength))throw new DeskError("请先选择模型和推理强度。");
            return (manual,strength,false,ActiveApi==null?"手动":"自定义 API");
        }
        var pick=Recommend(Plan,role,Catalog);
        return (pick.Model,pick.Effort,true,Plan.Label+" 自动");
    }
}
