namespace Shiba;
internal static class App {
    [STAThread] public static int Main(string[] argv){
        bool test=argv.Length==2&&argv[0]=="--self-test"&&File.Exists(Combine(AppContext.BaseDirectory,"dev-tests.enabled"));
        try {
            var root=test?GetFullPath(argv[1]):GetFullPath(Combine(AppContext.BaseDirectory,"..","..",".."));
            string? revision=null;
            if(!test&&!WorkflowStartup.Reopened(root,out revision))return 1;
            if(test)Engine.TestStorage=Combine(root,"MockProfile");
            var engine=new Engine(root);
            var app=new Application{ShutdownMode=ShutdownMode.OnMainWindowClose};
            if(test)return Tests.Run(app,engine);
            using var mutex=new Mutex(true,@"Local\ShibaDesk-30bbe08b",out bool first);
            using var opened=new EventWaitHandle(false,EventResetMode.AutoReset,@"Local\ShibaDesk-show-30bbe08b");
            if(!first){opened.Set();return 0;}
            if(revision==null&&!File.Exists(Combine(AppContext.BaseDirectory,"dev-tests.enabled"))){
                var update=WorkflowStartup.Check(app,root);
                if(update?.Restart==true)return 0;
                revision=update?.Commit;
            }
            var gui=new Desk(engine,false);
            app.MainWindow=gui;
            if(revision!=null)gui.Loaded+=(_,_)=>gui.WorkflowReady(revision);
            var handle=ThreadPool.RegisterWaitForSingleObject(opened,(_,_)=>gui.Dispatcher.BeginInvoke(()=>{gui.Show();gui.WindowState=WindowState.Normal;gui.Activate();}),null,-1,false);
            try{return app.Run(gui);}finally{handle.Unregister(null);}
        }catch(Exception e){
            if(test)File.WriteAllText(Combine(argv[1],"failure.txt"),e.ToString());
            else MessageBox.Show("无法打开工作台，请检查 .NET 9 桌面运行时与程序文件。","柴猫猫");
            return 1;
        }
    }
}
internal static class Tests {
    public static int Run(Application app,Engine engine){
        var win=new Desk(engine,true){ShowInTaskbar=false,Left=-2500,Top=-2400,WindowStartupLocation=WindowStartupLocation.Manual};
        win.Loaded+=async(_,_)=>{
            try{
                var root=engine.Root;
                win.Screenshot(Combine(root,"new.png"));
                engine.SelectedTestClient();
                Rpc.TestFile=Combine(root,"mock.py");
                await engine.LoadFixture();
                win.SyncTest();
                await win.TestMessageLinks(root);
                win.TestRouting(root);
                await win.TestApiSettings(root);
                var board=new CommunityWindow{ShowInTaskbar=false,Left=-2800,Top=-2600,WindowStartupLocation=WindowStartupLocation.Manual};
                board.Show();
                await board.Test(Combine(root,"community-test.json"));
                board.Close();win.Screenshot(Combine(root,"new.png"));
                win.CheckCover();
                var src=Combine(root,"模拟原稿");
                Directory.CreateDirectory(src);
                foreach(var f in Directory.GetFiles(Combine(root,"body","zh-cn")))File.Copy(f,Combine(src,GetFileName(f)));
                await win.TestAppHandoff(src);
                // Fake a complete native parent conversation without any manuscript-derived artifacts.
                // It must keep the same RPC across the question and perform no desktop submissions.
                var led=await engine.Start(src,"localize");
                using(var timeout=new CancellationTokenSource(35000)){
                    var nodes=new List<string>();
                    var speakers=new List<string>();
                    void Hear(Job j,string label,string text){
                        if(text.StartsWith("岗位自报")||text=="嵌字自报")speakers.Add(j.Phase+j.Part+"="+label);
                    }
                    void Track(Job j)=>nodes.Add(j.Phase+j.Part);
                    engine.Activity+=Hear;
                    engine.ReportedStage+=Track;
                    try{
                        var work=engine.Advance(led,timeout.Token);
                        while(!work.IsCompleted&&!engine.WaitingFor(Job.Read(led.Dir)))await Task.Delay(40,timeout.Token);
                        if(work.IsCompleted){await work;throw new Exception("native standby did not wait");}
                        var current=Job.Read(led.Dir);
                        if(current.Phase!="SPLIT"||!engine.Wake(current,"模拟继续"))throw new Exception("native standby");
                        var result=await work;
                        if(result.Phase!="DONE"||!result.ModelLed||Directory.Exists(result.Workspace)||
                           string.Join(",",nodes)!="SPLIT,LOCALIZE对象一,LOCALIZE对象二,MERGE,DONE")
                            throw new Exception("native relay "+string.Join(",",nodes));
                        if(speakers.Count!=7||!speakers.Contains("SPLIT=Codex · 分段插页")||
                           speakers.Count(x=>x=="LOCALIZE对象一=Codex · 嵌字 · 对象一")!=2||
                           !speakers.Contains("LOCALIZE对象一=Codex · 版面校对 · 对象一")||
                           !speakers.Contains("LOCALIZE对象二=Codex · 汉化主编 · 对象二")||
                           !speakers.Contains("MERGE=Codex · 合稿收尾"))
                            throw new Exception("native role messages "+string.Join(",",speakers));
                        var receipt=File.ReadAllText(UsageBook.Report(led.Dir));
                        if(UsageBook.Total(led.Dir)!=360||!receipt.Contains("单次输入峰值 90　看图 2　用量更新 2")||
                           !receipt.Contains("桌面内置 CLI 0.0.1-alpha.2")||!receipt.Contains("CLI 上报 无模型或强度信息")||
                           !receipt.Contains("派工配置 gpt-6.3-astra · low　CLI 上报 gpt-6.3-astra · disabled")||
                           !receipt.Contains("新增输入 70　缓存输入 70　输出 20"))
                            throw new Exception("native worker accounting "+receipt);
                    }finally{engine.ReportedStage-=Track;engine.Activity-=Hear;}
                }
                var opted=await engine.Start(src,"localize",true,legacy:true);
                if(!Job.Read(opted.Dir).TranslateCover)throw new Exception("cover option lost");
                var job=await engine.Start(src,"full",translateSfx:false,legacy:true);
                if(job.TranslateCover||job.TranslateSfx||!Job.Read(opted.Dir).TranslateSfx)throw new Exception("translation option persistence");
                foreach(var role in Engine.JobsByRole){
                    var applies=role is "汉化" or "初译" or "嵌字" or "原文校对" or "版面校对";
                    var on=Engine.SoundRules(opted,role);var off=Engine.SoundRules(job,role);
                    if(applies?(!on.Contains("本书翻译拟声词")||!off.Contains("本书保留拟声词")):(on!=""||off!=""))throw new Exception("sfx scope");
                }
                Rpc.TestFile=Combine(root,"mock.py");
                File.WriteAllText(Combine(root,"no-usage.test"),"");
                await engine.Advance(opted,CancellationToken.None);
                if(!UsageBook.Summary(opted.Dir).Contains("暂无数据"))throw new Exception("missing usage");
                File.Delete(Combine(root,"no-usage.test"));
                await win.TestDirect(Job.Read(opted.Dir));
                await win.TestDeskTools(Job.Read(opted.Dir),root);
                await win.TestFileQuestion(root,src);
                Rpc.TestFile=null;
                var list=new List<string>();
                engine.Simulator=(j,msg)=>{
                    list.Add(j.Phase);
                    if(msg.Contains(src))throw new Exception("source leaked");
                    if(j.Phase=="SCOPE")throw new Exception("unexpected dispatch");
                    if(msg.Contains("你可以帮我汉化本子吗？"))throw new Exception("scope leak");
                    if(j.Phase=="LOCALIZE"&&msg!="帮我把这本漫画汉化一下。")throw new Exception("extra handoff text");
                    if(j.Phase=="READ"){
                        if(msg!="为这个漫画的人物简介和人物关系说明页做一个MD。")throw new Exception("character brief scope");
                        File.Copy(Combine(root,"fixture.md"),j.Markdown);
                        foreach(string id in new[]{"P01","P02"})File.Copy(Combine(root,"dummy.png"),Combine(j.Stage,"avatars",id+".png"));
                    }
                    if(j.Phase=="LOCALIZE"){
                        if(Directory.Exists(Combine(j.Stage,"日文版"))||Directory.Exists(Combine(j.Stage,"pages")))throw new Exception("unexpected supplement");
                    }
                    return Task.FromResult(j.Phase=="LOCALIZE"?"本书验收通过。":"READY");
                };
                var sim=engine.Simulator;engine.Simulator=null;Rpc.TestFile=Combine(root,"mock.py");
                var decline=Combine(root,"decline.test");
                File.WriteAllText(decline,"no");
                try{
                    await engine.Advance(job,CancellationToken.None);
                    throw new Exception("advanced without confirmation");
                }catch(DeskError ex) when(ex.Message.StartsWith("基座未确认")){}
                if(Job.Read(job.Dir).Phase!="SCOPE"||File.Exists(Combine(job.Dir,"开工说明.txt")))throw new Exception("confirmation gate");
                File.Delete(decline);
                win.LoadExample(job);
                job=await engine.Advance(job,CancellationToken.None);
                if(job.Phase!="READ"||File.Exists(Combine(job.Dir,"开工说明.txt")))throw new Exception("expected single confirmation");
                win.Screenshot(Combine(root,"scope.png"));
                list.Add("SCOPE");
                Rpc.TestFile=null;engine.Simulator=sim;
                job=await engine.Advance(job,CancellationToken.None);
                if(job.Phase!="REVIEW"||job!=await engine.Advance(job,CancellationToken.None))throw new Exception("approval bypass");
                win.LoadExample(job);win.Screenshot(Combine(root,"review.png"));
                File.AppendAllText(job.Markdown,"\n## 作者补充\n测试\n");
                File.WriteAllText(job.Markdown,"- 扉页位置：第 2 页后\n- 人物介绍位置：第 2 页后\n- 关系图位置：末页后\n- 插页理由：仅供作者核对封面位置\n"+File.ReadAllText(job.Markdown).Replace("- 年龄：","- 年龄：21 岁").Replace("- 身份：","- 身份：大学生"));
                job=await engine.Move(job,"approve");
                engine.Simulator=null;Rpc.TestFile=Combine(root,"mock.py");
                await win.TestStandby(job,root);
                await win.TestTrial(job,root);
                job=await engine.Advance(job,CancellationToken.None);
                if(Directory.GetFiles(Combine(job.Edition,"日文合刊")).Length!=6)throw new Exception("insert");
                if(Directory.GetFileSystemEntries(job.Stage).Length!=1||Directory.GetFiles(Combine(job.Stage,"原稿")).Length!=6)throw new Exception("handoff files");
                if(!File.ReadAllBytes(Combine(src,"002.jpg")).SequenceEqual(File.ReadAllBytes(Combine(job.Stage,"原稿","002.jpg"))))throw new Exception("revised position ignored");
                File.Copy(Combine(job.Edition,"B","pages","001.jpg"),Combine(root,"notice.jpg"));
                list.Add("DESIGN");Rpc.TestFile=null;engine.Simulator=sim;
                win.LoadExample(job);
                await win.Exercise(job,root);
                if(File.Exists(Combine(job.Workspace,"验收.txt")))throw new Exception("package silently signed");
                if(Environment.GetEnvironmentVariable("SHIBA_TEST_PRUNING")=="1"){
                    File.WriteAllText(Combine(job.Workspace,"验收.txt"),"CHECKED");
                    await engine.Move(job,"strip-c");
                    engine.Simulator=(j,msg)=>throw new Exception("unexpected model restart after cleanup checkpoint");
                    list.Add("LOCALIZE");
                }
                job=await engine.Advance(job,CancellationToken.None);
                engine.Simulator=sim;
                if(File.ReadAllText(Combine(job.Workspace,"验收.txt"))!="CHECKED")throw new Exception("missing checked delivery");
                if(!job.StudySheets||!job.DeskTools||opted.StudySheets||!opted.DeskTools||
                   Directory.Exists(Combine(job.Workspace,"临时","资料附页"))||
                   Directory.GetFiles(Combine(job.Edition,"日文合刊")).Length!=6||
                   Directory.GetFiles(Combine(job.Workspace,"交付","zh-cn")).Length!=3||
                   Directory.GetFiles(Combine(job.Workspace,"原稿")).Length!=3)throw new Exception("supplement remains");
                if(job.Phase!="DONE"||string.Join(",",list)!="SCOPE,READ,DESIGN,LOCALIZE")throw new Exception("end");
                win.LoadExample(job);win.Screenshot(Combine(root,"done.png"));
                win.TestArtifacts(job,root);
                await Task.Delay(550);win.Screenshot(Combine(root,"links-and-tokens.png"));
                win.TestHistory(job);
                var summary=File.ReadAllText(UsageBook.Report(job.Dir));
                if(!summary.Contains("项目合计 1,140 tokens")||!summary.Contains("原文校对")||!summary.Contains("版面校对"))throw new Exception("usage receipt "+summary);
                job=await win.TestBoundary(job,root);
                await win.TestJump(job,root);
                var again=await engine.Boundary(Job.Read(job.Dir),"continue");
                again=await engine.Move(again,"approve");
                job=await engine.Move(again,"reopen");
                if(job.Phase!="REVIEW")throw new Exception("reopen");
                await win.TestSpaceManager();
                File.WriteAllText(Combine(root,"success.txt"),"Passed role overrides and persistence, optional third page, clickable results, multi-stage jump and cancellation, session standby, structured questions, same-session recovery, login prompts, sfx defaults, isolation, restoration, cover toggle, opt-in persistence, cumulative usage and missing usage, community topic and real WebView2 import, token increments, folding, mock account lookup, role routing, node history, rejected setup, single-turn confirmation without a capability question, stages, approval, edit, custom insert, separate text and layout review, scope rejection, stripped body-only delivery, completion, rollback confirmation, old receipt rejection, token preservation, reopen.");
                app.Shutdown(0);
            }catch(Exception e){File.WriteAllText(Combine(engine.Root,"failure.txt"),e.ToString());app.Shutdown(1);}
        };
        return app.Run(win);
    }
}
