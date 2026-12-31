namespace Shiba;

internal sealed partial class Engine {
    internal async Task ExerciseApi(string root,CancellationToken ct){
        if(TestStorage==null||ActiveApi==null||!ApiProfile.Local(new Uri(ActiveApi.BaseUrl)))throw new Exception("loopback only");
        var fake=new Job(Combine(root,"api-mock-job"),"READ","full",1);
        Directory.CreateDirectory(fake.Stage);Directory.CreateDirectory(fake.Workspace);
        if(await Agent(fake,"Reply OK.",ct)!="OK")throw new Exception("API primary");
        if(await Worker(fake with{Phase="LOCALIZE"},"嵌字",[],"Reply OK.",ct)!="OK")throw new Exception("API child");
    }
}
internal partial class Desk{
    internal async Task TestApiSettings(string root){
        if(!preview||Engine.TestStorage==null)throw new Exception("synthetic tests only");
        static void Require(bool value,string name){if(!value)throw new Exception("api "+name);}
        using(var ctx=new ApiContext("版面校对",_=>{},_=>{})){
            ctx.Bind("batch-review");
            await ctx.Run("模拟校对",_=>{
                string? Push(string op,string path,int frames=0)=>ctx.Result(
                    JsonSerializer.SerializeToElement(new{op,path,body=""}),"fixture",frames);
                for(int i=0;i<3;i++)Require(Push("view","示例"+i,3)==null,"premature handoff");
                Require(Push("blind","001, 002,003",3)==null,"handoff during blind read");
                Require(ctx.Status().Contains("12 张"),"counting grouped frames");
                Require(Push("compare","1,2,3",3)==null,"handoff before recording");
                Require(Push("record","2")==null,"handoff before other pages");
                Require(Push("record","1,003")!=null,"resuming normal handoff after last verdict");
                return Task.FromResult("OK");
            },()=>throw new Exception("unexpected API session"),CancellationToken.None);
        }
        static void Reject(Action test,string name){
            try{test();}catch(DeskError){return;}
            throw new Exception("api accepted "+name);
        }
        foreach(var invalid in new[]{"http://example.org/v1","https://a:b@host.test/v1","https://example.org/v1?auth=abc",
            "https://a.test/v1#fragment","https://example.org/v1/chat/completions","file:///C:/","localhost:3210","http://localhost.example.org"})
            Reject(()=>ApiProfile.Address(invalid),"invalid address");
        Require(ApiProfile.Address("https://example.org/v1/responses/")=="https://example.org/v1","address");
        Require(ApiProfile.Address("https://api.openai.com/")==ApiProfile.DefaultUrl,"official root");
        Require(ApiProfile.Address("http://[::1]:1234/v1/")=="http://[::1]:1234/v1","v6");
        const string key="mock_for_loopback_only_X79Wh", model="test-local-model";
        var prefs=File.ReadAllBytes(Prefs);
        var loopback=int.TryParse(Environment.GetEnvironmentVariable("SHIBA_TEST_API_PORT"),out int port)&&port is >1024 and <65536;
        var url=loopback?$"http://127.0.0.1:{port}/v1":"https://example.org/v1";
        ApiSettings Window()=>new(this,engine){ShowInTaskbar=false,WindowStartupLocation=WindowStartupLocation.Manual,Left=-2300,Top=-2100};
        Require(ApiProfile.Origin("https://EXAMPLE.org:443/v1")==ApiProfile.Origin("https://example.org/proxy"),"path changes");
        Require(ApiProfile.Origin("https://example.org/v1")!=ApiProfile.Origin("https://example.org.evil.invalid/v1"),"subdomain trick");
        Require(ApiProfile.Origin("https://example.org/v1")!=ApiProfile.Origin("https://example.org:444/v1"),"port");
        Require(ApiProfile.Origin("https://localhost/v1")!=ApiProfile.Origin("http://localhost/v1"),"scheme");
        int prompts=0;
        DispatcherOperation Answer(ApiSettings form,bool? answer,bool capture=false){
            return Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,new Action(()=>{
                var prompt=form.OwnedWindows.OfType<ApiKeyPrompt>().SingleOrDefault();
                if(prompt==null)return;
                prompts++;
                if(capture)CapturePrompt(prompt,"key-switch.png");
                (answer==true?prompt.Accept:prompt.Cancel).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            }));
        }
        ApiProfile? TryDraft(ApiSettings form,bool? answer,bool capture=false){
            int before=prompts;
            var reply=Answer(form,answer,capture);
            ApiProfile? result=null;
            try{result=form.Draft(true);}
            catch(DeskError e) when(answer==false&&e.Message.StartsWith("已取消")){}
            finally{reply.Abort();}
            Require(prompts==before+(answer.HasValue?1:0),"destination prompt count");
            Require((result==null)==(answer==false),"cancel before handoff");
            return result;
        }
        var box=Window();box.Show();
        Reject(()=>box.Draft(true),"empty remote key");
        box.Address.Text="https://example.org/v1";box.Secret.Password=key;box.Model.Text="studio/model-1";
        CapturePrompt(box,"api.png");
        box.Address.Clear();box.Address.Text="https://EXAMPLE.org:443/other/v1";
        Require(box.Secret.Password==key&&box.Model.Text=="studio/model-1"&&TryDraft(box,null)!.Key==key,"same origin paste");
        box.Address.Text="https://different.example.org/v1";
        Require(box.Secret.Password==key&&box.Model.Text=="studio/model-1","typed key retained");
        TryDraft(box,false,true);
        Require(box.Secret.Password==key&&!File.Exists(ApiProfile.FileName),"decline keeps input");
        Require(TryDraft(box,true)!.Key==key,"approve typed secret");
        box.Address.Text="https://different.example.org/compatible/v1";
        Require(TryDraft(box,null)!.Key==key,"only ask once");
        box.Address.Text="https://third.example.org/v1";
        TryDraft(box,false);
        box.Secret.Password="different_synthetic_key";
        Require(TryDraft(box,null)!.Key=="different_synthetic_key","new key bound to current provider");
        box.Address.Text="https://different.example.org/v1";
        TryDraft(box,false);
        box.Address.Text=url;box.Secret.Password=key;box.Model.Text=model;
        var profile=TryDraft(box,null)!;box.Close();
        Require(!File.Exists(ApiProfile.FileName),"cancel");
        var si=new ProcessStartInfo("synthetic");si.Environment["OPENAI_API_KEY"]="synthetic";
        profile.Configure(si,false);
        Require(!si.ArgumentList.Any(arg=>arg.Contains(key))&&!si.Environment.ContainsKey("OPENAI_API_KEY")&&
            si.Environment["SHIBA_DESK_API_KEY"]==key&&si.Environment["CODEX_HOME"]==Combine(Engine.Storage,"api-runtime"),"private child config");
        using(var doc=JsonDocument.Parse("{\"model\":\"test-local-model\",\"modelProvider\":\"openai\"}"))
            Reject(()=>ApiProfile.Verify(doc.RootElement,model),"wrong provider");
        using(var doc=JsonDocument.Parse("{\"model\":\"wrong\",\"modelProvider\":\"shiba_api\"}"))
            Reject(()=>ApiProfile.Verify(doc.RootElement,model),"wrong model");
        profile.Models=[model,"worker-test-model"];profile.Save();
        var cipher=File.ReadAllBytes(ApiProfile.FileName);
        Require(!Encoding.UTF8.GetString(cipher).Contains(key)&&ApiProfile.Load()?.Key==key,"protected storage");
        ReadPreferences();Populate();ProviderLabel();
        Require(engine.ActiveApi!=null&&!engine.AutoRoute&&engine.Model==model&&engine.RoleModels.Count==0&&
            byPlan.Visibility!=Visibility.Visible&&signIn.Content.ToString()=="切回 Codex","routing isolation");
        var restored=Window();restored.Show();
        Require(restored.Secret.Password==""&&TryDraft(restored,null)!.Key==key,"saved key");
        restored.Address.Text=url+"/alternate";
        Require(TryDraft(restored,null)!.Key==key&&restored.Model.Items.Count==2,"same service saved key");
        restored.Address.Text="https://different.example.org/v1";
        TryDraft(restored,false);
        Require(File.ReadAllBytes(ApiProfile.FileName).SequenceEqual(cipher),"cancel left encrypted file intact");
        Require(TryDraft(restored,true)!.Key==key&&TryDraft(restored,null)!.Key==key,"saved key approved only once");
        restored.Address.Text="http://localhost:8888/v1";restored.Reuse.IsChecked=false;
        Require(TryDraft(restored,null)!.Key=="","omit saved key for local model");restored.Close();
        engine.RoleModels["嵌字"]=new("worker-test-model","low");
        Require(Remember()&&ApiProfile.Load()!.Roles["嵌字"].Effort=="low","API role persistence");
        ReadPreferences();Populate();ProviderLabel();health.Text="自定义 API 已启用";Draw();Screenshot(Combine(root,"api-active.png"));
        var previousSource=source;source=Combine(root,"dummy.png");
        var dismiss=AnswerProduction(dialog=>{
            Screenshot(Combine(root,"start-api.png"),(FrameworkElement)dialog.Content);
            var tree=System.Windows.Markup.XamlWriter.Save(dialog.Details.Content);
            Require(tree.Contains(profile.Host)&&tree.Contains("服务商计费")&&!tree.Contains(key)&&!tree.Contains(url),"start API host only");
            PressChoice(dialog.Back);
        });
        await ChooseProduction();await dismiss;source=previousSource;
        if(loopback){
            string? mock=Rpc.TestFile;
            try{
                Rpc.TestFile=null;
                using var ct=new CancellationTokenSource(TimeSpan.FromSeconds(65));
                var local=new Engine(root);
                Require(local.ReadApi()&&local.ActiveApi!=null,"reload probe");
                Require(await local.SelectClient(await Engine.FindClients())==null&&local.SelectedCli!=null,"CLI without login");
                var connection=new ApiSettings(this,local){ShowInTaskbar=false,WindowStartupLocation=WindowStartupLocation.Manual,Left=-2200,Top=-2100};
                connection.Show();
                connection.Address.Text=url.Replace("127.0.0.1","localhost");
                int before=prompts;
                var decline=Answer(connection,false);
                await connection.Run(false);decline.Abort();
                Require(prompts==before+1&&connection.Feedback.Contains("已取消"),"no request on decline");
                var approve=Answer(connection,true);
                await connection.Run(false);approve.Abort();
                Require(prompts==before+2,"approved request");
                Require(connection.Model.Items.Contains(model)&&connection.Feedback.StartsWith("已获取"),"model list in form");
                var redundant=Answer(connection,null);
                await connection.Run(true);redundant.Abort();
                Require(prompts==before+2&&connection.Feedback.StartsWith("连接成功"),"probe in form "+connection.Feedback);
                CapturePrompt(connection,"api-confirmed.png");
                connection.Address.Text=url+"/block";connection.Secret.Password=key;connection.Model.Text=model;
                await connection.Run(false);
                Require(connection.Feedback.Contains("401")||connection.Feedback.Contains("鉴权失败"),"unauthorized");
                await connection.Run(true);
                Require(connection.Feedback.Contains("鉴权失败")&&!connection.Feedback.Contains(key),"unauthorized probe "+connection.Feedback);
                connection.Address.Text=url+"/redirect";connection.Secret.Password=key;connection.Model.Text=model;
                await connection.Run(false);
                Require(connection.Feedback.Contains("302")&&connection.Model.Text==model,"redirect");
                connection.Address.Text=url+"/local";connection.Secret.Clear();connection.Reuse.IsChecked=false;connection.Model.Text=model;
                await connection.Run(true);
                Require(connection.Feedback.StartsWith("连接成功"),"keyless loopback "+connection.Feedback);
                connection.Close();
                await local.ExerciseApi(root,ct.Token);
                File.WriteAllText(Combine(root,"api-probe.txt"),"Loopback GET, Responses, isolated agent and child succeeded.");
            }finally{Rpc.TestFile=mock;}
        }
        Require(prefs.SequenceEqual(File.ReadAllBytes(Prefs)),"account settings untouched");
        var commit=Window();
        var beforeSave=prompts;
        _=Dispatcher.BeginInvoke(DispatcherPriority.ApplicationIdle,new Action(()=>{
            var buttons=((DockPanel)commit.Content).Children.OfType<StackPanel>().Last();
            var controls=((Grid)buttons.Children[1]).Children.OfType<StackPanel>().Single();
            var save=controls.Children.OfType<Button>().Single(b=>b.Content.ToString()=="保存并启用");
            commit.Address.Text="https://changed.example.org/v1";
            var old=Answer(commit,false);save.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));old.Abort();
            Require(commit.IsVisible&&ApiProfile.Load()!.BaseUrl==url,"cancel save");
            var ask=Answer(commit,true);save.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));ask.Abort();
        }));
        Require(commit.ShowDialog()==true&&prompts==beforeSave+2,"confirmed save");
        var changed=ApiProfile.Load()!;
        Require(changed.BaseUrl=="https://changed.example.org/v1"&&changed.Key==key&&changed.Roles.Count==0,"new service selected");
        File.WriteAllText(Combine(root,"api-switch.txt"),"Retained typed and saved keys, cancellation and approval verified.");

        File.WriteAllBytes(ApiProfile.FileName,[1,2,3]);ReadPreferences();
        Require(engine.ApiBroken&&engine.ActiveApi==null&&engine.Model==null&&engine.RoleModels.Count==0,"unreadable profile");
        profile.Enabled=false;profile.Save();ReadPreferences();await engine.LoadFixture();SyncTest();Draw();
        Require(engine.ActiveApi==null&&!engine.ApiBroken&&engine.AutoRoute&&engine.RoleModels.Count==2&&
            engine.RoleModels.ContainsKey("整理")&&prefs.SequenceEqual(File.ReadAllBytes(Prefs)),"back to account");
        File.Delete(ApiProfile.FileName);ReadPreferences();await engine.LoadFixture();SyncTest();Draw();
        Require(engine.SavedApi==null,"forgotten");
    }
}
