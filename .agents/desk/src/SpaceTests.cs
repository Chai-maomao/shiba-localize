namespace Shiba;
internal partial class Desk {
    internal async Task TestSpaceManager(){
        if(!preview)throw new InvalidOperationException();
        static void Check(bool ok,string label){if(!ok)throw new Exception("space manager: "+label);}
        var jobs=Combine(engine.Root,"storage-fixture",".cast-jobs");
        var key=Guid.NewGuid().ToString("N");var dir=Combine(jobs,key);
        string Put(string relative,string text="mock"){
            var path=Combine(dir,relative);Directory.CreateDirectory(GetDirectoryName(path)!);
            File.WriteAllText(path,text);return path;
        }
        Put("status.json","{\"phase\":\"DONE\",\"version\":1,\"mode\":\"full\"}");
        Put(".desk-name","模拟任务 · 山间车站");
        var source=Combine(engine.Root,"storage-fixture","source.png");
        File.WriteAllText(source,"outside");Put("source.txt",source);
        var work=@"v001\对象一\C\临时\汉化工作区\";
        var temp=work+@"临时\";
        var compare=Put(temp+@"同页对照-0123456789ab\001.png",new string('a',16100));
        var old=Put(@"回退存档\旧版\v001\B\pages\001.png");
        var history=Put(@"回退存档\旧版\.desk-001-LOCALIZE.jsonl");
        var edit=Put(work+@"工程\001.json","hand edited");
        var delivery=Put(work+@"交付\zh-cn\001.png","output");
        var auth=Put(temp+@"Codex\主编\授权.json");
        var proof=Put(work+@"工作台校样\选字01.html");
        var raw=Put(@"A\原稿\001.jpg");
        var inside=Put(temp+@"资料附页\001.jpg");
        var waiting=Put("unknown.md");
        SpaceSnapshot Scan(string? active=null)=>TaskSpace.Scan(jobs,active,default).Tasks.Single();
        var snap=Scan();
        SpaceKind Kind(string path)=>snap.Files.Single(f=>f.Name==GetRelativePath(dir,path)).Kind;
        Check(Kind(raw)==SpaceKind.Inputs&&Kind(delivery)==SpaceKind.Output&&Kind(inside)==SpaceKind.Temporary,"work and original");
        Check(Kind(old)==SpaceKind.Rollback&&Kind(history)==SpaceKind.Keep&&Kind(auth)==SpaceKind.Keep&&Kind(edit)==SpaceKind.Editing,"protected");
        Check(Kind(compare)==SpaceKind.Preview&&Kind(proof)==SpaceKind.Proof&&Kind(waiting)==SpaceKind.Keep,"categories");
        var previewChoice=new[]{new SpaceSelection(snap,snap.Files.Where(f=>f.Kind==SpaceKind.Preview).ToArray())};
        var important=new[]{new SpaceSelection(snap,snap.Files.Where(f=>f.Kind==SpaceKind.Editing).ToArray())};
        try{TaskSpace.Clear(jobs,important,null,false);throw new Exception("missing confirmation");}catch(DeskError){}
        Check(Scan(dir).Locked&&TaskSpace.Clear(jobs,important,dir,true).Count==0,"active");
        Directory.CreateDirectory(Combine(dir,".busy"));
        Check(Scan().Locked&&TaskSpace.Clear(jobs,previewChoice,null,false).Count==0,"locked");
        Directory.Delete(Combine(dir,".busy"),false);
        File.AppendAllText(edit," changed");
        Check(TaskSpace.Clear(jobs,important,null,true).Count==0&&File.Exists(edit),"modified");
        var forged=new[]{new SpaceSelection(snap,[new(@"..\source.png",SpaceKind.Temporary,7,0,0)])};
        Check(TaskSpace.Clear(jobs,forged,null,true).Count==0&&File.Exists(source),"outside");
        var ui=new SpaceManager(this,jobs,key,()=>null,()=>false,(_,_)=>{}){
            WindowStartupLocation=WindowStartupLocation.Manual,Left=-2700,Top=-2400,ShowInTaskbar=false};
        ui.Show();
        try{
            for(int n=0;n<100&&ui.LoadedScan==null;n++)await Task.Delay(20);
            await ui.LoadedScan!;
            Check(ui.Options.Count==8&&!ui.clean.IsEnabled&&ui.Selected().Length==0,"no default selection");
            ui.quick.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            Check(ui.Selected().Single().Files.Single().Kind==SpaceKind.Preview,"previews only");
            ui.Options[SpaceKind.Editing].IsChecked=true;
            ui.Options[SpaceKind.Output].IsChecked=true;
            CapturePrompt(ui,"space.png");
            Exception? issue=null;
            _=Dispatcher.BeginInvoke(DispatcherPriority.Loaded,new Action(()=>{
                var confirm=Application.Current.Windows.OfType<SpaceReview>().Single();
                try{
                    Check(!confirm.Accept.IsEnabled,"dangerous default");
                    confirm.Phrase.Text="确认";Check(!confirm.Accept.IsEnabled,"partial input");
                    confirm.Phrase.Text="确认清理";Check(confirm.Accept.IsEnabled,"typed confirmation");
                    confirm.Phrase.Text="";Check(!confirm.Accept.IsEnabled,"cleared confirmation");
                    CapturePrompt(confirm,"space-confirm.png");
                }catch(Exception e){issue=e;}finally{confirm.Back.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));}
            }));
            ui.clean.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            if(issue!=null)throw issue;
            Check(!ui.Changed&&File.Exists(edit)&&File.Exists(delivery)&&File.Exists(compare),"cancel");
            var extra=Put(temp+@"同页对照-0123456789ab\002.png","new");
            var res=TaskSpace.Clear(jobs,previewChoice,null,false);
            Check(res.Count==1&&res.Bytes==16100&&!File.Exists(compare)&&File.Exists(extra),"only confirmed files");
            var approved=ui.Selected().Single();
            var edits=new SpaceSelection(approved.Scan,approved.Files.Where(f=>f.Kind==SpaceKind.Editing).ToArray());
            Check(TaskSpace.Clear(jobs,[edits],null,true).Count==1&&!File.Exists(edit),"confirmed edit in fixture");
            Check(new[]{raw,delivery,proof,history,old,auth,waiting,source,inside}.All(File.Exists),"side effects");
        }finally{ui.Close();}
    }
}
