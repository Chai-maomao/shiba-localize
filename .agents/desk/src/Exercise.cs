namespace Shiba;
internal partial class Desk {
    public void CheckCover(){
        if(coverOption?.IsChecked!=false)throw new Exception("default cover");
        if(sfxOption?.IsChecked!=true||!translateSfx)throw new Exception("sfx default");
        sfxOption.IsChecked=false;
        if(translateSfx||translateCover)throw new Exception("sfx independent");
        coverOption.IsChecked=true;
        mode="localize";Draw();
        if(!translateCover||coverOption?.IsChecked!=true||sfxOption?.IsChecked!=false)throw new Exception("cover toggle");
        mode="md";Draw();
        if(coverOption!=null||sfxOption!=null)throw new Exception("md options");
        mode="ja";Draw();
        if(coverOption!=null||sfxOption!=null)throw new Exception("ja options");
        mode="full";Draw();
        coverOption!.IsChecked=false;
        if(translateCover||translateSfx)throw new Exception("cover independent");
        sfxOption!.IsChecked=true;
        if(!translateSfx)throw new Exception("default not restored");
    }
    public void SyncTest(){health.Text=engine.SelectedCli?.Label+" 已登录";Populate();ProviderLabel();}
    public async Task Exercise(Job job,string root){
        var sim=engine.Simulator;
        engine.Simulator=null;
        Rpc.TestFile=Combine(root,"mock.py");
        var trace=new List<string>();
        engine.Activity+=(j,l,m)=>trace.Add(l);
        using var testStop=new CancellationTokenSource();cancel=testStop;
        busy=true;running=job;began=DateTime.Now;Draw();
        await engine.PrepareEditor(job,CancellationToken.None);
        var audit=await engine.Agent(job,"test-reviewers",CancellationToken.None).WaitAsync(TimeSpan.FromSeconds(55));
        if(audit!="reviewed"||trace.Count(x=>x=="派工")!=4)throw new Exception("review dispatch");
        var send=engine.Agent(job,"test",CancellationToken.None);
        for(int i=0;i<60&&!trace.Contains("流式")&&!send.IsCompleted;i++)await Task.Delay(100);
        if(!send.IsCompleted){
            await Task.Delay(450);
            if(known?.Value!=2||known.Maximum!=6)throw new Exception("page progress");
            Activity(job,"工具","嵌字 · 读取字库");
            Activity(job,"工具","嵌字 · 生成选字校样");
            await Task.Delay(120);
            Screenshot(Combine(root,"active.png"));
            if(compose==null)throw new Exception("missing editor");
            compose.Text="待发送的测试草稿";
            ToggleFocus(job);await Task.Delay(120);
            if(!focusJobs.Contains(job.Dir)||compose?.Text!="待发送的测试草稿")throw new Exception("focus draft");
            Screenshot(Combine(root,"focused.png"));
            ToggleFocus(job);await Task.Delay(100);
            if(focusJobs.Contains(job.Dir)||compose?.Text!="待发送的测试草稿")throw new Exception("unfocus draft");
            ShowTab(job,"任务文件");await Task.Delay(90);
            Screenshot(Combine(root,"terminal.png"));
            ShowTab(job,"工作动态");await Task.Delay(60);
            if(compose?.Text!="待发送的测试草稿")throw new Exception("tabs draft");
            await TestDetails(job,root);
        }
        var answer=await send.WaitAsync(TimeSpan.FromSeconds(8));
        Rpc.TestFile=null;engine.Simulator=sim;
        if(!trace.Contains("你")||!trace.Contains("流式")||!trace.Contains("Codex")||!answer.EndsWith("USER_ACTION"))throw new Exception("mock");
        busy=false;running=null;cancel=null;notices[job.Dir]="这一岗需要你确认。查看问题，保存答复后继续。";Draw();Screenshot(Combine(root,"chat.png"));
        var dest=Combine(job.Stage,"工作台校样");
        Directory.CreateDirectory(dest);
        foreach(var f in Directory.GetFiles(Combine(root,"sample"),"*",SearchOption.AllDirectories)){
            var copy=Combine(dest,GetRelativePath(Combine(root,"sample"),f));
            Directory.CreateDirectory(GetDirectoryName(copy)!);
            File.Copy(f,copy);
        }
        var reader=Combine(dest,"reader.html");
        if(TypeOf(reader)==null)throw new Exception("detection");
        int turns=0;
        engine.Simulator=(j,prompt)=>{
            if(j!=job||prompt!="帮我把这本漫画汉化一下。")throw new Exception("wrong job or extra context");
            turns++;
            if(turns==2)return Task.FromResult("请确认 工作台校样/grouped.html 的选字。\nUSER_ACTION");
            File.WriteAllText(Combine(j.Stage,"待确认.txt"),"工作台校样/"+(turns==1?"fonts.html":turns==2?"grouped.html":"reader.html"));
            return Task.FromResult("USER_ACTION");
        };
        await ProcessJob(job,"resume");
        async Task Resumed(int expected){
            for(int i=0;i<100&&(busy||turns<expected);i++)await Task.Delay(80);
            if(turns!=expected||busy)throw new Exception("unexpected resumes "+turns+" "+notices.GetValueOrDefault(job.Dir));
        }
        async Task<ReaderWindow> TestWindow(string path){
            var w=MakeReader(job,path);
            w.WindowStartupLocation=WindowStartupLocation.Manual;w.Left=-2900;w.Top=-2900;w.ShowInTaskbar=false;
            w.TestExports=Combine(root,"exports");w.Show();await w.LoadPage();
            return w;
        }
        if(await engine.Receive(job,reader,Combine(root,"sample","marks.json"))!="other")throw new Exception("wrong recipient");
        var fonts=Combine(dest,"fonts.html");
        var fontWindow=await TestWindow(fonts);
        await fontWindow.TestRefresh(false);
        await fontWindow.TestClick("save","","草稿");
        if(turns!=1||Directory.Exists(Combine(job.Stage,"用户反馈")))throw new Exception("draft sent");
        await fontWindow.TestClick("save","let f=document.getElementById('font-A');f.value='Test';f.dispatchEvent(new Event('input'));","已交回");
        await Resumed(2);
        fontWindow.Close();
        if(await engine.Receive(job,reader,Combine(root,"sample","marks.json"))!="other")throw new Exception("wrong recipient with inline proof");
        var grouped=await TestWindow(Combine(dest,"grouped.html"));
        await grouped.TestRefresh(true);
        await grouped.TestClick("save","fonts[0]='Test';draw();","已交回");
        await Resumed(3);
        grouped.Close();
        var page=await TestWindow(reader);
        if(!await page.TestReader())throw new Exception("reader not initialized");
        await page.TestSeed(File.ReadAllText(Combine(root,"sample","marks.json")));
        await page.TestClick("kr-export","","已交回");
        await Resumed(4);
        if(Directory.GetFiles(Combine(root,"exports"),"*.html").Length!=1)throw new Exception("missing HTML export");
        await page.TestClick("kr-json","document.getElementById('kr-menu').hidden=false;","无需重复");
        if(turns!=4||Directory.GetFiles(Combine(job.Stage,"用户反馈"),"*.json").Length!=3)throw new Exception("duplicate");
        page.Close();
        if(await engine.Feedback(job,reader,Combine(root,"sample","mismatch.json")))throw new Exception("revision accepted");
        if(await engine.Feedback(job,fonts,Combine(root,"sample","mismatch.json")))throw new Exception("bad fonts");
        engine.Simulator=sim;
        File.WriteAllText(Combine(root,"receipt-test.txt"),"Passed real WebView2 draft, save, grouped fonts, HTML/JSON export, auto-resume, duplicate and wrong recipient checks.");
    }
}
internal sealed partial class ReaderWindow {
    public async Task TestOverflow(){
        for(int i=0;i<80;i++){
            await Task.Delay(100);
            if(await web.ExecuteScriptAsync("!!document.getElementById('trial') && !!document.querySelector('article[style*=outline]')")=="true")return;
        }
        throw new Exception("missing overflowing row");
    }
    public async Task TestSeed(string text){
        var script="(()=>{const d="+text+";localStorage.setItem('koharu-review:1:'+d.bookId+':'+d.revision,JSON.stringify(d.marks));})()";
        await web.ExecuteScriptAsync(script);
        web.Reload();
        for(int i=0;i<100;i++){
            await Task.Delay(80);
            if(await web.ExecuteScriptAsync("window.koharuReview?.count")== "1")return;
        }
        throw new Exception("marks not loaded");
    }
    public async Task TestClick(string id,string prepare,string expected){
        for(int i=0;i<80;i++){
            await Task.Delay(80);
            if(await web.ExecuteScriptAsync("!!document.getElementById('"+id+"')")=="true")break;
        }
        var js="(()=>{"+prepare+"const b=document.getElementById('"+id+"');b.scrollIntoView();const r=b.getBoundingClientRect();return [r.left+r.width/2,r.top+r.height/2]})()";
        var coords=JsonSerializer.Deserialize<double[]>(await web.ExecuteScriptAsync(js))!;
        state.Text="click";
        foreach(var type in new[]{"mousePressed","mouseReleased"})
            await web.CoreWebView2.CallDevToolsProtocolMethodAsync("Input.dispatchMouseEvent",JsonSerializer.Serialize(new{type,x=coords[0],y=coords[1],button="left",clickCount=1}));
        for(int i=0;i<100;i++){
            await Task.Delay(80);
            if(state.Text.Contains(expected))return;
        }
        throw new Exception("click "+id+" "+state.Text);
    }
}
