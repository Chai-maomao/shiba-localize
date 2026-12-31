namespace Shiba;

// The App owns the conversation and its models. The desktop only opens an
// official deep link and follows the normal job status shared by both UIs.
internal static class AppHandoff {
    internal static string Prompt(Job job){
        if(!job.AppBase||!Guid.TryParseExact(job.Id,"N",out _))throw new DeskError("任务号不可用。");
        var command="python -B -X utf8 .agents/skills/koharu-lettering-zh/scripts/cast_flow.py ";
        var target=" .cast-jobs/"+job.Id+" --next";
        if(job.Phase!="SCOPE")
            return "请在本对话接续已登记的任务，沿用已派岗位和当前进度，先执行\n"+command+"status"+target;
        return "加载柴猫猫汉化工作流，你是基座。请接手已登记的任务，按 Codex 直聊流程为各岗新开独立侧栏对话，后续消息发回原岗。"+
            "在 App 内完成调度，不另建任务。先执行\n"+command+"app"+target;
    }
    internal static Uri? Link(string root,Job job){
        if(!job.AppBase)return null;
        if(Guid.TryParseExact(job.AppThread,"D",out var id)&&id!=Guid.Empty)
            return new Uri("codex://threads/"+id.ToString("D"));
        if(job.Phase!="SCOPE")return null; // No second dispatcher for work already in progress.
        return new Uri("codex://new?path="+Uri.EscapeDataString(GetFullPath(root))+
            "&prompt="+Uri.EscapeDataString(Prompt(job)));
    }
}

internal partial class Desk {
    string? appProofTab;
    string? appLaunchError;
    async Task BeginApp(){
        if(busy||rollbackPending||current!=null)return;
        if(source==""){error="请先选择原稿。";Draw();return;}
        busy=true;error="";appLaunchError=null;Draw();
        try{
            var job=await engine.Start(source,mode,translateCover,translateSfx,appBase:true);
            current=job;translateCover=false;translateSfx=true;source="";
            OpenAppJob(job);
        }catch(Exception ex){
            error=ex is DeskError?ex.Message:"登记任务失败，请检查原稿路径和 Python 环境。";
        }finally{busy=false;Draw();}
    }
    void OpenAppJob(Job job){
        appLaunchError=null;
        try{
            var latest=Job.Read(job.Dir);
            if(current?.Dir==job.Dir)current=latest;
            var url=AppHandoff.Link(engine.Root,latest);
            if(url==null||preview)return;
            using var launcher=Process.Start(new ProcessStartInfo(url.AbsoluteUri){UseShellExecute=true});
        }catch{
            appLaunchError=job.Dir;
        }
    }
    void RefreshAppJob(){
        if(current is not {AppBase:true} job||busy||!IsVisible||WindowState==WindowState.Minimized)return;
        try{
            var latest=Job.Read(job.Dir);
            if(!latest.AppBase||latest==job)return;
            current=latest;appLaunchError=null;Draw();
        }catch(IOException){}catch(JsonException){}catch(UnauthorizedAccessException){}catch(DeskError){}
    }
    void AppPage(Job job,StackPanel body){
        var pending=job.Phase=="SCOPE"&&job.AppThread=="";
        var title=pending?"待发送":job.Phase=="DONE"?"任务已完成":job.Progress;
        var tip=job.Phase switch{
            "SCOPE" when pending=>"在 App 新对话中点「发送」开始。已发送时不用再开对话。",
            "SCOPE"=>"已记录基座对话。准备进度和消息请在 App 中查看。",
            "REVIEW"=>"可在下方编辑人物稿。保存后，请回基座对话确认定稿。",
            "DONE"=>"在下方查看交付文件。对话和用量记录保留在 Codex App。",
            _=>"这里自动同步阶段。派工、答复和模型设置由 Codex App 管理。"
        };
        var panel=Stack(T("Codex App   ·   "+title,18,Accent,true),Info(tip));
        if(appLaunchError==job.Dir)panel.Children.Add(Info("未能打开 Codex App。请复制指令，在 App 的「"+engine.Root+"」项目中发送。",true));
        else if(!pending&&job.AppThread==""&&job.Phase!="DONE")
            panel.Children.Add(Info("未收到会话链接，请回到原基座对话继续。"));
        body.Children.Add(Box(panel,Light,"Transparent",10,14));
        var actions=new WrapPanel{Margin=Gap(top:10)};
        if(AppHandoff.Link(engine.Root,job)!=null){
            var open=IconButton("\uE8A7",pending?"重新打开草稿":"返回基座对话",()=>{OpenAppJob(job);Draw();},true);
            open.Margin=Gap(right:10,bottom:5);actions.Children.Add(open);
        }
        if(job.Phase!="DONE"){
            var copy=ButtonFor(pending?"复制启动指令":"复制接续指令",()=>{
                try{Clipboard.SetText(AppHandoff.Prompt(Job.Read(job.Dir)));Notify("已复制，请在 Codex App 中发送。");}
                catch{MessageBox.Show(this,"未能复制指令，请刷新后重试。",Title);}
            });
            copy.Margin=Gap(bottom:5);actions.Children.Add(copy);
        }
        body.Children.Add(actions);
        bool proofs=appProofTab==job.Dir&&job.Version>0;
        Button Tab(string label,bool selected,Action click){
            var b=ButtonFor(label,click,false,true);b.Margin=Gap(right:5);
            if(selected){b.Background=ColorOf(Light);b.Foreground=ColorOf(Accent);b.FontWeight=FontWeights.SemiBold;}
            return b;
        }
        var tabs=Row(Tab("任务文件",!proofs,()=>{appProofTab=null;Draw();}));
        if(job.Version>0)tabs.Children.Add(Tab("HTML 校样",proofs,()=>{appProofTab=job.Dir;Draw();}));
        tabs.Margin=Gap(top:8,bottom:6);body.Children.Add(tabs);
        var dock=new DockPanel();
        DockPanel.SetDock(body,Dock.Top);dock.Children.Add(body);
        if(proofs)dock.Children.Add(ProofPanel(job));
        else dock.Children.Add(new ScrollViewer{Content=GroupedFiles(job,true),VerticalScrollBarVisibility=ScrollBarVisibility.Auto,
            HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled});
        page.Content=dock;
    }
}
