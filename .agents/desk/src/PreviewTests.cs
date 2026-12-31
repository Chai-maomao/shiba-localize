using System.Windows.Documents;
namespace Shiba;
internal sealed partial class Engine {
    internal void SelectedTestClient()=>SelectedCli=new CliLocation("mock-only.exe",true).WithVersion("codex-cli 0.0.1-alpha.2\n");
    internal Task LoadFixture()=>Discover("mock-only.exe",CancellationToken.None);
}
internal partial class Desk{
    static void CheckLimitHighlights(StartChoice dialog,bool api){
        static IEnumerable<Run> Runs(DependencyObject node){
            if(node is TextBlock text)return text.Inlines.OfType<Run>();
            return LogicalTreeHelper.GetChildren(node).OfType<DependencyObject>().SelectMany(Runs);
        }
        var red=Runs((DependencyObject)dialog.Details.Content).Where(r=>
            r.Foreground is SolidColorBrush {Color:{R:>150,G:<90,B:<90}}).Select(r=>r.Text).ToArray();
        string[] required=["局限","可能无法恢复","点「发送」后才开工","需回 App",
            api?"服务商计费":"消耗更多 tokens",api?"以服务商上报为准":"无法在 App 侧栏"];
        if(required.Any(term=>!red.Any(s=>s.Contains(term)))||red.Any(s=>s.Contains("尚未创建任务")||s.Contains("工作台有哪些")))
            throw new Exception("start dialog should highlight only the limitations");
    }
    Task AnswerProduction(Action<StartChoice> answer){
        // Run inside the modal dispatcher, after layout and before any real work.
        if(!preview||Engine.TestStorage==null)throw new Exception("mock only");
        return Dispatcher.InvokeAsync(()=>{
            var dialog=OwnedWindows.OfType<StartChoice>().Single();
            try{
                CheckLimitHighlights(dialog,engine.ActiveApi!=null);
                if(dialog.Target!=ProductionTarget.Cancel||!dialog.Back.IsCancel||
                   dialog.DeskButton.IsDefault||dialog.AppButton.IsDefault||
                   dialog.Back.Content.ToString()!="退出"||dialog.AppButton.Content.ToString()!="交给 Codex APP"||
                   dialog.DeskButton.Content.ToString()!="在工作台中继续")throw new Exception("unsafe start defaults");
                answer(dialog);
            }finally{if(dialog.IsVisible)dialog.Close();}
        },DispatcherPriority.ApplicationIdle).Task;
    }
    static void PressChoice(Button button)=>button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
    internal async Task TestAppHandoff(string example){
        if(!preview||Engine.TestStorage==null)throw new Exception("mock only");
        current=null;source=example;mode="full";translateCover=true;translateSfx=false;
        Draw();Screenshot(Combine(engine.Root,"app-entry.png"));
        int CountJobs()=>Directory.Exists(engine.Jobs)?Directory.GetDirectories(engine.Jobs).Length:0;
        var before=CountJobs();
        var exit=AnswerProduction(dialog=>{
            Screenshot(Combine(engine.Root,"start-choice.png"),(FrameworkElement)dialog.Content);
            PressChoice(dialog.Back);
        });
        PressChoice(start!);await exit;
        var close=AnswerProduction(dialog=>{
            dialog.Width=488;dialog.MaxHeight=375;dialog.UpdateLayout();
            Screenshot(Combine(engine.Root,"start-small.png"),(FrameworkElement)dialog.Content);
            if(dialog.Details.ScrollableHeight<=0||dialog.DeskButton.ActualHeight<38||
               dialog.DeskButton.TranslatePoint(new Point(0,dialog.DeskButton.ActualHeight),(FrameworkElement)dialog.Content).Y>
               ((FrameworkElement)dialog.Content).ActualHeight)throw new Exception("clipped start options");
            dialog.Close();
        });
        await ChooseProduction();await close;
        if(current!=null||busy||source!=example||mode!="full"||!translateCover||translateSfx||CountJobs()!=before)
            throw new Exception("cancel must keep input without registration");
        var app=AnswerProduction(dialog=>PressChoice(dialog.AppButton));
        await ChooseProduction();await app;
        if(CountJobs()!=before+1)throw new Exception("app registered more than once");
        if(current is not {AppBase:true,Phase:"SCOPE",DeskTools:false,ModelLed:true,TranslateCover:true,TranslateSfx:false} j||
           busy||running!=null||File.Exists(Combine(j.Dir,".desk-usage.json"))||Directory.Exists(Combine(j.Dir,"A"))||
           BridgeAction(j)!=null||compose!=null)throw new Exception("desktop handoff registration "+error);
        var root=Combine(engine.Root,"项目 & 书 # + %");
        var link=AppHandoff.Link(root,j)??throw new Exception("missing draft link");
        var args=link.Query.TrimStart('?').Split('&').Select(part=>part.Split('=',2))
            .ToDictionary(x=>x[0],x=>Uri.UnescapeDataString(x[1]));
        if(link.Scheme!="codex"||link.Host!="new"||args.Count!=2||args["path"]!=root||
           args["prompt"].Contains(GetFileName(example))||!args["prompt"].Contains("app .cast-jobs/"+j.Id+" --next")||
           args["prompt"].Contains("--source")||link.Fragment!="")throw new Exception("draft link encoding or privacy");
        Screenshot(Combine(engine.Root,"app-pending.png"));
        const string id="12345678-0000-4000-8000-123456789abc";
        void Report(string phase,string thread){
            File.WriteAllText(Combine(j.Dir,"status.json"),JsonSerializer.Serialize(new{
                phase,mode="full",version=0,entrypoint="codex",desk_app=true,app_thread=thread,
                translate_cover=true,translate_sfx=false,model_led=true,split_editors=true}));
            RefreshAppJob();
        }
        using(var writer=new FileStream(Combine(j.Dir,"status.json"),FileMode.Open,FileAccess.Write,FileShare.ReadWrite|FileShare.Delete))
            if(Job.Read(j.Dir)!=j)throw new Exception("status reader blocks replacement");
        Report("READ","codex://new?prompt=other");
        if(current?.Phase!="READ"||AppHandoff.Link(root,current)!=null)throw new Exception("app should not spawn replacement");
        Directory.CreateDirectory(Combine(j.Dir,"A"));
        File.WriteAllText(j.Markdown,"模拟稿");
        Report("REVIEW",id);
        if(current?.Phase!="REVIEW"||AppHandoff.Link(root,Job.Read(j.Dir))?.AbsoluteUri!="codex://threads/"+id||
           compose!=null||BridgeAction(current)!=null||!TaskArtifacts(current).Any(f=>f.File==j.Markdown))
            throw new Exception("return link or file access");
        Screenshot(Combine(engine.Root,"app-review.png"));
        await ProcessJob(current,"approve");
        if(Job.Read(j.Dir).Phase!="REVIEW")throw new Exception("app approval ran in CLI");
        current=null;source=example;mode="localize";translateCover=true;translateSfx=false;Draw();
        var local=AnswerProduction(dialog=>PressChoice(dialog.DeskButton));
        var work=ChooseProduction();await local;
        using(var timeout=new CancellationTokenSource(35000)){
            while(!work.IsCompleted&&(running==null||!engine.WaitingFor(running)))await Task.Delay(40,timeout.Token);
            if(running==null||running.AppBase||!engine.Wake(running,"模拟继续"))throw new Exception("desktop choice missed CLI");
            await work.WaitAsync(timeout.Token);
        }
        if(current is not {AppBase:false,Phase:"DONE",TranslateCover:true,TranslateSfx:false}||
           CountJobs()!=before+2||busy)throw new Exception("desktop start choice");
        mode="full";
        current=null;source="";translateCover=false;translateSfx=true;Draw();
    }
    public async Task TestMessageLinks(string root){
        if(!preview||Engine.TestStorage==null)throw new Exception("mock only");
        var dir=Combine(root,"link-fixture",Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        File.WriteAllText(Combine(dir,"status.json"),JsonSerializer.Serialize(new{
            phase="LOCALIZE",mode="full",version=1,active_part="对象一",remaining=new[]{"对象一","对象二"},
            model_led=true,split_editors=true,desk_tools=true
        }));
        var j=Job.Read(dir);
        var other=j with{Part="对象二"};
        string CopyProof(Job owner){
            var folder=Directory.CreateDirectory(Combine(owner.Workspace,"工作台校样")).FullName;
            var page=Combine(folder,"选字 (2).html");
            File.Copy(Combine(root,"sample","fonts.html"),page);
            return page;
        }
        var first=CopyProof(j);
        var second=CopyProof(other);
        var msg="**对象二 · 请确认选字**\n\n[打开对象二选字校样]("+second.Replace('\\','/')+")\n\n请选好后提交回执。";
        if(MessageText(j,msg) is not RichTextBox view||!view.IsDocumentEnabled||
            view.Document.Blocks.FirstBlock is not Paragraph block||
            block.Inlines.OfType<Hyperlink>().Single().ToolTip as string!=second||
            !block.Inlines.OfType<Bold>().Any()||FolderLinks(j,msg,false)!=null)
            throw new Exception("missing inline proof link");
        if(MessageTarget(j,"工作台校样/选字%20(2).html")?.file!=first||
           MessageTarget(j,new Uri(second).AbsoluteUri)?.file!=second||
           !j.CanReturnProof(second)||(j with{ModelLed=false}).CanReturnProof(second))
            throw new Exception("proof path or recipient");
        File.WriteAllText(Combine(j.Workspace,"run.cmd"),"");
        foreach(var invalid in new[]{Combine(root,"fixture.md"),"run.cmd","../run.cmd","https://example.invalid/a.html",
                    @"\\invalid\share\file.md","工作台校样/%2e%2e/run.cmd","missing.html"})
            if(MessageTarget(j,invalid)!=null)throw new Exception("unexpected link "+invalid);
        var demo=new Window{ShowInTaskbar=false,WindowStartupLocation=WindowStartupLocation.Manual,
            Left=-2800,Top=-2400,Width=480,Height=220,Content=Stack(view),Background=Brushes.White};
        demo.Show();
        try{await Task.Delay(100);CapturePrompt(demo,"inline-link.png");}finally{demo.Close();}
        if(!await engine.WaitForProof(j,DateTimeOffset.UtcNow,msg))throw new Exception("link not registered");
        var receipt=Combine(root,"sample","fonts.json");
        if(await engine.Receive(j,first,receipt)!="other")throw new Exception("same-name proof crossed parts");
        var reader=MakeReader(j,second);
        reader.WindowStartupLocation=WindowStartupLocation.Manual;reader.Left=-2900;reader.Top=-2900;reader.ShowInTaskbar=false;
        reader.TestExports=Combine(root,"test-link-exports");
        reader.Report=(_,result)=>"test-status-"+result;
        reader.Show();
        try{
            await reader.LoadPage();
            await reader.TestClick("save","let f=document.getElementById('font-A');f.value='Test';f.dispatchEvent(new Event('input'));","test-status-waiting");
        }finally{reader.Close();}
        if(Directory.Exists(Combine(j.Workspace,"用户反馈"))||
            Directory.GetFiles(Combine(other.Workspace,"用户反馈"),"*.json").Length!=1)
            throw new Exception("wrong receipt destination");
    }
    void TestAdvancedRoles(string root){
        if(!preview||Engine.TestStorage==null)throw new Exception("mock only");
        var box=new RoleSettings(this,engine){ShowInTaskbar=false,WindowStartupLocation=WindowStartupLocation.Manual,Left=-2200,Top=-2100};
        box.Show();
        if(box.Rows.Count!=Engine.JobsByRole.Length||box.Picks.Count>0)throw new Exception("initial roles");
        foreach(var pair in box.Rows.Values){
            pair.Model.SelectedItem=Engine.Astra;pair.Effort.SelectedItem="high";
        }
        if(box.Picks.Count!=Engine.JobsByRole.Length||!box.Apply.IsEnabled)throw new Exception("cannot customize all roles");
        box.Reset.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        if(box.Picks.Count!=0||box.Reset.IsEnabled)throw new Exception("reset all");
        box.Rows["整理"].Model.SelectedItem=Engine.Astra;box.Rows["整理"].Effort.SelectedItem="high";
        box.Rows["版面校对"].Model.SelectedItem=Engine.Astra;box.Rows["版面校对"].Effort.SelectedItem="low";
        CapturePrompt(box,"advanced.png");
        if(box.Picks.Count!=2||engine.RoleModels.Count!=0)throw new Exception("settings mutated before save");
        var desired=box.Picks;
        box.Close();
        engine.RoleModels=desired;
        SyncRouting(false);
        if(!Remember())throw new Exception("settings save");
        using(var prefs=JsonDocument.Parse(File.ReadAllBytes(Prefs))){
            engine.LoadRoles(prefs.RootElement.Get("roles"));
            if(engine.RoleModels.Count!=2||engine.RoleModels["整理"]!=new Assignment(Engine.Astra,"high")||
               engine.RoleModels["版面校对"]!=new Assignment(Engine.Astra,"low"))throw new Exception("settings persistence");
        }
        var mode=engine.AutoRoute;engine.AutoRoute=false;
        var manual=new RoleSettings(this,engine);
        if(manual.Picks.Count!=2||manual.Rows["汉化"].Model.SelectedIndex!=0)throw new Exception("inherit manual");
        manual.Close();engine.AutoRoute=mode;
        engine.RoleModels["初译"]=new("unavailable","unavailable");
        var missing=new RoleSettings(this,engine);
        if(missing.Apply.IsEnabled)throw new Exception("bad role model");
        missing.Rows["初译"].Model.SelectedIndex=0;
        if(!missing.Apply.IsEnabled)throw new Exception("reset single");
        missing.Close();engine.RoleModels.Remove("初译");
    }
    public void TestRouting(string root){
        void Require(bool ok){if(!ok)throw new Exception("role routing");}
        Require(engine.Plan is {Plus:true,Used:31}&&engine.AutoRoute);
        var plus=engine.Plan;
        var pro=plus with{Kind="pro"};
        using var acc=JsonDocument.Parse("{\"type\":\"chatgpt\",\"planType\":\"pro\"}");
        using var refreshed=JsonDocument.Parse("{\"rateLimitsByLimitId\":{\"codex\":{\"primary\":{\"usedPercent\":34},\"secondary\":{\"usedPercent\":88}}}}");
        Require(AccountPlan.Parse(acc.RootElement,refreshed.RootElement) is {Pro:true,Reserve:true,Used:88});
        Require(!AccountPlan.Parse(default,default).Supported);
        Require(Engine.Recommend(pro with{Used=null},"汉化",engine.Catalog).Model==Engine.Terra);
        foreach(string kind in new[]{"pro","prolite","promax"}){
            foreach(int used in new[]{0,31,79})
                Require(Engine.Recommend(pro with{Kind=kind,Used=used},"嵌字",engine.Catalog)==new Assignment(Engine.Astra,"xhigh"));
            foreach(int? used in new int?[]{80,99,null})
                Require(Engine.Recommend(pro with{Kind=kind,Used=used},"嵌字",engine.Catalog)==new Assignment(Engine.Terra,"medium"));
        }
        var noXHigh=engine.Catalog.Select(m=>m with{Levels=m.Levels.Where(l=>l!="xhigh").ToArray()});
        Require(Engine.Recommend(pro,"嵌字",noXHigh)==new Assignment(Engine.Astra,"high"));
        Require(Engine.Recommend(pro,"嵌字",engine.Catalog.Where(m=>m.Id==Engine.Terra))==new Assignment(Engine.Terra,"high"));
        engine.Plan=pro;
        try{
            var proBox=new RoleSettings(this,engine);
            var row=proBox.Rows["嵌字"];
            Require(row.Model.SelectedIndex==0&&row.Model.SelectedItem.ToString()!.Contains(Engine.Astra)&&
                row.Effort.SelectedItem as string=="xhigh"&&!row.Effort.IsEnabled);
            row.Model.SelectedItem=Engine.Terra;row.Effort.SelectedItem="medium";
            Require(proBox.Picks["嵌字"]==new Assignment(Engine.Terra,"medium"));
            proBox.Close();
        }finally{engine.Plan=plus;}
        foreach(string role in Engine.JobsByRole){
            var x=Engine.Recommend(plus,role,engine.Catalog);
            Require(x.Model==Engine.Terra&&x.Effort==(role=="调度"?"low":role is "汉化" or "原文校对"?"high":"medium"));
            var y=Engine.Recommend(pro,role,engine.Catalog);
            Require(y==new Assignment(role is "汉化" or "原文校对" or "嵌字"?Engine.Astra:Engine.Terra,
                    role switch{"调度"=>"low","嵌字"=>"xhigh",_=>"high"}));
            Require(Engine.Recommend(pro with{Used=80},role,engine.Catalog).Model==Engine.Terra);
        }
        foreach(var plan in new[]{AccountPlan.Unknown,pro with{Used=100},plus with{Allowed=false}}){
            foreach(string target in new[]{"汉化","嵌字"})try{Engine.Recommend(plan,target,engine.Catalog);throw new Exception("expected hold");}catch(DeskError){}
        }
        try{Engine.Recommend(plus,"汉化",engine.Catalog.Where(m=>m.Id==Engine.Astra));throw new Exception("expensive fallback");}catch(DeskError){}
        savedAuto=false;SyncRouting(true);Require(!engine.AutoRoute&&manualPanel.Visibility==Visibility.Visible);
        savedAuto=true;SyncRouting(true);Require(engine.AutoRoute);
        var parent=new MessageMeter();var child=new MessageMeter();
        parent.Add(80);child.Add(10);var left=parent.Text();var right=child.Text();
        child.Add(40);parent.Add(20);
        Require(left.Total==100&&right.Total==50);
        var meter=new MessageMeter();
        meter.Add(65);meter.Add(15);var a=meter.Text();meter.Close();var b=meter.Text();meter.Add(40);meter.Finish();
        if(a.Total!=80||b.Total!=40||!a.Closed||!b.Closed)throw new Exception("cost per text");
        var pile=new StackPanel();
        FoldTool(pile,"工具","01:30","看图");FoldTool(pile,"工具","01:31","取样");
        if(pile.Children.Count!=1||pile.Children[0] is not Expander group||group.IsExpanded||!group.Header.ToString()!.Contains("2 条"))throw new Exception("fold tools");
        var total=new RollingTotal(999);total.Set(1015);
        if(total.Number!=1015||total.Children.Count!=5)throw new Exception("rolling");
        total.Set(2098316);
        if(total.Children.OfType<TextBlock>().Count(x=>x.Text==","&&x.Width>=9&&x.TextTrimming==TextTrimming.None)!=2)throw new Exception("clipped separator");
        TestAdvancedRoles(root);
        var marker=RunningIcon();
        if(System.Windows.Automation.AutomationProperties.GetName(marker)!="正在运行")throw new Exception("running status");
    }
    public async Task TestFileQuestion(string root,string source){
        if(!Engine.ScopeAccepted("**已确认调度规则。**")||Engine.ScopeAccepted("未确认。")||
           !Engine.ScopeAccepted("我已阅读并确认调度规则，可以开始。")||Engine.ScopeAccepted("已确认调度规则，但无法继续。")||
           !Engine.Ready("校样核对完成。\n**READY**。")||Engine.Ready("还没有 READY")||
           !Engine.Ready("已核对全书。\n本书验收通过。","LOCALIZE")||Engine.Ready("本书验收通过吗？","LOCALIZE")||
           Engine.Ready("第一批已完成。","LOCALIZE")||Engine.Ready("人物稿已提交。","LOCALIZE")||
           !Engine.Ready("人物稿已提交。","READ")||!Engine.Ready("校样核对通过。","DESIGN")||
           Engine.Ready("请确认选字？\n本书验收通过。","LOCALIZE")||Engine.Ready("「本书验收通过」","LOCALIZE")||
           Engine.Ready("还未完成，主编验收通过。","LOCALIZE")||
           Engine.Decision("请选择第一种还是第二种？")!=("USER_ACTION","请选择第一种还是第二种？")||
           Engine.Decision("保留原名。\n`USER_ACTION`")!=("USER_ACTION","保留原名。")||
           Engine.Decision("还没准备好\nBLOCKED。").Code!="BLOCKED")
            throw new Exception("message receipt format");
        var job=await engine.Move(await engine.Start(source,"full",legacy:true),"declared");
        var file=Combine(job.Stage,"待确认.txt");
        var response=Combine(job.Stage,"答复.txt");
        File.WriteAllText(response,"较早的回复");
        File.SetLastWriteTimeUtc(response,DateTime.UtcNow.AddMinutes(-10));
        using var cts=new CancellationTokenSource(TimeSpan.FromSeconds(30));
        busy=true;running=current=job;cancel=cts;began=DateTime.Now;
        try{
            var work=engine.Advance(job,cts.Token);
            while(!engine.WaitingFor(job))await Task.Delay(25,cts.Token);
            var q=Engine.PendingQuestion(job);
            if(q==null||!q.Text.Contains("请确认 P02")||engine.StandbyNotice!=q.Text||
               !engine.WaitingForAnswer||engine.WaitingForHtml||Engine.SavedReply(job,q)!=null)throw new Exception("file question precedence");
            ShowTab(job,"任务文件");FocusReply(job);await Dispatcher.Yield(DispatcherPriority.Background);
            if(compose==null||tabs[job.Dir]!="工作动态")throw new Exception("question focus");
            Screenshot(Combine(root,"question.png"));
            compose.Text="使用第二处。";
            await Post(job,compose);
            while(!engine.WaitingFor(job)||engine.StandbyNotice!= "模拟已收答复")await Task.Delay(25,cts.Token);
            if(Engine.PendingQuestion(job)!=null||engine.WaitingForAnswer||NeedsDesk(job))throw new Exception("stale question");
            cts.Cancel();
            try{await work;throw new Exception("standby did not cancel");}catch(OperationCanceledException){}
        }finally{busy=false;running=null;cancel=null;}
        File.WriteAllText(file,"{\"USER_ACTION\":\"请确认排版方向。\"}");
        if(Engine.PendingQuestion(job)?.Text!="请确认排版方向。"||!NeedsDesk(job))throw new Exception("new question");
        if(Engine.PendingQuestion(job with{Epoch="stale"})!=null||Engine.PendingQuestion(job with{ResumePhase="REVIEW"})!=null)throw new Exception("stale job");
        LoadExample(job);Screenshot(Combine(root,"question-restored.png"));
        try{await engine.Advance(job,CancellationToken.None);throw new Exception("stale reply reused");}
        catch(DeskError ex) when(ex.Message.Contains("回复上方问题")){}
        File.WriteAllText(response,"按竖排处理");
        var old=engine.Simulator;
        engine.Simulator=(j,msg)=>{
            if(!msg.Contains("请确认排版方向。")||!msg.Contains("按竖排处理")||msg.Contains("较早的回复"))throw new Exception("question restart");
            return Task.FromResult("BLOCKED");
        };
        try{await engine.Advance(job,CancellationToken.None);throw new Exception("missing simulated pause");}
        catch(DeskError ex) when(ex.Message.Contains("暂时无法完成")){}
        finally{engine.Simulator=old;}
        File.WriteAllText(file,"请上传图片。请确认 P02 的译名。");
        if(Engine.PendingQuestion(job)?.Text!="请确认 P02 的译名。"||!NeedsDesk(job))throw new Exception("lost editorial decision");
        File.WriteAllText(file,"请为人物提供合适的清晰头像或来源页码，也可以上传素材。");
        if(Engine.PendingQuestion(job)!=null||NeedsDesk(job)||Engine.PendingQuestion(job,includeOptional:true)==null)throw new Exception("legacy portrait request");
        if(Engine.RequestsCastImage(job with{Phase="LOCALIZE"},"请上传图片")||
            Engine.RequestsCastImage(job,"请确认这两处姓名写法，头像已就绪。")||
            !Engine.RequestsCastImage(job with{Phase="DESIGN"},"能否补充清晰的截图？"))throw new Exception("asset request scope");
        LoadExample(job);Screenshot(Combine(root,"resume-cast.png"));
        engine.Simulator=(j,msg)=>{
            if(msg!="为这个漫画的人物简介和人物关系说明页做一个MD。")throw new Exception("replayed optional question");
            return Task.FromResult("BLOCKED");
        };
        try{await engine.Advance(job,CancellationToken.None);throw new Exception("missing mock pause");}
        catch(DeskError ex) when(ex.Message.Contains("暂时无法完成")){}
        finally{engine.Simulator=old;}
        File.WriteAllText(file,"  ");
        if(Engine.PendingQuestion(job)!=null)throw new Exception("empty question");
    }
    public async Task TestStandby(Job job,string root){
        using var cts=new CancellationTokenSource(TimeSpan.FromSeconds(20));
        busy=true;running=current=job;cancel=cts;began=DateTime.Now;
        try{
            async Task AwaitNote(string text){
                while(!engine.WaitingFor(job)||!engine.StandbyNotice.Contains(text))await Task.Delay(30,cts.Token);
            }
            var t=engine.Agent(job,"test-standby",cts.Token,submit:()=>throw new Exception("should not submit"));
            await AwaitNote("请确认角色名和页码");
            if(ReadCheckpoint(job)?.State!="standby")throw new Exception("missing standby checkpoint");
            if(LatestTrial(job)!=null||Engine.DesignQuestion(job)!="请确认角色名和页码。")throw new Exception("question rendered");
            Screenshot(Combine(root,"standby.png"));
            var batch=engine.Attach(job,"保留原名",[DeskDrop.Load(Combine(root,"dummy.png"))]);
            await engine.Steer(job,batch.Label);
            await AwaitNote("模拟会话内错误");
            if(Engine.DesignQuestion(job)!="")throw new Exception("answered design question");
            await engine.Steer(job,"再试一次");
            await AwaitNote("模拟待机结束");
            cts.Cancel();
            try{await t;throw new Exception("cancel");}catch(OperationCanceledException){}
            if(engine.WaitingFor(job))throw new Exception("standby leak");
            File.Delete(Combine(job.Stage,"待确认.txt"));
        }finally{busy=false;running=null;cancel=null;}
    }
    public async Task TestTrial(Job job,string root){
        var layout=Combine(job.Stage,"layout.json");
        var original=File.ReadAllText(layout);
        var invalid=System.Text.Json.Nodes.JsonNode.Parse(original)!;
        invalid["people"]![0]!["body"]=new string('春',1100);
        invalid["people"]![0]!["title"]=new string('花',66);
        File.WriteAllText(layout,invalid.ToJsonString());
        string path;
        try{
            path=await engine.Recheck(layout);
            if(TypeOf(path)!="未通过试排"||!File.ReadAllText(path).Contains("OVERFLOW")||File.ReadAllText(layout)!=invalid.ToJsonString())throw new Exception("offline recheck");
        }finally{File.WriteAllText(layout,original);}
        var r=MakeReader(null,path);
        r.WindowStartupLocation=WindowStartupLocation.Manual;r.Left=-2900;r.Top=-2850;r.ShowInTaskbar=false;
        r.Show();await r.LoadPage();await r.TestOverflow();r.Close();
        var attempt=await engine.RenderDesign(job,"{bad",CancellationToken.None);
        if(!attempt.Retry||!attempt.Reason.Contains("JSON")||LatestTrial(job)==null)throw new Exception("failed draft");
        notices[job.Dir]=attempt.Reason;
        LoadExample(job);Screenshot(Combine(root,"trial.png"));
        notices.Remove(job.Dir);
        await TestCorrections(job,root);
    }
    async Task TestCorrections(Job source,string root){
        // All files in this test belong to the isolated synthetic self-test home.
        // Keep its mock RPC turns out of the end-to-end accounting fixture.
        using var ct=new CancellationTokenSource(TimeSpan.FromSeconds(110));
        var path=File.ReadAllText(Combine(source.Dir,"source.txt")).Trim();
        var job=await engine.Move(await engine.Start(path,"full",false,false,legacy:true),"declared");
        foreach(var kind in new[]{"python","lama","fonts"})
            if(!Engine.SetupRequest("SHIBA_SETUP "+kind,out var actual)||actual!=kind)throw new Exception("setup request");
        foreach(var invalid in new[]{"SHIBA_SETUP other","SHIBA_SETUP lama\nextra","mock SHIBA_SETUP fonts"})
            if(Engine.SetupRequest(invalid,out _))throw new Exception("unexpected setup request");
        if(!job.NativeCli||Engine.NativeTeam.Enabled(job,null))throw new Exception("native rollout in READ");
        var originalMock=Rpc.TestFile;
        try{
            Rpc.TestFile=null;
            var local=job with{Phase="LOCALIZE"};
            if(!Engine.NativeTeam.Enabled(local,null)||
               Engine.NativeTeam.Enabled(local with{NativeCli=false},null)||
               Engine.NativeTeam.Enabled(local,new ApiProfile{Enabled=true})||
               Engine.NativeTeam.Enabled(local with{Phase="DESIGN"},null))
                throw new Exception("native rollout is not pinned to CLI jobs");
            foreach(string code in new[]{"PERMISSION","INPUT_CHANGED","INSERT_CHANGED","OLD_VERSION","BUSY",""})
                if(Engine.Corrections.Fixable(job,new DeskError("人物稿缺项",code))||
                   Engine.Corrections.Fixable(local,new DeskError("审校提示：book",code)))throw new Exception("unsafe retry "+code);
            var guard=new Engine.Corrections();
            foreach(string issue in new[]{"第 1 页文字越界，请在校样中选择。","嵌字失败，需要本机授权。","需要原稿。","阅读包校验需要删除原文件，你同意吗？",
                "第 2 页残字，选字需要用户选择，详见 选字01.html。","第 2 页残字，请确认译名。","第 2 页越界，你希望用哪款字体？",
                "缺字，请打开工作台校样/选字01.html 保存方案。","第 3 页嵌字失败，原稿缺失。","清底失败，是否覆盖手调工程？",
                "字体已授权，但另一款仍需要授权。第 3 页有残字。","第 2 页清底失败，需要你上传必要的原图。",
                "第 2 页残字，需要用户在两个译名之间作取舍。","嵌字失败，授权已过期。","第 3 页漏审，权限不足。"})
                if(Engine.Corrections.ProductionIssue(issue,true))throw new Exception("real choice claimed by chief: "+issue);
            foreach(string issue in new[]{"第 2 页残字，嵌字岗未完成。","选字已经完成，第 2 页残字，嵌字岗未完成。",
                "第 2 页残字，嵌字岗未完成。对照图见 对照01.html。","第 2 页残字，嵌字岗未完成。请主编选择其他清底方法。",
                "选字页生成失败，已保存了校样。","第 2 页残字，需对照原稿，缺少校对记录。","已按用户确认的选字方案嵌字，第 2 页有残字。",
                "字体已授权。第 2 页残字，嵌字岗未完成。","第 2 页残字，嵌字岗未完成。无需用户授权。",
                "第 2 页漏审。检查原稿后，发现缺失的是校对记录。","登录正常，额度充足。校样生成失败。"})
                if(!Engine.Corrections.ProductionIssue(issue)||!Engine.Corrections.ProductionIssue(issue,true))
                    throw new Exception("technical handoff lost: "+issue);
            if(Engine.Corrections.ProductionIssue("E_UNEXPECTED")||!Engine.Corrections.ProductionIssue("E_UNEXPECTED",true))
                throw new Exception("worker handoff evidence");
            const string technical="第 2 页残字";
            if(Engine.Corrections.Handoff("USER_ACTION",technical,true,false,true,true)!=Engine.Corrections.Route.Operator||
               Engine.Corrections.Handoff("USER_ACTION",technical,false,true,true,true)!=Engine.Corrections.Route.Operator||
               Engine.Corrections.Handoff("USER_ACTION",technical+"，采用哪一版？",false,false,false,true)!=Engine.Corrections.Route.Operator||
               Engine.Corrections.Handoff("BLOCKED","还没做完",false,false,true,false)!=Engine.Corrections.Route.Chief||
               Engine.Corrections.Handoff("USER_ACTION","问题已写入待确认.txt。",false,false,false,true)!=Engine.Corrections.Route.Chief||
               Engine.Corrections.Handoff("BLOCKED","还没做完",false,false,false,false)!=Engine.Corrections.Route.Unknown||
               Engine.Corrections.Handoff("BLOCKED","仍需用户授权",false,false,true,true)!=Engine.Corrections.Route.Operator)
                throw new Exception("live handoff precedence");
            guard.TakeOver("第 1 页越界");
            try{guard.TakeOver("第 1 页越界");throw new Exception("chief repeated");}
            catch(DeskError e) when(e.Message.Contains("未变化")){}
            guard.ReturnToRole(local,new DeskError("待审 001","REVIEW_PENDING","v1"));
            guard.ReturnToRole(local,new DeskError("待审 001","REVIEW_PENDING","v2"));
            try{
                guard.ReturnToRole(local,new DeskError("待审 001","REVIEW_PENDING","v1"));
                throw new Exception("repeated revision");
            }catch(DeskError e) when(e.Message.Contains("未变化")){}
        }finally{Rpc.TestFile=originalMock;}
        var draft=File.ReadAllText(source.Markdown);
        foreach(var id in new[]{"P01","P02"})
            File.Copy(Combine(root,"dummy.png"),Combine(job.Stage,"avatars",id+".png"));
        Job? approved=null;
        var read=engine.Agent(job,"test-repair-read\n"+draft,ct.Token,submit:async ()=>{
            approved=await engine.Move(job,"submit-a");
        });
        while(!read.IsCompleted&&!engine.WaitingFor(job))await Task.Delay(25,ct.Token);
        if(engine.WaitingFor(job)||await read!="READY"||approved?.Phase!="REVIEW"||File.ReadAllText(job.Markdown).Trim()!=draft.Trim())
            throw new Exception("draft recovery "+engine.StandbyNotice);
        job=await engine.Move(approved,"approve");
        string original=File.ReadAllText(Combine(job.Stage,"layout.json"));
        async Task ExpectReady(){
            int submitted=0;
            var t=engine.Agent(job,"test-repair-layout\n"+original,ct.Token,submit:()=>{submitted++;return Task.CompletedTask;});
            while(!t.IsCompleted&&!engine.WaitingFor(job))await Task.Delay(25,ct.Token);
            if(engine.WaitingFor(job)){
                var reason=engine.StandbyNotice;
                ct.Cancel();
                try{await t;}catch(OperationCanceledException){}
                throw new Exception("progress incorrectly parked: "+reason);
            }
            if(await t!="READY"||submitted!=1)throw new Exception("repair submit count");
        }
        await ExpectReady();
        var repeated=engine.Agent(job,"test-repair-repeat",ct.Token,submit:()=>throw new Exception("invalid submission"));
        while(!engine.WaitingFor(job)&&!repeated.IsCompleted)await Task.Delay(25,ct.Token);
        if(!engine.WaitingFor(job)||engine.WaitingForAnswer||!engine.StandbyNotice.Contains("未变化")||!engine.Wake(job,"手动继续"))
            throw new Exception("identical layout not parked");
        while(!engine.StandbyNotice.Contains("模拟手动接管")&&!repeated.IsCompleted)await Task.Delay(25,ct.Token);
        if(!engine.WaitingFor(job)||engine.WaitingForAnswer)throw new Exception("explicit blocker replay");
        ct.Cancel();
        try{await repeated;throw new Exception("unexpected completion");}catch(OperationCanceledException){}
        job=await engine.Move(job,"submit-b");
        var marker=Combine(root,"repair-c.test");
        File.WriteAllText(marker,"");
        try{
            using var timeout=new CancellationTokenSource(TimeSpan.FromSeconds(35));
            var interrupted=Combine(job.Stage,"待确认.txt");
            File.WriteAllText(interrupted,"第 3 页漏审，缺少校对记录。字体已授权。选字已经完成。对照图见 对照01.html。");
            if(Engine.PendingQuestion(job)!=null||Engine.PendingQuestion(job,true)?.ForChief!=true)
                throw new Exception("technical handoff should resume without an operator response");
            var work=engine.Advance(job,timeout.Token);
            while(!work.IsCompleted&&!engine.WaitingFor(job))await Task.Delay(25,timeout.Token);
            if(engine.StandbyNotice!="通读完成，模拟待机。"||Engine.PendingQuestion(job,true)!=null||!engine.Wake(job,"继续处理附页"))
                throw new Exception("resolved tool failure was replayed: "+engine.StandbyNotice);
            while(!work.IsCompleted&&(!engine.WaitingFor(job)||engine.StandbyNotice=="通读完成，模拟待机。"))await Task.Delay(25,timeout.Token);
            var saved=Engine.PendingQuestion(job);
            if(!engine.WaitingForAnswer||saved?.Text!="第 4 页残字。方案 A / 方案 B。"||engine.StandbyNotice!=saved.Text||
               !engine.Wake(job,"方案 B"))throw new Exception("explicit question lost: "+engine.StandbyNotice);
            while(!work.IsCompleted&&(!engine.WaitingFor(job)||engine.StandbyNotice==saved.Text))await Task.Delay(25,timeout.Token);
            if(!engine.WaitingFor(job)||!engine.StandbyNotice.Contains("需要本机授权")||Engine.PendingQuestion(job,true)!=null||Job.Read(job.Dir)!=job)
                throw new Exception("missed review feedback or retried explicit blocker "+engine.StandbyNotice);
            timeout.Cancel();
            try{await work;throw new Exception("unexpected delivery");}catch(OperationCanceledException){}
        }finally{File.Delete(marker);}
    }
    public async Task TestDirect(Job job){
        busy=true;running=job;
        try{
            Activity(job,"计划","1 / 3 步");
            if(ReadCheckpoint(job) is not {Unit:"steps",Current:1,Total:3})throw new Exception("step checkpoint");
            Activity(job,"Codex","已读 5／10 页。");
            Activity(job,"Codex","已选字体 8/10。");
            if(ReadCheckpoint(job) is not {Unit:"pages",Current:5,Total:10})throw new Exception("natural page progress");
            Activity(job,"Codex","页进度 7/10");
            var last=ReadCheckpoint(job);
            if(last is not {State:"running",Interrupted:true,Current:7,Total:10,Unit:"pages"}||
               !LastRunLine(job,last).Contains("简中成图 0 页"))throw new Exception("recovery file count");
            if(ReadCheckpoint(job with{Version=job.Version+1})!=null||
               ReadCheckpoint(job with{Epoch=Guid.NewGuid().ToString("N")})!=null||
               ReadCheckpoint(job with{Phase="DESIGN"})!=null)throw new Exception("stale checkpoint");
            Checkpoint(job,"stopped");
            if(ReadCheckpoint(job) is not {State:"stopped",Interrupted:false})throw new Exception("stopped checkpoint");
            Checkpoint(job,"running");
        }finally{busy=false;running=null;reportUnit="";counts.Remove(job.Dir);}
        LoadExample(job);Screenshot(Combine(engine.Root,"recovery.png"));
        var marker=Engine.WaitMarker(job);
        File.WriteAllText(marker,"[]");
        if(PendingProof(job))throw new Exception("empty proof marker");
        File.WriteAllText(marker,"[\""+new string('a',64)+"\"]");
        if(!PendingProof(job))throw new Exception("proof marker");
        File.Delete(marker);
        File.WriteAllText(Combine(job.Stage,"答复.txt"),"test");
        var prev=await engine.Boundary(job,"reset");
        if(!prev.AtEnd||prev.Phase!="SCOPE")throw new Exception("direct rewind");
        var next=await engine.Boundary(prev,"continue");
        if(next==job||next.Phase!="LOCALIZE"||!next.TranslateCover||!next.TranslateSfx||File.Exists(Combine(next.Stage,"答复.txt")))throw new Exception("fresh stage");
        if(ReadCheckpoint(next)!=null)throw new Exception("checkpoint leak");
        if(await engine.Receive(job,"","")!="expired")throw new Exception("old receipt");
    }
    // Test only. A locked Win32 desktop cannot foreground a WPF window. The owner,
    // visible state, original window state and rollback result must still be checked.
    static class JumpDesktop {
        [System.Runtime.InteropServices.DllImport("user32.dll")]
        static extern nint GetForegroundWindow();
        [System.Runtime.InteropServices.DllImport("wtsapi32.dll")]
        static extern bool WTSQuerySessionInformationW(nint server,int session,int kind,out nint buf,out int size);
        [System.Runtime.InteropServices.DllImport("wtsapi32.dll")]
        static extern void WTSFreeMemory(nint buf);
        internal static bool IsLocked(){
            // WTSINFOEXW, level 1 on x64. Read only the local session header.
            if(!OperatingSystem.IsWindowsVersionAtLeast(10)||IntPtr.Size!=8||GetForegroundWindow()!=0)return false;
            if(!WTSQuerySessionInformationW(0,-1,25,out var buf,out var size)||buf==0)return false;
            try{
                using var self=Process.GetCurrentProcess();
                return size>=20&&System.Runtime.InteropServices.Marshal.ReadInt32(buf,0)==1&&
                    System.Runtime.InteropServices.Marshal.ReadInt32(buf,8)==self.SessionId&&
                    System.Runtime.InteropServices.Marshal.ReadInt32(buf,16)==0;
            }finally{WTSFreeMemory(buf);}
        }
    }
    public async Task TestJump(Job job,string root){
        LoadExample(job);
        if(Affected(job,"DONE").Length!=0||Affected(job,"SCOPE").Length!=5)throw new Exception("wrong target list");
        var button=ReviewStep(job,"READ",T("READ",12),true);
        Window OpenHistory(){
            button.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            return OwnedWindows.OfType<Window>().Single(w=>w.Tag is HistoryTarget t&&t.Journal==HistoryPath(job,"READ"));
        }
        static Button FindButton(Window w,string text)=>((StackPanel)((DockPanel)w.Content).Children[0]).Children.OfType<Button>().Single(b=>b.Content.ToString()==text);
        var view=OpenHistory();
        if(view.ShowInTaskbar||view.Owner!=this)throw new Exception("history window ownership");
        FindButton(view,"退出").RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        if(Job.Read(job.Dir)!=job||view.IsVisible)throw new Exception("review exit");
        view=OpenHistory();CapturePrompt(view,"history.png");
        var back=FindButton(view,"返回当前节点");
        void Confirm(bool accepted){
            // A modal window needs a response when loaded even if the desktop
            // keeps receiving input and never reaches ApplicationIdle.
            _=Dispatcher.BeginInvoke(DispatcherPriority.Loaded,new Action(()=>{
                var dialog=view.OwnedWindows.OfType<RollbackPrompt>().Single();
                if(dialog.Next.IsEnabled)throw new Exception("no consent gate");
                if(!accepted){dialog.DialogResult=false;return;}
                CapturePrompt(dialog,"jump.png");
                dialog.Consent.IsChecked=true;
                dialog.Next.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
                if(!dialog.FinalStep)throw new Exception("no final confirmation");
                dialog.Next.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            }));
            back.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        }
        Confirm(false);
        if(Job.Read(job.Dir)!=job||!view.IsVisible)throw new Exception("jump cancel");
        bool focusWasHere=false,ownerEnabled=false,everMinimized=false,closed=false;
        var initialState=WindowState;
        void TrackState(object? s,EventArgs e){everMinimized|=WindowState==WindowState.Minimized;}
        StateChanged+=TrackState;
        view.Closing+=(_,_)=>{
            closed=true;focusWasHere=view.IsActive||IsActive;
            ownerEnabled=IsEnabled&&IsVisible&&Content is UIElement {IsEnabled:false};
        };
        Confirm(true);
        using var timeout=new CancellationTokenSource(TimeSpan.FromSeconds(20));
        while(rollbackPending)await Task.Delay(35,timeout.Token);
        await Dispatcher.InvokeAsync(()=>{},DispatcherPriority.ApplicationIdle);
        StateChanged-=TrackState;
        bool locked=JumpDesktop.IsLocked();
        string foreground=locked?"skipped-locked":focusWasHere?(IsActive?"passed":"failed"):"not-active";
        File.WriteAllText(Combine(root,"jump-state.txt"),$"from={initialState} to={WindowState} taskbar={view.ShowInTaskbar} ownerEnabled={ownerEnabled} hadFocus={focusWasHere} nowActive={IsActive} minimized={everMinimized} visible={IsVisible} foreground={foreground}");
        if(!closed||!ownerEnabled||!IsVisible||!IsEnabled||Content is not UIElement {IsEnabled:true}||
           initialState!=WindowState||everMinimized||(!locked&&focusWasHere&&!IsActive))throw new Exception("window activation after jump");
        var newJob=Job.Read(job.Dir);
        if(view.IsVisible||!newJob.AtEnd||newJob.Phase!="READ"||newJob.ResumePhase!="REVIEW"||
           current!=newJob||File.Exists(UsageBook.Report(job.Dir))||File.ReadAllText(job.Markdown).Contains("第 2 页后"))throw new Exception("jump result");
        if(await engine.Receive(job,"","")!="expired")throw new Exception("receipt after jump");
        Screenshot(Combine(root,"jumped.png"));
    }
    public void TestArtifacts(Job job,string root){
        foreach(var (stage,role,minimum) in new[]{("READ","整理",2),("DESIGN","制页",6),("LOCALIZE","汉化",3),("LOCALIZE","版面校对",1)}){
            if(!Previous(job,stage).Any(row=>row.Title=="交接文件"&&row.Body==role))throw new Exception("missing handoff log "+role);
            var links=(WrapPanel)ArtifactLinks(job,HistoryPath(job,stage),role,"11:12");
            if(links.Children.OfType<Button>().Count()<minimum)throw new Exception("missing handoff links "+role);
        }
        if(SafeArtifact(job,Combine(root,"fixture.md")))throw new Exception("escaped directory");
        if(((WrapPanel)ArtifactLinks(job,HistoryPath(job,"DESIGN"),"..","")).Children.OfType<Button>().Any())throw new Exception("untrusted role");
        logs.Remove(job.Dir);loadedFeed.Remove(job.Dir);LoadExample(job);
        if(!logs[job.Dir].Any(r=>r.label.EndsWith("交接文件")&&r.msg=="制页"))throw new Exception("file links not restored");
        totalDigits?.Set(2098316);
    }
    public async Task<Job> TestBoundary(Job job,string root){
        var p=new RollbackPrompt(this,"已完成","简中汉化","保留成果。",false);
        if(p.Next.IsEnabled)throw new Exception("consent");
        p.Consent.IsChecked=true;p.Next.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        if(!p.FinalStep||p.Next.Content.ToString()!="确认回退")throw new Exception("second consent");
        p.Consent.IsChecked=false;
        if(p.Next.IsEnabled)throw new Exception("revoked");
        p.Close();
        LoadExample(job);
        draft[DraftKey(job)]="test-clean";recentSent[DraftKey(job)]="test-clean";
        _=Dispatcher.BeginInvoke(new Action(()=>{
            var dialog=OwnedWindows.OfType<RollbackPrompt>().Single();
            dialog.Consent.IsChecked=true;
            dialog.Next.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            dialog.Next.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        }));
        var before=WindowState;
        await Rollback(job,"LOCALIZE");
        if(!IsVisible||WindowState!=before||!IsEnabled||Content is not UIElement {IsEnabled:true})throw new Exception("rollback window state");
        var prev=Job.Read(job.Dir);
        if(logs.ContainsKey(job.Dir)||notices.ContainsKey(job.Dir)||current!=prev)throw new Exception("rollback UI");
        if(draft.ContainsKey(DraftKey(job))||recentSent.ContainsKey(DraftKey(job)))throw new Exception("rollback draft");
        if(!prev.AtEnd||prev.Phase!="LOCALIZE"||File.Exists(UsageBook.Report(job.Dir)))throw new Exception("rollback");
        LoadExample(prev);Screenshot(Combine(root,"rollback.png"));
        var done=await engine.Boundary(prev,"continue");
        if(done.Phase!="DONE"||!File.ReadAllText(UsageBook.Report(done.Dir)).Contains("项目合计 1,140 tokens"))throw new Exception("rollback tokens");
        return done;
    }
    public void TestHistory(Job job){
        var prev=Previous(job,"SCOPE").ToList();
        if(!prev.Any(x=>x.Title=="启动")||prev.Any(x=>x.Title=="派工"))throw new Exception("scope records");
        if(!Previous(job,"LOCALIZE").Any(x=>x.Title=="派工"))throw new Exception("missing dispatch");
        var was=current;
        var btn=ReviewStep(job,"SCOPE",T("test",12,Ink),true);
        btn.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        var pop=OwnedWindows.OfType<Window>().First(w=>w.Title.StartsWith("回看"));
        pop.Close();
        if(current!=was||Job.Read(job.Dir)!=job)throw new Exception("history changed state");
        TestHistoryDeletion();
    }
    void CapturePrompt(Window dialog,string file){
        dialog.UpdateLayout();
        var pane=(FrameworkElement)dialog.Content;
        var visual=new DrawingVisual();
        int width=(int)Math.Ceiling(pane.ActualWidth+pane.Margin.Left+pane.Margin.Right);
        int height=(int)Math.Ceiling(pane.ActualHeight+pane.Margin.Top+pane.Margin.Bottom);
        using(var c=visual.RenderOpen())c.DrawRectangle(Brushes.White,null,new Rect(0,0,width,height));
        var bmp=new RenderTargetBitmap(width,height,96,96,PixelFormats.Pbgra32);
        bmp.Render(visual);bmp.Render(pane);
        var enc=new PngBitmapEncoder();enc.Frames.Add(BitmapFrame.Create(bmp));
        using var output=File.Create(Combine(engine.Root,file));enc.Save(output);
    }
    void TestRename(Job j){
        var original=j.Label;
        var first=current!;
        var firstLabel=first.Label;
        var status=File.ReadAllText(Combine(j.Dir,"status.json"));
        const string renamed="雨あがり / 山间车站 · 校样 02";
        static void Require(bool ok,string what){if(!ok)throw new Exception("rename "+what);}
        string fault="";
        void Reply(bool save){
            _=Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,new Action(()=>{
                var box=OwnedWindows.OfType<RenameTaskPrompt>().Single();
                try{
                    Require(box.Input.SelectedText==original&&!box.Save.IsEnabled,"selection");
                    box.Input.Text="  　";Require(!box.Save.IsEnabled,"blank");
                    box.Input.Text="  "+renamed+"  ";Require(box.Save.IsEnabled&&box.Save.IsDefault&&box.Back.IsCancel,"buttons");
                    if(save)CapturePrompt(box,"rename-prompt.png");
                    (save?box.Save:box.Back).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
                    Require(!box.IsVisible,"dismiss");
                }catch(Exception ex){fault=ex.Message;if(box.IsVisible)box.Close();}
            }));
        }
        Draw();
        Reply(false);
        taskNames[j.Dir].card.ContextMenu.Items.OfType<MenuItem>().Single(m=>m.Header.ToString()!.StartsWith("重命名"))
            .RaiseEvent(new RoutedEventArgs(MenuItem.ClickEvent));
        Require(fault==""&&current==first&&Job.Read(j.Dir).Label==original,"cancel "+fault);
        LoadExample(j);
        var editor=compose!;
        editor.Text="输入中的文字";editor.CaretIndex=3;
        busy=true;running=j;
        try{
            editor.Focus();
            Reply(true);
            var key=new KeyEventArgs(Keyboard.PrimaryDevice,PresentationSource.FromVisual(this),0,Key.F2){RoutedEvent=Keyboard.PreviewKeyDownEvent};
            AtKeyboard(this,key);
            Require(fault==""&&key.Handled&&busy&&running==j&&current==j,"F2 "+fault);
            Require(compose==editor&&editor.Text=="输入中的文字"&&editor.CaretIndex==3,"draft");
        }finally{busy=false;running=null;}
        Require(taskNames[j.Dir].title.Text==renamed&&taskNames[j.Dir].card.ToolTip as string==renamed&&taskHeading?.Text==renamed,"titles");
        Require(engine.Recent().Single(x=>x.Id==j.Id).Label==renamed&&first.Label==firstLabel,"reload");
        var conflict=false;
        try{SaveTaskName(j,original,"过时的操作");}catch(DeskError){conflict=true;}
        Require(conflict&&j.Label==renamed&&Job.Read(j.Dir)==j&&File.ReadAllText(Combine(j.Dir,"status.json"))==status,"identity");
        Screenshot(Combine(engine.Root,"renamed.png"));
        editor.Clear();LoadExample(first);
    }
    void TestHistoryDeletion(){
        // All history fixtures live in a fresh mock job. Never target an existing task.
        if(!preview||Engine.TestStorage==null)throw new Exception("mock jobs only");
        var previous=current!;
        var dir=Combine(engine.Jobs,Guid.NewGuid().ToString("N"));
        if(Directory.Exists(dir))throw new Exception("existing history fixture");
        Directory.CreateDirectory(dir);
        File.WriteAllText(Combine(dir,"status.json"),"{\"phase\":\"LOCALIZE\",\"mode\":\"full\",\"version\":2}");
        File.WriteAllText(Combine(dir,".desk-name"),"模拟任务 · 山间车站");
        var j=Job.Read(dir);
        var read=j with{Phase="READ"};
        var old=j with{Version=1};
        var archive=Directory.CreateDirectory(Combine(dir,"回退存档","LOCALIZE-"+Guid.NewGuid().ToString("N"))).FullName;
        var stashed=Combine(archive,".desk-001-LOCALIZE.jsonl");
        Directory.CreateDirectory(j.Stage);
        TestRename(j);
        var untouched=new[]{Combine(dir,".desk-001-LOCALIZE.jsonl.bak"),Combine(dir,".desk-001-OTHER.jsonl"),
            Combine(j.Stage,".desk-002-LOCALIZE.jsonl"),Combine(archive,"status.json"),Combine(dir,".desk-resume.json"),
            Combine(dir,".desk-metrics.json"),Combine(dir,".desk-usage.json"),Combine(j.Stage,"待确认.txt")};
        foreach(var file in untouched)File.WriteAllText(file,"preserved");
        var other=HistoryPath(previous,"SCOPE");
        var otherText=File.ReadAllText(other);
        File.WriteAllText(stashed,"archive");
        Record(old,"Codex","旧版文字");
        LoadExample(j);
        Activity(read,"Codex","人物稿已保存");
        Activity(j,"Codex","继续检查第 2 页");
        Activity(j,"你","检查气泡边界");
        recentSent[DraftKey(j)]="检查气泡边界";
        draft[DraftKey(j)]="下一条草稿";
        draft[DraftKey(old)]="旧版草稿";
        recentSent[DraftKey(read)]="整理人物";
        string live=HistoryPath(j,"LOCALIZE"),shared=HistoryPath(read,"READ");
        void Require(bool ok,string reason){if(!ok)throw new Exception("history deletion: "+reason);}
        void Answer(bool accept,bool hide=false,bool capture=false){
            _=Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,new Action(()=>{
                var dialog=Application.Current.Windows.OfType<RemoveHistoryPrompt>().Single();
                if(capture)CapturePrompt(dialog,"confirm-history.png");
                dialog.HideTask.IsChecked=hide;
                (accept?dialog.Delete:dialog.Back).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            }));
        }
        var whole=DeleteHistoryButton(j,null,()=>this);
        Answer(false,false,true);
        whole.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Require(File.Exists(live)&&File.Exists(shared)&&File.Exists(stashed)&&logs[j.Dir].Any(r=>r.msg=="检查气泡边界"),"cancel");
        var step=ReviewStep(j,"READ",T("READ",12),true);
        step.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        var pop=OwnedWindows.OfType<Window>().Single(w=>w.Tag is HistoryTarget tag&&tag.Journal==shared);
        Answer(true);
        DeleteHistoryButton(j,"READ",()=>pop).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Require(!File.Exists(shared)&&File.Exists(live)&&File.Exists(stashed)&&!pop.IsVisible,"scope");
        Require(logs[j.Dir].All(x=>x.journal==live)&&!recentSent.ContainsKey(DraftKey(read))
            &&recentSent.ContainsKey(DraftKey(j))&&draft[DraftKey(j)]=="下一条草稿","node memory");
        using(var locked=new FileStream(stashed,FileMode.Open,FileAccess.Read,FileShare.Read)){
            bool refused=false;
            try{EraseHistory(j,null);}catch(DeskError){refused=true;}
            Require(refused&&File.Exists(stashed)&&File.Exists(live)&&File.Exists(HistoryPath(old,"LOCALIZE")),"locked");
        }
        bool stale=false;
        try{EraseHistory(old,null);}catch(DeskError){stale=true;}
        Require(stale&&File.Exists(live),"stale job");
        var pending=engine.SendingCost=new TurnStamp{Total=55};
        Activity(j,"Codex","这条消息的用量稍后上报");engine.SendingCost=null;
        ShowTab(j,"任务文件");Screenshot(Combine(engine.Root,"history-files.png"));
        Answer(true,true);
        var taskCard=ButtonFor("测试任务",()=>{});
        _=RecentCard(j,taskCard);
        taskCard.ContextMenu.Items.OfType<MenuItem>().Single(m=>m.Header.ToString()!.StartsWith("删除对话"))
            .RaiseEvent(new RoutedEventArgs(MenuItem.ClickEvent));
        pending.Close();
        Require(HiddenInRail(j)&&current!=j&&!File.Exists(live)&&!File.Exists(stashed)&&
            !File.Exists(HistoryPath(old,"LOCALIZE"))&&Job.Read(j.Dir)==j,"whole job");
        Require(untouched.All(f=>File.ReadAllText(f)=="preserved")&&File.ReadAllText(other)==otherText,"unrelated data");
        Require(!logs.ContainsKey(dir)&&!draft.ContainsKey(DraftKey(old))&&!recentSent.ContainsKey(DraftKey(j)),"memory");
        ToggleRecent(j,false);
        loadedFeed.Remove(j.Dir);
        ShowTab(j,"工作动态");
        Require(!HiddenInRail(j)&&current==j&&!logs.ContainsKey(dir)&&compose?.Text=="","reload");
        Activity(j,"Codex","删除后的新消息");
        Require(Previous(j,"LOCALIZE").Single().Body=="删除后的新消息","record after clear");
        // A live task keeps its session and counts. New events can still arrive.
        busy=true;running=j;counts[j.Dir]=(2,4);
        try{
            EraseHistory(j,null);
            Activity(j,"Codex","记录新的进度");
            Require(running==j&&busy&&counts[j.Dir]==(2,4)&&Previous(j,"LOCALIZE").Single().Body=="记录新的进度","live");
        }finally{busy=false;running=null;counts.Remove(j.Dir);}
        ToggleRecent(j,true);
        Require(HiddenInRail(j)&&Previous(j,"LOCALIZE").Single().Body=="记录新的进度","hide retains history");
        ToggleRecent(j,false);
        Require(!HiddenInRail(j)&&current==j,"unhide");
        var before=File.ReadAllBytes(live);
        var saved=File.ReadAllBytes(Combine(j.Dir,"status.json"));
        void ChooseArchive(string name)=>taskNames[j.Dir].card.ContextMenu.Items.OfType<MenuItem>()
            .Single(m=>m.Header.ToString()==name).RaiseEvent(new RoutedEventArgs(MenuItem.ClickEvent));
        ChooseArchive("归档对话");
        Require(Archived(Job.Read(j.Dir))&&!HiddenInRail(j)&&!taskNames.ContainsKey(j.Dir)&&current!=j,"archive");
        archiveSwitch.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Require(showArchived&&taskNames.ContainsKey(j.Dir),"archive listing");
        taskNames[j.Dir].card.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        Require(current==j&&Archived(j)&&Previous(j,"LOCALIZE").Single().Body=="记录新的进度","read archived");
        Screenshot(Combine(engine.Root,"archived.png"));
        ChooseArchive("取消归档");
        Require(!showArchived&&!Archived(j)&&current==j&&taskNames.ContainsKey(j.Dir),"unarchive");
        Require(File.ReadAllBytes(live).SequenceEqual(before)&&File.ReadAllBytes(Combine(j.Dir,"status.json")).SequenceEqual(saved),"archive changed job");
        LoadExample(previous);
    }
}
