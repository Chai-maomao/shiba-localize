namespace Shiba;
internal partial class Desk {
    readonly ComboBox models=new(){MinHeight=33,FontSize=13,Padding=new(9,6,4,5)};
    readonly ComboBox levels=new(){MinHeight=33,FontSize=13,Padding=new(9,6,4,5)};
    readonly Button signIn=IconButton("\uE77B","登录 Codex CLI",()=>{});
    readonly Dictionary<string,List<FeedRow>> logs=new();
    readonly Dictionary<string,string> draft=new();
    readonly Dictionary<string,string> streams=new();
    readonly Dictionary<string,string> progress=new();
    readonly Dictionary<string,string> tabs=new();
    ScrollViewer? output;
    StackPanel? streamPanel;
    TextBox? compose;
    readonly Dictionary<string,(int count,int total)> counts=new();
    ProgressBar? known;
    int painted;
    TextBox? liveText;
    TextBlock? stageDetail;
    string? visible;
    bool filling,checking;
    CancellationTokenSource? loginCts;
    static string Prefs=>Combine(Engine.Storage,"model.json");
    void ReadPreferences(){
        savedAuto=null;engine.Catalog=new();engine.Model=engine.Effort=null;engine.RoleModels=new();
        engine.Plan=AccountPlan.Unknown;engine.LoginKind="";engine.AutoRoute=false;
        if(engine.ReadApi())return;
        try{using var d=JsonDocument.Parse(File.ReadAllBytes(Prefs));engine.Model=d.RootElement.S("model");engine.Effort=d.RootElement.S("effort");engine.LoadRoles(d.RootElement.Get("roles"));if(d.RootElement.Get("auto").ValueKind is JsonValueKind.True or JsonValueKind.False)savedAuto=d.RootElement.Get("auto").GetBoolean();else if(engine.Model!="")savedAuto=false;}catch{}
    }
    StackPanel ControlsPanel(){
        ReadPreferences();
        models.SelectionChanged+=(_,_)=>{
            if(filling||models.SelectedItem is not string model)return;
            engine.Model=model;SetLevels(true);Remember();
        };
        levels.SelectionChanged+=(_,_)=>{
            if(filling||levels.SelectedItem is not string effort)return;
            engine.Effort=effort;Remember();
        };
        signIn.Click+=async(_,_)=>{
            if(loginCts!=null){loginCts.Cancel();return;}
            if(busy||checking||engine.ApiBroken)return;
            if(engine.ActiveApi!=null){await ChooseProvider(true);return;}
            if(ready&&MessageBox.Show(this,"将打开浏览器，重新登录本机 Codex CLI。是否继续？",Title,MessageBoxButton.YesNo)!=MessageBoxResult.Yes)return;
            using var cts=new CancellationTokenSource();loginCts=cts;
            apiSettings.IsEnabled=false;signIn.Content="取消登录";health.Text="请在浏览器完成登录";ready=false;if(start!=null)start.IsEnabled=false;
            try{await engine.Login(cts.Token);}
            catch(OperationCanceledException){}
            catch(Exception ex){MessageBox.Show(this,ex is DeskError?ex.Message:"登录没有完成，请重试。",Title);}
            finally{loginCts=null;await Check();}
        };
        foreach(var c in new[]{models,levels}){
            c.Resources[SystemColors.ControlBrushKey]=Brushes.White;
            c.MinHeight=28;c.BorderThickness=new(0);c.Background=Brushes.White;
            c.Padding=new(6,4,6,4);c.Foreground=ColorOf(Ink);c.FontSize=14;
        }
        models.ToolTip="来自当前 Codex CLI 的可用模型";
        levels.ToolTip="Reasoning effort，修改后在下一轮执行时生效";
        var t=T("模型",12,Gray,true);t.Margin=Gap(bottom:5);
        var e=T("推理强度",12,Gray,true);e.Margin=Gap(top:10,bottom:5);
        apiSettings.Click+=async(_,_)=>await ChooseProvider(false);
        apiSettings.ToolTip="自定义服务地址、API 密钥和模型。空闲时可切换。";
        foreach(var button in new[]{signIn,apiSettings}){
            button.Margin=Gap(top:12,bottom:4);button.FontSize=13;button.MinHeight=37;button.Padding=new(3,6,3,6);
        }
        ProviderLabel();
        engine.Activity=Activity;
        engine.ReportedStage=job=>{
            if(running?.Dir!=job.Dir)return;
            running=job;
            if(current?.Dir==job.Dir)current=job;
            if(job.Phase is not ("REVIEW" or "DONE"))Checkpoint(job,"running");
            Draw();
        };
        engine.StandbyChanged=(job,waiting)=>{
            if(waiting)Checkpoint(job,engine.WaitingForHtml?"html":"standby");
            else if(cancel?.IsCancellationRequested!=true)Checkpoint(job,"running");
            if(waiting){
                streams.Remove(job.Dir);progress.Remove(job.Dir);
                if(!rollbackPending)Notify(engine.WaitingForHtml?"校样已备好，点击查看。":engine.WaitingForAnswer?Engine.StageNames[job.Phase]+"有问题等你回复，点击查看。":"当前岗位正在待机，点击查看。");
            }
            Draw();
            if(waiting&&engine.WaitingForHtml&&received.Contains(job))ContinueWaiting();
        };
        engine.UsageTick=(job,total)=>{if(visible==job.Dir)totalDigits?.Set(total);};
        var p=Stack(RoutingPanel(Stack(t,Box(models,Paper,BorderColor,7,2),e,Box(levels,Paper,BorderColor,7,2))),Pair(signIn,apiSettings,7));p.Margin=Gap(top:5,bottom:3);
        return p;
    }
    void SaveAccountPreferences(){
        Directory.CreateDirectory(GetDirectoryName(Prefs)!);
        var tmp=Prefs+"-"+Guid.NewGuid().ToString("N")+".tmp";
        using(var f=new FileStream(tmp,FileMode.CreateNew,FileAccess.Write,FileShare.None))
            JsonSerializer.Serialize(f,new{model=engine.Model,effort=engine.Effort,auto=engine.AutoRoute,roles=engine.RoleModels});
        File.Move(tmp,Prefs,true);
    }
    bool Remember(){
        bool saved=true;
        try{SavePreferences();}catch{saved=false;health.ToolTip="本次选择可用，但无法写入本机偏好。";}
        if(running!=null)Activity(running,"设置","新会话"+(engine.AutoRoute?"按套餐分配":"默认使用 "+engine.Model+"　"+engine.Effort)+
            (engine.RoleModels.Count>0?"，其中 "+engine.RoleModels.Count+" 个岗位单独指定":"")+"。进行中的会话不变。");
        return saved;
    }
    void SetLevels(bool reset){
        var item=engine.Catalog.FirstOrDefault(m=>m.Id==engine.Model);if(item==null)return;
        filling=true;levels.ItemsSource=item.Levels;
        if(reset||!item.Levels.Contains(engine.Effort))engine.Effort=item.Default;
        levels.SelectedItem=engine.Effort;filling=false;
    }
    void Populate(){
        filling=true;levels.ItemsSource=null;models.ItemsSource=engine.Catalog.Select(m=>m.Id).ToArray();models.SelectedItem=engine.Model;filling=false;SetLevels(false);SyncRouting(true);
    }
    void Activity(Job j,string label,string msg){
        SideEvent(j,label,msg);
        NoteDeskEvent(j,label);
        if(label=="交接文件"&&msg is "整理" or "制页" or "分段" or "汉化" or "收尾")notices.Remove(j.Dir);
        if(label=="交接文件"&&j.Phase=="LOCALIZE"&&j.Part!="")msg+=" · "+j.Part;
        if(!logs.TryGetValue(j.Dir,out var feed))logs[j.Dir]=feed=new();
        if(label=="流式")streams[j.Dir]=Fields.Brief(msg,10000);
        else{
            if(label=="启动"){counts.Remove(j.Dir);if(running==j)reportUnit="";}
            if(label=="Codex"||label.StartsWith("Codex · ")){
                if(label=="Codex")streams.Remove(j.Dir);
                var report=System.Text.RegularExpressions.Regex.Match(msg,@"(?:页进度|已(?:通读|读|翻译|译|嵌字|校对|完成|核对|处理)(?:了)?(?=\s*[：:]?\s*[0-9]{1,5}\s*[/／]\s*[0-9]{1,5}\s*页))\s*[：:]?\s*([0-9]{1,5})\s*[/／]\s*([0-9]{1,5})(?![0-9])",System.Text.RegularExpressions.RegexOptions.RightToLeft);
                if(report.Success&&int.Parse(report.Groups[2].Value)>0&&int.Parse(report.Groups[1].Value)<=int.Parse(report.Groups[2].Value))
                {
                    progress[j.Dir]="模型报告　"+report.Groups[1].Value+" / "+report.Groups[2].Value+" 页";
                    counts[j.Dir]=(int.Parse(report.Groups[1].Value),int.Parse(report.Groups[2].Value));
                    if(running==j){reportUnit="pages";Checkpoint(j,"running");}
                }
                msg=System.Text.RegularExpressions.Regex.Replace(msg,@"(?m)^(?:READY|USER_ACTION|BLOCKED)\s*$","").Trim();
                if(msg.Length==0){streams.Remove(j.Dir);UpdateFeed(j);return;}

            }
            if(label=="计划"||label=="启动"||label=="错误"||label=="状态")progress[j.Dir]=Fields.Brief(msg.Split('\n')[0],140);
            if(label=="计划"){
                var n=System.Text.RegularExpressions.Regex.Match(msg,@"^([0-9]{1,5}) / ([0-9]{1,5}) 步");
                if(n.Success&&int.Parse(n.Groups[2].Value)>0&&int.Parse(n.Groups[1].Value)<=int.Parse(n.Groups[2].Value)){
                    counts[j.Dir]=(int.Parse(n.Groups[1].Value),int.Parse(n.Groups[2].Value));
                    if(running==j){reportUnit="steps";Checkpoint(j,"running");}
                }
            }
            if((label=="用量"||label=="计划")&&feed.Count>0&&feed[^1].label.EndsWith(label)){feed.RemoveAt(feed.Count-1);if(visible==j.Dir)painted=0;}
            if((label is "工具" or "派工" or "审校" or "进度" or "Codex")&&!engine.WaitingFor(j))Checkpoint(j,"running",true);
            Record(j,label,msg);
            if(engine.SendingCost is TurnStamp usage)usage.Saved=()=>Record(j,"本条用量",usage.Text);
            string sender=label=="Codex"?"Codex · "+RoleName(j):label;
            feed.Add(new($"{DateTime.Now:HH:mm:ss}   {sender}",Fields.Brief(msg,10000),engine.SendingCost,HistoryPath(j,j.Phase)));
            if(feed.Count>280){feed.RemoveRange(0,40);if(visible==j.Dir)painted=0;}
        }
        if(visible==j.Dir){
            UpdateFeed(j);
            if(stageDetail!=null)stageDetail.Text=progress.GetValueOrDefault(j.Dir,"");
            if(known!=null)SetProgress(j);
        }
    }
    void SetProgress(Job j){
        if(known==null)return;
        bool has=counts.TryGetValue(j.Dir,out var value);
        known.Visibility=has?Visibility.Visible:Visibility.Collapsed;
        if(has){known.Maximum=value.total;known.Value=value.count;}
    }
    static TextBox Selectable(string text,string color=Ink,int size=14){
        var view=new TextBox{IsReadOnly=true,TextWrapping=TextWrapping.Wrap,BorderThickness=new(0),
            Padding=new(0),Text=text,FontSize=size,Foreground=ColorOf(color),Background=Brushes.Transparent};
        TextBlock.SetLineHeight(view,size+7);return view;
    }
    void UpdateFeed(Job j){
        if(output==null||streamPanel==null||visible!=j.Dir)return;
        var tail=output.VerticalOffset>=output.ScrollableHeight-40;
        var feed=logs.GetValueOrDefault(j.Dir)??new();
        var panel=streamPanel;
        if(painted<=0||painted>feed.Count){panel.Children.Clear();painted=0;liveText=null;}
        if(liveText!=null&&(painted<feed.Count||!streams.ContainsKey(j.Dir))){panel.Children.Remove(liveText);liveText=null;}
        if(feed.Count==0&&!streams.ContainsKey(j.Dir)){
            panel.Children.Add(Info("模型回复显示在这里。点击工具活动可展开详情。"));
        }
        for(;painted<feed.Count;painted++){
            var (stamp,raw,cost,_)=feed[painted];string label=stamp[11..],time=stamp[..8];
            if(label=="交接文件"){panel.Children.Add(ArtifactLinks(j,feed[painted].journal,raw,time));continue;}
            if(label=="试排文件"&&GetFileName(raw)==raw){
                var path=Combine(j.Edition,"B","工作台校样",raw);
                var view=ButtonFor("查看本次未通过的试排  ↗",()=>ViewProof(null,path),false,true);
                view.IsEnabled=File.Exists(path);view.HorizontalAlignment=HorizontalAlignment.Left;
                panel.Children.Add(view);continue;
            }
            if(ToolRow(label)||label=="审校"&&raw.Contains("已记录，待核 0 项")){FoldTool(panel,label,time,raw);continue;}
            if(ModelLine(label)||label=="你"||cost!=null){
                var mine=label=="你";
                var lines=Stack(Speaker(label,time,raw,mine),mine?Selectable(raw):MessageText(MessageJob(j,feed[painted].journal,label),raw));
                if(cost!=null)StampView(lines,cost);
                var card=Box(lines,mine?Light:Paper,"Transparent",9,mine?12:4);
                card.HorizontalAlignment=mine?HorizontalAlignment.Right:HorizontalAlignment.Stretch;
                card.Margin=Gap(top:6,bottom:8,left:mine?44:0);
                panel.Children.Add(card);
            }else{
                var line=MessageText(MessageJob(j,feed[painted].journal,label),time+"    "+label+"    "+raw,label is "错误" or "工具提示" or "暂停" or "发送失败" or "试排未通过"?Rose:label=="计划"?Accent:Gray,13);
                line.Margin=new(4,3,6,3);panel.Children.Add(line);
            }
            MessageFolders(panel,j,label,raw,feed[painted].journal);
        }
        if(streams.TryGetValue(j.Dir,out var s)){
            if(liveText==null){liveText=Selectable("");liveText.Margin=new(4,8,4,7);panel.Children.Add(liveText);}
            liveText.Text=RoleName(j)+"　正在回复…\n"+s;
        }
        if(tail)output.ScrollToEnd();
    }
    void ShowTab(Job j,string key){
        tabs[j.Dir]=key;Draw();
    }
    UIElement Workspace(Job j,bool active){
        RestoreFeed(j);
        var tab=tabs.GetValueOrDefault(j.Dir,"工作动态");
        var dock=new DockPanel{Margin=Gap(10)};
        var header=new StackPanel{Orientation=Orientation.Horizontal,Margin=Gap(bottom:6)};
        foreach(var x in new[]{"工作动态","HTML 校样","任务文件"}){
            var b=ButtonFor(T(x,14,x==tab?Accent:Gray,x==tab),()=>ShowTab(j,x),false,true);
            b.Padding=new(13,5,13,5);b.MinHeight=33;b.Margin=Gap(right:5);
            if(x==tab)b.Background=ColorOf(Light);
            header.Children.Add(b);
        }
        totalDigits=new RollingTotal(UsageBook.Total(j.Dir));
        var prefix=T("项目累计",12,Gray);prefix.VerticalAlignment=VerticalAlignment.Center;prefix.Margin=Gap(right:6);
        var unit=T("tokens",12,Gray);unit.VerticalAlignment=VerticalAlignment.Center;unit.Margin=Gap(left:5);
        var meter=Row(prefix,totalDigits,unit);meter.HorizontalAlignment=HorizontalAlignment.Right;meter.Margin=Gap(right:6,bottom:6);
        var head=new DockPanel();DockPanel.SetDock(meter,Dock.Right);head.Children.Add(meter);head.Children.Add(header);
        DockPanel.SetDock(head,Dock.Top);dock.Children.Add(head);
        if(tab=="任务文件")dock.Children.Add(new ScrollViewer{Content=FileLinks(j,active),VerticalScrollBarVisibility=ScrollBarVisibility.Auto});
        else if(tab=="HTML 校样")dock.Children.Add(ProofPanel(j));
        else{
            bool sendable=!j.AtEnd&&j.Phase is "READ" or "DESIGN" or "SPLIT" or "LOCALIZE" or "MERGE";
            if(sendable){
                var editor=new TextBox{Text=draft.GetValueOrDefault(DraftKey(j),""),BorderThickness=new(0),Padding=new(4),FontSize=14,AcceptsReturn=true,
                    TextWrapping=TextWrapping.Wrap,VerticalScrollBarVisibility=ScrollBarVisibility.Auto,MinHeight=34,MaxHeight=90,VerticalContentAlignment=VerticalAlignment.Center};
                compose=editor;
                BindCommands(j,editor);
                var hint=T(engine.WaitingFor(j)?"回复"+RoleName(j)+"，继续原会话":"给"+RoleName(j)+"补充要求　Enter 发送，Shift+Enter 换行",13,Gray);
                editor.ToolTip="Ctrl+L 聚焦输入框，空白时按 ↑ 取回本岗上一条消息";
                if(j.DeskTools){
                    hint.Text=engine.WaitingFor(j)?"回复"+RoleName(j)+"，或输入 / 使用命令":"给"+RoleName(j)+"补充要求，输入 / 使用命令";
                    editor.ToolTip="Enter 发送，Shift+Enter 换行。输入 /s 或 /btw 展开侧边对话。";
                }
                hint.IsHitTestVisible=false;hint.Margin=Gap(left:7);
                var go=ButtonFor(engine.WaitingFor(j)?"回复并继续":active?"发送":"发送并继续",()=>_=Post(j,editor),true);go.IsEnabled=!busy||active;go.MinHeight=36;
                var field=Layer(editor,hint);field.Margin=Gap(right:7);
                void Sync(){draft[DraftKey(j)]=editor.Text;hint.Visibility=editor.Text.Length==0?Visibility.Visible:Visibility.Collapsed;go.IsEnabled=(!busy||active||j.DeskTools&&ParseQuick(editor.Text,out _,out _))&&(!string.IsNullOrWhiteSpace(editor.Text)||HasDrops(j));}
                editor.TextChanged+=(_,_)=>Sync();Sync();
                editor.PreviewKeyDown+=(_,e)=>{
                    if(e.Key==Key.Up&&editor.Text.Length==0&&Keyboard.Modifiers==ModifierKeys.None&&recentSent.TryGetValue(DraftKey(j),out var old)){
                        e.Handled=true;editor.Text=old;editor.CaretIndex=old.Length;
                    }
                    if(e.Key==Key.Enter&&Keyboard.Modifiers==ModifierKeys.None){e.Handled=true;if(go.IsEnabled)_=Post(j,editor);}
                };
                var pane=new DockPanel();DockPanel.SetDock(go,Dock.Right);pane.Children.Add(go);pane.Children.Add(field);
                var box=Box(j.DeskTools?WithDrops(j,pane,editor,Sync):pane,Paper,"#C7D9CF",10,7);box.Margin=Gap(top:8);
                DockPanel.SetDock(box,Dock.Bottom);dock.Children.Add(box);
            }
            painted=0;liveText=null;streamPanel=new StackPanel{Margin=new(5,4,9,6)};
            output=new ScrollViewer{Content=streamPanel,HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,VerticalScrollBarVisibility=ScrollBarVisibility.Auto};
            dock.Children.Add(ConversationFeed(j,output));UpdateFeed(j);
        }
        return dock;
    }
    bool posting;
    async Task Post(Job j,TextBox editor){
        string message=editor.Text.Trim();if(rollbackPending||j.AtEnd||current!=j||message==""&&!HasDrops(j))return;
        // Intercept before steer, wake, history writes and resume. Commands never reach a production agent.
        if(j.DeskTools&&ParseQuick(message,out var cmd,out var arg)){
            if(current!=j)return;
            if(cmd=="/s"&&arg.Length>4000){MessageBox.Show(this,"旁栏问题最多 4,000 字，请分段提问。",Title);return;}
            editor.Clear();
            await SideCommand(j,message);
            return;
        }
        if(posting)return;
        if(message.Length>16000){MessageBox.Show(this,"消息过长，请分段发送。",Title);return;}
        posting=true;
        Engine.Delivery? delivery=null;
        var key=DraftKey(j);
        var items=outbox.TryGetValue(key,out var attached)?attached.ToArray():[];
        try{
            if(!busy&&!ready){await Check();if(!ready||busy||current!=j||rollbackPending)return;}
            if(items.Length>0){
                if(!outbox.TryGetValue(key,out var pending)||!items.SequenceEqual(pending))return;
                delivery=engine.Attach(j,message,items);
            }
            string publicMessage=delivery?.Label??message;
            void Accept(){
                if(items.Length>0)RemoveSent(j,items);
                if(message!="")recentSent[key]=message;
                if(message==editor.Text.Trim()){
                    editor.Clear();
                    if(compose!=editor&&current?.Stage==j.Stage&&compose?.Text.Trim()==message)compose.Clear();
                }
            }
            if(busy){
                await engine.Steer(j,publicMessage);
                Accept();
                // Wake queues the message in the existing session. Send releases its bytes once accepted.
            }else{
                Accept();
                Activity(j,"你",publicMessage);
                posting=false;
                await ProcessJob(j,"resume",publicMessage);
                if(engine.Pending(delivery))RestoreUnsent(job:j);
            }
        }catch(Exception ex){
            engine.Release(delivery);
            Activity(j,"发送失败",ex is DeskError?ex.Message:"当前轮次已结束，请重新发送。");
        }
        finally{posting=false;}
    }
}
