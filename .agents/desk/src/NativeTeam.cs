using System.Text.RegularExpressions;
namespace Shiba;

internal sealed partial class Rpc {
    internal Engine.NativeTeam? Team;
    async Task NativeInput(JsonElement id,JsonElement p){
        try{
            var answers=await Team!.Input(p);
            if(!closed)Send(new{id,result=new{answers}});
        }catch{
            try{if(!closed)Send(new{id,error=new{code=-32603,message="Question was not answered. Ask the user in chat."}});}catch{}
        }
    }
}

internal sealed partial class Engine {
    string? incompatibleCli;
    bool UseNative(Job j)=>NativeTeam.Enabled(j,ActiveApi)&&
        (incompatibleCli==null||!string.Equals(incompatibleCli,codex,StringComparison.OrdinalIgnoreCase));

    // CLI owns child creation, context, waiting and follow-ups. The desktop only
    // subscribes to the threads the CLI actually created, and supplies book tools.
    internal sealed class NativeTeam(Engine engine,Job job,Rpc cli,CancellationToken ct) {
        readonly Dictionary<string,string> members=new(StringComparer.Ordinal);
        readonly Dictionary<string,string> requested=new(StringComparer.Ordinal);
        readonly string runtime=engine.SelectedCli?.Caption??"";
        // The user may press Save while a child is still wrapping up. A receipt
        // is eligible only for this turn, and only for the same local proof bytes.
        readonly Dictionary<string,string> earlyReceipts=new(StringComparer.Ordinal);
        internal void StartTurn()=>earlyReceipts.Clear();
        internal Action? CheckProgress;
        Job Current=>job.ModelLed?engine.owner??job:job;
        internal bool RememberReceipt(string id,string page){
            if(!Regex.IsMatch(id,"^[a-f0-9]{64}$"))return false;
            earlyReceipts[id]=GetFileName(page);
            return true;
        }
        internal bool TakeReceipt(string question){
            if(earlyReceipts.Count==0)return false;
            try{
                var ids=JsonSerializer.Deserialize<string[]>(File.ReadAllBytes(WaitMarker(Current)))??[];
                if(ids.Length!=1||ids[0]==null||!earlyReceipts.TryGetValue(ids[0],out var file))return false;
                var text=Uri.UnescapeDataString(question);
                if(!Regex.IsMatch(text,@"(?<![\w.-])"+Regex.Escape(file)+@"(?![\w.-])",RegexOptions.IgnoreCase))return false;
                return earlyReceipts.Remove(ids[0]);
            }catch(Exception ex) when(ex is IOException or JsonException or UnauthorizedAccessException or UriFormatException){
                return false;
            }
        }
        static string[] Questions(JsonElement message){
            var rows=message.Get("questions");
            if(rows.ValueKind!=JsonValueKind.Array)return [];
            return rows.EnumerateArray().Select(q=>{
                string title=q.S("title").Trim();
                if(title=="")title=q.S("question").Trim();
                var opts=q.Get("options");
                if(opts.ValueKind==JsonValueKind.Array){
                    var labels=opts.EnumerateArray().Select(x=>x.ValueKind==JsonValueKind.String?x.GetString():x.S("label")).Where(x=>!string.IsNullOrWhiteSpace(x)).ToArray();
                    if(labels.Length!=0)title+="\n"+string.Join("　/　",labels);
                }
                return title.Trim();
            }).ToArray();
        }
        internal static string Message(JsonElement item){
            var text=item.S("text").Trim();
            var missing=Questions(item).Where(q=>q!=""&&!q.Split('\n').SelectMany(s=>s.Split("　/　")).All(s=>text.Contains(s,StringComparison.Ordinal)));
            return string.Join("\n",new[]{text}.Concat(missing)).Trim();
        }
        internal async Task<Dictionary<string,object>> Input(JsonElement data){
            CheckProgress?.Invoke();
            var job=Current;
            var answers=new Dictionary<string,object>();
            var rows=Questions(data);
            if(rows.Length==0||data.Get("questions").EnumerateArray().Any(q=>q.Get("isSecret").ValueKind==JsonValueKind.True))
                throw new DeskError("请勿在工作动态中输入凭据。");
            if(data.Get("isBlocking").ValueKind!=JsonValueKind.True){
                engine.Activity?.Invoke(job,"Codex",string.Join("\n",rows));
                return answers;
            }
            if(engine.WaitingFor(job))throw new DeskError("正在等待用户答复。");
            var turnId=engine.turn;
            try{
                for(int i=0;i<rows.Length;i++){
                    bool html=Regex.IsMatch(rows[i],@"(?i)\.html?\b")&&
                              await engine.WaitForProof(job,DateTimeOffset.UtcNow,rows[i]);
                    var text=await engine.Park(job,rows[i],html,ct,question:true);
                    answers[data.Get("questions")[i].S("id")]=new{answers=new[]{text}};
                }
            }finally{if(!ct.IsCancellationRequested&&engine.owner==job)engine.turn=turnId;}
            return answers;
        }

        // Report only the file references actually present in a CLI handoff.
        // Do not copy source, dialogue or the full prompt into another thread.
        internal static string Handoff(JsonElement item){
            var phase=item.S("tool") switch{"spawnAgent"=>"新任务","followupTask"=>"原会话续做","sendMessage" or "sendInput"=>"补充任务",_=>""};
            if(phase==""||item.S("status")=="failed")return "";
            var prompt=item.S("prompt").Replace('\\','/');
            if(prompt=="")return "";
            var refs=Regex.Matches(prompt,@"(?:译稿|用户反馈|回稿|工作台校样|工程)/[\w./()（）\-]{1,128}\.(?:json|md|html)\b|(?:第\s*)?\d{1,3}(?:\s*[-–~至]\s*\d{1,3})?\s*页|原稿/\d{3}\.(?:jpg|png|webp|jpeg)\b",RegexOptions.IgnoreCase)
                .Select(m=>m.Value).Distinct().Take(7).ToList();
            if(prompt.Contains("返修")||prompt.Contains("批注"))refs.Add("含返修说明");
            return refs.Count==0?"":phase+" · "+string.Join("　",refs);
        }
        static readonly Dictionary<string,string> roles=new(StringComparer.Ordinal){
            ["draft"]="初译",["letter"]="嵌字",["source"]="原文校对",["layout"]="版面校对"
        };
        static readonly Dictionary<string,string> workflowRoles=new(roles,StringComparer.Ordinal){
            ["cast"]="整理",["design"]="制页",["split"]="分段",["chief"]="汉化",["bind"]="收尾"
        };
        public static bool Enabled(Job job,ApiProfile? provider)=>
            job.DeskTools&&job.NativeCli&&provider==null&&(job.ModelLed||job.Phase=="LOCALIZE"&&Rpc.TestFile==null);

        string Instructions(){
            string Pick(string role){
                var pick=engine.RoleModels.GetValueOrDefault(role)??engine.DefaultFor(role);
                if(!engine.Available(pick)){
                    if(job.ModelLed)return requested[role]="跟随当前模型";
                    throw new DeskError(role+" 的模型或强度不可用，请在高级设置核对。");
                }
                requested[role]=$"{pick.Model} · {pick.Effort}";
                return $"{pick.Model} {pick.Effort}";
            }
            if(!job.ModelLed)
                return "按本书设置用原生 spawn_agent。以下依次是岗位、task_name 前缀、model、reasoning_effort。子岗 fork_turns=none，交接按 流程/SKILL.md。\n"+
                    string.Join("\n",roles.Select(p=>$"{p.Value} {p.Key}_* {Pick(p.Value)}"));
            // A fresh chief needn't inherit the dispatcher's conversation or reconstruct
            // the user's model preferences. Forward only the applicable compact line.
            string Group(bool workers)=>string.Join("；",workflowRoles.Where(p=>roles.ContainsKey(p.Key)==workers)
                .GroupBy(p=>Pick(p.Value)).Select(g=>string.Join("、",g.Select(p=>$"{p.Value} {p.Key}_*"))+" 用 "+g.Key));
            return "基座派工（岗位 task_name 前缀，用 model reasoning_effort） "+Group(false)+"\n"+
                "本稿协作（原生 spawn_agent，fork_turns=none，按需选用，岗位 task_name 前缀及 model reasoning_effort） "+Group(true)+
                "。连续页段一人翻嵌用嵌字设置，兼审按主要任务选岗。";
        }

        public async Task Configure(Dictionary<string,object?> settings,string rules,string? effort){
            var root=job.ModelLed?job.Dir:job.Workspace;
            var snapshot=(await cli.Ask("config/read",new{cwd=root,excludeOrigins=true},ct)).Get("config");
            var servers=snapshot.Get("mcp_servers");
            var off=new Dictionary<string,object>();
            if(servers.ValueKind==JsonValueKind.Object)
                foreach(var server in servers.EnumerateObject())off[server.Name]=new{enabled=false};
            // Keep user settings intact. Use a per-thread profile and keep manuscript
            // and review receipts read-only for shell commands, including child turns.
            var filesystem=new Dictionary<string,object>{
                // Legacy Windows sandboxes require root read, just like the CLI's
                // workspace-write profile. Role and read boundaries are instructions.
                [":root"]="read",
                [":workspace_roots"]=new Dictionary<string,string>{
                    ["."]="write",["原稿"]="read",["流程"]="read",["校对台账"]="read",["用户反馈"]="read"
                }
            };
            settings.Remove("sandbox");
            settings.Remove("environments");
            settings["permissions"]="shiba_book";
            settings["runtimeWorkspaceRoots"]=new[]{root};
            settings["isolatedDynamicTools"]=false;
            settings["selectedCapabilityRoots"]=Array.Empty<object>();
            settings["useSearchMcp"]=false;
            settings["dynamicTools"]=job.ModelLed?Array.Empty<object>():ToolSet("汉化",job.StudySheets,modern:true,native:true);
            // Keep the CLI's own base instructions, tool-use policy and context management.
            settings.Remove("baseInstructions");
            settings["developerInstructions"]=rules+"\n"+Instructions();
            if(job.ModelLed){
                // No desktop dispatch, validation or dynamic workspace protocol on the CLI route.
                // The native parent delegates the work and calls local tools on its own terms.
                settings["config"]=new{
                    model_reasoning_effort=effort,web_search="disabled",default_permissions="shiba_book",
                    permissions=new{shiba_book=new{filesystem,network=new{enabled=false}}},
                    agents=new{max_depth=2},mcp_servers=off,
                    features=new{multi_agent_v2=true,shell_tool=true,view_image=true,memories=false,skip_host_skill_discovery=true}
                };
                return;
            }
            settings["config"]=new{
                model_reasoning_effort=effort,web_search="disabled",default_permissions="shiba_book",
                permissions=new{shiba_book=new{filesystem,network=new{enabled=false}}},
                mcp_servers=off,
                features=new{multi_agent_v2=true,multi_agent_v2_dynamic_tools=true,shell_tool=true,view_image=true,
                    apps=false,plugins=false,hooks=false,memories=false,computer_use=false,image_generation=false,
                    goals=false,skip_host_skill_discovery=true}
            };
        }

        public async Task Verify(JsonElement response){
            var id=response.Get("thread").S("id");
            var roots=response.Get("runtimeWorkspaceRoots");
            if(response.Get("activePermissionProfile").S("id")!="shiba_book"||
               roots.ValueKind!=JsonValueKind.Array||roots.GetArrayLength()!=1||
               !string.Equals(roots[0].GetString(),job.ModelLed?job.Dir:job.Workspace,StringComparison.OrdinalIgnoreCase)||
               response.Get("sandbox").S("type")!="workspaceWrite")
                throw new DeskError("CLI 未确认本书工作区，尚未发送任务。请检查本机 CLI 权限配置。");
            if(job.ModelLed){cli.Notice+=Observe;return;}
            var states=(await cli.Ask("experimentalFeature/list",new{threadId=id,compact=true,
                names=new[]{"multi_agent_v2","multi_agent_v2_dynamic_tools"}},ct)).Get("states");
            if(states.ValueKind!=JsonValueKind.Array||states.GetArrayLength()!=2||
                states.EnumerateArray().Any(s=>s.ValueKind!=JsonValueKind.Array||s.GetArrayLength()<3||s[2].ValueKind!=JsonValueKind.True))
                throw new DeskError("本机 CLI 不支持向原生子岗传递工作台工具。","NATIVE_UNAVAILABLE");
            var servers=await cli.Ask("mcpServerStatus/list",new{threadId=id,limit=100},ct);
            if(servers.Get("data").ValueKind!=JsonValueKind.Array||servers.S("nextCursor")!=""||
                servers.Get("data").EnumerateArray().Any(x=>x.S("runtimeStatus")!="disabled"))
                throw new DeskError("本书会话仍有外部连接工具，未发送任务。");
            cli.Notice+=Observe;
        }

        void Observe(string method,JsonElement data){
            if(ct.IsCancellationRequested)return;
            var item=data.Get("item");
            if(method=="item/completed"&&item.S("type")=="collabAgentToolCall"){
                var handoff=Handoff(item);
                if(handoff!="")engine.Activity?.Invoke(Current,"交接",handoff);
            }
            if(method!="item/started")return;
            if(item.S("type")!="subAgentActivity"||item.S("kind")!="started")return;
            var id=item.S("agentThreadId");
            if(id==""||members.ContainsKey(id))return;
            var name=item.S("agentPath").Split('/').Last();
            var role=(job.ModelLed?workflowRoles:roles).GetValueOrDefault(name.Split('_')[0])??(job.ModelLed?"协作岗":"初译");
            var label=UsageBook.Reported(item);
            var origin=Current;
            var path=item.S("agentPath").Split('/');
            string part=path.Contains("chief_1")?"对象一":path.Contains("chief_2")?"对象二":"";
            if(job.ModelLed){
                var node=role switch{
                    "整理"=>"READ","制页"=>"DESIGN","分段"=>"SPLIT","收尾"=>"MERGE",
                    "汉化" or "初译" or "嵌字" or "原文校对" or "版面校对"=>"LOCALIZE",_=>origin.Phase};
                origin=origin with{Phase=node,Part=node=="LOCALIZE"?(part!=""?part:origin.Part):""};
            }
            var speaker=job.ModelLed?"Codex · "+RoleLabel(role)+(part==""?"":" · "+part):role;
            var lane=cli.NewThread();
            lane.Bind(id);
            members.Add(id,role);
            engine.Activity?.Invoke(origin,"派工",role+" · CLI 原生 · "+name+" · "+label);
            UsageBook.Watch(lane,origin,id,role,label,total=>engine.UsageTick?.Invoke(Current,total),
                job.ModelLed?requested.GetValueOrDefault(role,""):"",job.ModelLed?runtime:"");
            if(job.ModelLed)lane.Notice+=Observe;
            else engine.BindWorkspace(lane,id,job,role,[],ct,false,true);
            string lastReport="";
            lane.Notice+=(m,p)=>{
                if(ct.IsCancellationRequested)return;
                var entry=p.Get("item");
                if(m=="turn/completed"||m=="item/completed"&&entry.S("type")=="commandExecution")CheckProgress?.Invoke();
                var job=origin;
                if(m=="turn/started"&&laneHasTurn.Contains(id))
                    engine.Activity?.Invoke(job,"派工",role+" · 续接原会话 · "+name);
                if(m=="turn/started"){laneHasTurn.Add(id);lastReport="";}
                if(m=="item/completed"&&entry.S("type")=="agentMessage"){
                    lastReport=Message(entry);
                    engine.ModelReply(lane,job,speaker,lastReport);
                }
                if(m=="item/started"&&entry.S("type") is "commandExecution" or "fileChange" or "imageView")
                    engine.Activity?.Invoke(job,"工具",role+" · "+(entry.S("type") switch{"imageView"=>"查看图像","fileChange"=>"写入工作文件",_=>"执行本地命令"}));
                if(m=="turn/completed"){
                    if(job.ModelLed){
                        if(p.Get("turn").S("status")=="failed")
                            engine.Activity?.Invoke(job,"工具提示",role+" · "+lane.ErrorText(p.Get("turn").Get("error").S("message")));
                        else if(WorkerRoles.Contains(role))engine.Activity?.Invoke(job,"交接文件",role);
                        return;
                    }
                    if(p.Get("turn").S("status")=="completed")engine.WorkerReport(job,role,lastReport,false);
                    else{
                        cli.WorkerFailed=true;
                        engine.Activity?.Invoke(job,"工具提示",role+" · 交主编处理　"+lane.ErrorText(p.Get("turn").Get("error").S("message")));
                    }
                }
            };
        }
        readonly HashSet<string> laneHasTurn=new(StringComparer.Ordinal);
    }
}
