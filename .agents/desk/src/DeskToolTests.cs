namespace Shiba;
internal partial class Desk {
    internal async Task TestDeskTools(Job j,string root){
        var was=ready;
        ready=true;
        LoadExample(j);
        await Task.Delay(100);
        if(Math.Abs(Width-Math.Min(SystemParameters.WorkArea.Width,1180))>1||
           Math.Abs(Height-Math.Min(SystemParameters.WorkArea.Height,850))>1)throw new Exception("new window size "+Width+"x"+Height);
        if(!j.DeskTools||compose==null)throw new Exception("no tools");
        var box=compose;
        var d=new DataObject();
        d.SetText("普通文字");
        if(PasteData(j,d))throw new Exception("paste text lost");
        var bmp=new BitmapImage(new Uri(Combine(root,"dummy.png")));
        d=new DataObject();d.SetImage(bmp);
        if(!PasteData(j,d)||!HasDrops(j))throw new Exception("clipboard bitmap");
        var item=outbox[DraftKey(j)].Single();
        if(!item.IsPicture||!item.Data.StartsWith("data:image/png;base64,"))throw new Exception("clipboard MIME");
        RemoveSent(j,[item]);
        if(HasDrops(j))throw new Exception("attachment removal");
        d=new DataObject();
        d.SetData("PNG",new MemoryStream(File.ReadAllBytes(Combine(root,"dummy.png"))),false);
        if(!PasteData(j,d))throw new Exception("clipboard PNG");
        var file=Combine(root,"extra-desk-test.txt");File.WriteAllText(file,"DOC-DATA-137");
        d=new DataObject();d.SetText("\""+file+"\"");
        if(!PasteData(j,d)||outbox[DraftKey(j)].Count!=2)throw new Exception("absolute path");
        if(HasDrops(j with{Phase="DESIGN"})||HasDrops(j with{Epoch="other"}))throw new Exception("stage leak");
        box.Text="/s";await Post(j,box);
        if(sideJob!=j||!HasDrops(j)||box.Text!="")throw new Exception("s popup");
        CloseSide(false);
        box.Text="/btw";await Post(j,box);
        if(sideJob!=j||!HasDrops(j))throw new Exception("btw popup");
        var thread=SideFor(j);
        await SideCommand(j,"/btw 现在的进度");
        if(thread.Rows.LastOrDefault()?.Text!="旁栏模拟回答")throw new Exception("side response "+thread.Rows.LastOrDefault()?.Text);
        await SideCommand(j,"/s 继续查询");
        if(thread.Rows.Count(x=>x.Text=="旁栏模拟回答")!=2||!HasDrops(j))throw new Exception("side followup");
        foreach(var command in new[]{"/status","/context","/cost","/usage","/model","/help"})await SideCommand(j,command);
        await Task.Delay(120);
        Screenshot(Combine(root,"sidebar.png"));
        CloseSide(false);
        ClearDrops(j);
        var delivery=engine.Attach(j,"attach-start",[item,DeskDrop.Load(file)]);
        var old=engine.Simulator;engine.Simulator=null;
        try{
            var result=await engine.Agent(j,delivery.Label,CancellationToken.None,roleRules:"测试附图").WaitAsync(TimeSpan.FromSeconds(8));
            if(result!="attach-ok"||engine.Pending(delivery))throw new Exception("attachment start");
            using var limit=new CancellationTokenSource(TimeSpan.FromSeconds(50));
            await engine.PrepareEditor(j,limit.Token);
            var split=await engine.Agent(j,"test-batches",limit.Token,roleRules:"测试附图");
            if(split!="parallel-done")throw new Exception("lettering workers "+split);
            var slips=Directory.GetFiles(Combine(j.Workspace,"回稿","嵌字"),"ok.md",SearchOption.AllDirectories);
            if(slips.Length!=3||!slips.Select(File.ReadAllText).ToHashSet().SetEquals(["run1-1","run1-2","run2-1"]))
                throw new Exception("parallel partial failure lost another batch");
        }finally{engine.Simulator=old;engine.Release(delivery);}
        ForgetSide(j);ready=was;
        if(sideThreads.ContainsKey(j.Dir))throw new Exception("side clear");
        File.WriteAllText(Combine(root,"tools-ok.txt"),"size, bitmap, PNG, text, explicit drop, scope, local, independent RPC /s + /btw, attachment RPC");
    }
    internal async Task TestDetails(Job j,string root){
        if(!j.DeskTools||compose==null)throw new Exception("missing composer");
        var list=TaskArtifacts(j);
        if(list.Length<4||list.Zip(list.Skip(1)).Any(x=>x.First.Edited<x.Second.Edited))throw new Exception("role order");
        var actions=FolderLinks(j,"本书「字体/」",true) as WrapPanel;
        if(actions?.Children.Count!=2||FolderLinks(j,@"D:\outside\目录\",false)!=null)throw new Exception("folder links");
        var info=await Task.Run(()=>LocalFacts(j));
        if(info.N is not {Total:3,Exported:3,Source:3,Layout:3,Inserts:3,Printed:3}||info.Read!=6)
            throw new Exception("progress "+info);
        if(info.N.Copy is not {Clear:3,Pending:0,Missing:0,Stale:0}||info.N.Art is not {Clear:3,Pending:0,Missing:0,Stale:0})
            throw new Exception("signoff count "+info.N);
        var checkPath=Combine(j.Workspace,"交付","zh-cn","002.jpg");
        var updated=File.GetLastWriteTimeUtc(checkPath);
        try{
            File.SetLastWriteTimeUtc(checkPath,updated.AddMinutes(1));
            var edited=await Task.Run(()=>SideNumbers(j));
            if(edited?.Art is not {Clear:2,Stale:1})throw new Exception("stale count "+edited?.Art);
        }finally{File.SetLastWriteTimeUtc(checkPath,updated);}
        var panel=DetailRows(j,info,true);
        var badge=Box(panel,Paper,BorderColor,8,12);badge.HorizontalAlignment=HorizontalAlignment.Right;badge.VerticalAlignment=VerticalAlignment.Top;
        badge.Margin=new(0,159,70,0);Grid.SetColumn(badge,1);
        deskGrid.Children.Add(badge);Screenshot(Combine(root,"progress-details.png"));deskGrid.Children.Remove(badge);
        var data=new DataObject();data.SetImage(new BitmapImage(new Uri(Combine(root,"dummy.png"))));
        PasteData(j,data);
        var snap=compose!;
        snap.Text="测试修改选字";
        await Task.Delay(60);Screenshot(Combine(root,"with-attachments.png"));
        if(!HasDrops(j))throw new Exception("missing paste");
        await Post(j,snap);
        if(HasDrops(j))throw new Exception("not sent");
    }
}
internal sealed partial class ReaderWindow {
    internal async Task TestRefresh(bool groups){
        if(refreshFace==null)throw new Exception("missing refresh button "+page);
        for(int i=0;i<80;i++){
            if(await web.ExecuteScriptAsync("!!document.getElementById('save')&&document.readyState==='complete'")=="true")break;
            await Task.Delay(80);
        }
        var hash=File.ReadAllBytes(page);
        if(groups)await web.ExecuteScriptAsync("fonts[0]='示例待选';draw();choose('A',0)");
        if(!await ReloadFaces())throw new Exception("font refresh "+state.Text);
        var check=groups
          ?"faces.length>0&&$('choose').open&&$('font-search')!==null&&fonts[0]==='示例待选'&&assigned[0]==='A'&&faces[0].samples[0].src.startsWith('data:image/')"
          :"$('families').options.length>0&&window.deskLiveRows.size>0";
        if(await web.ExecuteScriptAsync(check)!="true"||!hash.SequenceEqual(File.ReadAllBytes(page)))
            throw new Exception("font reload synthetic "+groups+" "+state.Text);
        if(groups)await web.ExecuteScriptAsync("$('choose').close();fonts[0]='';draw()");
    }
}
