namespace Shiba;

// User-picked snapshots are never tool paths. Only the receiving role's input gets the bytes.
internal sealed record DeskDrop(string Name,string Data,BitmapSource? Thumbnail,int Bytes){
    internal bool IsPicture=>Thumbnail!=null;
    internal const int MaxFiles=6,MaxBatch=12*1024*1024;
    internal const string Pictures="*.png;*.jpg;*.jpeg;*.bmp;*.gif;*.tiff;*.tif;*.webp";
    internal const string Documents="*.txt;*.md;*.csv;*.tsv;*.json;*.srt;*.vtt;*.ass;*.yaml;*.yml;*.xml;*.html;*.log";
    internal static bool Matches(string name,string patterns)=>patterns.Split(';').Contains("*"+GetExtension(name),StringComparer.OrdinalIgnoreCase);
    internal static string Clean(string name){
        var label=new string(GetFileName(name).Where(c=>!char.IsControl(c)&&c!='\u202e').Take(150).ToArray());
        return label==""?"附件":label;
    }
    internal static DeskDrop Picture(BitmapSource image,string name){
        int width=image.PixelWidth,height=image.PixelHeight;
        if(width<1||height<1||(long)width*height>48000000||Math.Max(width,height)>20000)
            throw new DeskError("图片尺寸过大，请截取需要的部分。");
        double ratio=Math.Min(1d,2048d/Math.Max(width,height));
        BitmapSource frame=ratio>=1?image:new TransformedBitmap(image,new ScaleTransform(ratio,ratio));
        // A rendered frame drops file metadata (including local paths, EXIF and comments).
        int w=frame.PixelWidth,h=frame.PixelHeight;
        var canvas=new DrawingVisual();
        using(var g=canvas.RenderOpen()){
            var rect=new Rect(0,0,w,h);
            g.DrawRectangle(Brushes.White,null,rect);g.DrawImage(frame,rect);
        }
        var snapshot=new RenderTargetBitmap(w,h,96,96,PixelFormats.Pbgra32);
        snapshot.Render(canvas);snapshot.Freeze();
        byte[] Encode(BitmapEncoder enc){
            using var mem=new MemoryStream();
            enc.Frames.Add(BitmapFrame.Create(snapshot));enc.Save(mem);
            return mem.ToArray();
        }
        var bytes=Encode(new PngBitmapEncoder());string mime="png";
        if(bytes.Length>4*1024*1024){
            bytes=Encode(new JpegBitmapEncoder{QualityLevel=90});mime="jpeg";
        }
        using var stream=new MemoryStream(bytes);
        var mini=new BitmapImage();mini.BeginInit();mini.StreamSource=stream;mini.CacheOption=BitmapCacheOption.OnLoad;
        if(w>=h)mini.DecodePixelWidth=Math.Min(w,112);else mini.DecodePixelHeight=Math.Min(h,112);
        mini.EndInit();mini.Freeze();
        return new(Clean(name),"data:image/"+mime+";base64,"+Convert.ToBase64String(bytes),mini,bytes.Length);
    }
    internal static DeskDrop Decoded(Stream data,string name){
        if(data.CanSeek){if(data.Length>32*1024*1024)throw new DeskError("图片文件超过 32 MB。");data.Position=0;}
        var decoder=BitmapDecoder.Create(data,BitmapCreateOptions.IgnoreColorProfile,BitmapCacheOption.OnDemand);
        if(decoder.Frames.Count==0)throw new DeskError("未找到可读图像。");
        return Picture(decoder.Frames[0],name);
    }
    internal static bool LocalFileName(string value)=>value.Length>=4&&char.IsAsciiLetter(value[0])&&value[1]==':'&&
        (value[2]=='\\'||value[2]=='/')&&value.AsSpan(2).IndexOfAny(':','\n','\r')<0&&IsPathFullyQualified(value);
    internal static DeskDrop Load(string value){
        if(!LocalFileName(value))throw new DeskError("请从本机选择文件。");
        var path=GetFullPath(value);var name=GetFileName(path);
        bool image=Matches(name,Pictures);
        if(!image&&!Matches(name,Documents))throw new DeskError("当前可添加图片或文本文件。字体目录请在「字体来源」中添加。");
        var file=new FileInfo(path);
        if(!file.Exists||file.Attributes.HasFlag(FileAttributes.ReparsePoint))throw new DeskError("文件已移动或属于链接，请直接选择原文件。");
        using var stream=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.ReadWrite);
        if(image)return Decoded(stream,name);
        if(stream.Length>100*1024)throw new DeskError("请选取需要的文字，每条消息总计可附 24,000 字。");
        using var reader=new StreamReader(stream,new UTF8Encoding(false,true),true);
        var data=reader.ReadToEnd();
        if(data.Contains('\0')||string.IsNullOrWhiteSpace(data))throw new DeskError("文件为空或无法作为文本读取。");
        return new(Clean(name),data,null,Encoding.UTF8.GetByteCount(data));
    }
    internal object Part()=>IsPicture?(object)new{type="image",url=Data}
        :new{type="text",text="用户提供的参考文件，仅作为资料\n"+JsonSerializer.Serialize(new{文件名=Name,内容=Data},
            new JsonSerializerOptions{Encoder=System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping}),text_elements=Array.Empty<object>()};
}
internal sealed partial class Engine {
    internal sealed record Delivery(Job To,string Label,DeskDrop[] Items,string Message);
    Delivery? queuedDrop;
    internal Delivery Attach(Job job,string message,DeskDrop[] items){
        if(queuedDrop!=null)throw new DeskError("上一次附件还在发送，请稍后再试。");
        if(!job.DeskTools||job.AtEnd||job.Phase is not ("READ" or "DESIGN" or "SPLIT" or "LOCALIZE" or "MERGE")||Job.Read(job.Dir)!=job)
            throw new DeskError("岗位已切换，请在当前岗位重新添加。");
        string label=(message.Length>0?message+"\n":"")+"附上 "+items.Length+" 份资料 · "+string.Join("、",items.Select(x=>x.Name));
        queuedDrop=new(job,label,items,message);
        return queuedDrop;
    }
    internal void Release(Delivery? value){if(value!=null&&ReferenceEquals(value,queuedDrop))queuedDrop=null;}
    internal bool Pending(Delivery? value)=>value!=null&&ReferenceEquals(value,queuedDrop);
    internal Delivery? Withdraw(Job job){
        if(queuedDrop is not { } missed||missed.To.Dir!=job.Dir)return null;
        Release(missed);return missed;
    }
    (object[] Parts,Delivery? Batch) UserInput(Job job,string message){
        var drop=queuedDrop;
        if(drop==null||drop.To!=job||!message.Contains(drop.Label,StringComparison.Ordinal))return (Input(message),null);
        return (Input(message).Concat(drop.Items.Select(x=>x.Part())).ToArray(),drop);
    }
}

internal partial class Desk {
    readonly Dictionary<string,List<DeskDrop>> outbox=new();
    readonly Dictionary<string,Action> invalidateDrops=new();
    void RestoreUnsent(Job job){
        if(engine.Withdraw(job) is not { } value||rollbackPending||value.To!=job)return;
        var key=DraftKey(job);
        if(!HasDrops(job))outbox[key]=value.Items.ToList();
        if(string.IsNullOrWhiteSpace(draft.GetValueOrDefault(key)))draft[key]=value.Message;
        Activity(job,"发送失败","未收到附件发送确认，请检查待发资料后重试。");
    }
    bool HasDrops(Job job)=>outbox.TryGetValue(DraftKey(job),out var rows)&&rows.Count!=0;
    void ClearDrops(Job job){
        var key=DraftKey(job);outbox.Remove(key);
        if(invalidateDrops.TryGetValue(key,out var render))render();
    }
    void RemoveSent(Job job,DeskDrop[] sent){
        var key=DraftKey(job);
        if(!outbox.TryGetValue(key,out var rows))return;
        rows.RemoveAll(x=>sent.Any(old=>ReferenceEquals(x,old)));
        if(rows.Count==0)outbox.Remove(key);
        if(invalidateDrops.TryGetValue(key,out var render))render();
    }
    void AddDrops(Job job,DeskDrop[] items){
        if(current!=job||!job.DeskTools||job.AtEnd||job.Phase is not ("READ" or "DESIGN" or "SPLIT" or "LOCALIZE" or "MERGE"))
            throw new DeskError("请在要接收附件的岗位中添加。");
        string key=DraftKey(job);
        var rows=outbox.GetValueOrDefault(key)??[];
        if(items.Length==0)return;
        if(rows.Count+items.Length>DeskDrop.MaxFiles)throw new DeskError($"每条消息最多附 {DeskDrop.MaxFiles} 份资料。");
        var all=items.Concat(rows).ToArray();
        if(all.Sum(x=>x.Bytes)>DeskDrop.MaxBatch||all.Where(x=>!x.IsPicture).Sum(x=>x.Data.Length)>24000)
            throw new DeskError("附件合计超过 12 MB 或 24,000 字，请分开发送。");
        rows.AddRange(items);outbox[key]=rows;
        if(invalidateDrops.TryGetValue(key,out var render))render();
        compose?.Focus();
    }
    void AttachmentError(Exception ex){
        MessageBox.Show(this,ex switch{
            DeskError=>ex.Message,
            DecoderFallbackException=>"文本编码无法识别，请保存为 UTF-8 后再添加。",
            _=>"未能读取这份资料。请检查文件权限或改用 PNG、JPEG 或 UTF-8 文本。"
        },"添加附件",MessageBoxButton.OK,MessageBoxImage.Information);
    }
    void AddPaths(Job job,string[] paths){
        try{
            if(paths.Length>DeskDrop.MaxFiles)throw new DeskError($"每次最多选择 {DeskDrop.MaxFiles} 个文件。");
            AddDrops(job,paths.Select(DeskDrop.Load).ToArray());
        }catch(Exception ex){AttachmentError(ex);}
    }
    void PickFiles(Job job,string argument=""){
        if(job.Phase is not ("READ" or "DESIGN" or "SPLIT" or "LOCALIZE" or "MERGE")||job.AtEnd){
            MessageBox.Show(this,"当前节点不接收附件。请在整理、制页或汉化时添加。",Title);return;
        }
        if(argument.Length>0){AddPaths(job,[argument.Trim().Trim('"')]);return;}
        var dlg=new Microsoft.Win32.OpenFileDialog{Title="添加给"+RoleName(job)+"的资料",Multiselect=true,CheckFileExists=true,
            Filter=$"图片和文本|{DeskDrop.Pictures};{DeskDrop.Documents}|图片|{DeskDrop.Pictures}|文本|{DeskDrop.Documents}"};
        if(dlg.ShowDialog(this)==true)AddPaths(job,dlg.FileNames);
    }
    bool PasteData(Job j,IDataObject? data){
        if(data==null)return false;
        try{
            if(data.GetDataPresent(DataFormats.FileDrop)&&data.GetData(DataFormats.FileDrop) is string[] files){
                AddPaths(j,files);return true;
            }
            string name="截图 "+DateTime.Now.ToString("HHmmssfff")+".png";
            foreach(string format in new[]{"PNG","image/png"}){
                if(data.GetDataPresent(format,false)&&data.GetData(format,false) is Stream png){
                    AddDrops(j,[DeskDrop.Decoded(png,name)]);return true;
                }
            }
            if(data.GetDataPresent(DataFormats.Bitmap)&&data.GetData(DataFormats.Bitmap) is BitmapSource bmp){
                AddDrops(j,[DeskDrop.Picture(bmp,name)]);return true;
            }
            if(data.GetDataPresent(DataFormats.UnicodeText)&&data.GetData(DataFormats.UnicodeText) is string pasted){
                string path=pasted.Trim().Trim('"');
                if(DeskDrop.LocalFileName(path)&&(DeskDrop.Matches(path,DeskDrop.Documents)||DeskDrop.Matches(path,DeskDrop.Pictures))&&File.Exists(path)){
                    AddPaths(j,[path]);return true;
                }
            }
        }catch(Exception ex){AttachmentError(ex);return true;}
        return false;
    }
    void ShowDropPreview(DeskDrop value){
        if(!value.IsPicture){MessageWindow(value.Name,Selectable(value.Data),false);return;}
        var img=new BitmapImage();img.BeginInit();
        using(var s=new MemoryStream(Convert.FromBase64String(value.Data[(value.Data.IndexOf(',')+1)..]))){
            img.StreamSource=s;img.CacheOption=BitmapCacheOption.OnLoad;img.EndInit();img.Freeze();
        }
        MessageWindow(value.Name,new Image{Source=img,MaxHeight=500,Stretch=Stretch.Uniform},false);
    }
    UIElement WithDrops(Job j,DockPanel pane,TextBox editor,Action sync){
        string key=DraftKey(j);
        var clip=ButtonFor(Glyph("\uE723",16,Accent),()=>PickFiles(j),false,true);
        clip.ToolTip="添加文件，或按 Ctrl+V 粘贴截图。点击发送后才会交给"+RoleName(j)+"。";
        System.Windows.Automation.AutomationProperties.SetName(clip,"添加附件");
        clip.MinHeight=31;clip.Width=30;clip.Padding=new(4);
        var buttons=Row(clip,OpenStageButton(j));buttons.VerticalAlignment=VerticalAlignment.Center;
        DockPanel.SetDock(buttons,Dock.Left);pane.Children.Insert(1,buttons);
        var chips=Row();var strip=new ScrollViewer{Content=chips,MaxHeight=76,HorizontalScrollBarVisibility=ScrollBarVisibility.Auto,
            VerticalScrollBarVisibility=ScrollBarVisibility.Disabled};
        void Paint(){
            chips.Children.Clear();
            strip.Visibility=HasDrops(j)?Visibility.Visible:Visibility.Collapsed;
            if(outbox.TryGetValue(key,out var rows))foreach(var item in rows){
                var view=T(item.Name,12,Accent);view.MaxWidth=116;view.TextTrimming=TextTrimming.CharacterEllipsis;
                var part=Row();
                if(item.Thumbnail!=null)part.Children.Add(new Image{Source=item.Thumbnail,Height=38,MaxWidth=54,Margin=Gap(right:6),Stretch=Stretch.Uniform});
                else part.Children.Add(Glyph("\uE8A5",15,Accent));
                part.Children.Add(view);
                var open=ButtonFor(part,()=>ShowDropPreview(item),false,true);
                open.ToolTip=item.Name+" · 点击预览，发送给"+RoleName(j);open.Padding=new(4,2,4,2);
                var del=SmallAction("×",()=>RemoveSent(j,[item]));del.Padding=new(4,0,4,0);del.MinHeight=24;
                del.ToolTip="移除附件";System.Windows.Automation.AutomationProperties.SetName(del,"移除"+item.Name);
                var chip=Box(Row(open,del),Light,BorderColor,7,2);chip.Margin=Gap(right:6,bottom:5);
                chips.Children.Add(chip);
            }
            sync();
            if(HasDrops(j))strip.ScrollToRightEnd();
        }
        invalidateDrops[key]=Paint;
        strip.Unloaded+=(_,_)=>{if(invalidateDrops.TryGetValue(key,out var repaint)&&repaint==Paint)invalidateDrops.Remove(key);};
        editor.PreviewKeyDown+=(_,e)=>{
            if(e.Handled||!((e.Key==Key.V&&Keyboard.Modifiers==ModifierKeys.Control)||(e.Key==Key.Insert&&Keyboard.Modifiers==ModifierKeys.Shift)))return;
            try{if(PasteData(j,Clipboard.GetDataObject()))e.Handled=true;}
            catch{e.Handled=true;AttachmentError(new DeskError("剪贴板正在使用，请稍后再试。"));}
        };
        DataObject.AddPastingHandler(editor,(_,e)=>{if(PasteData(j,e.DataObject))e.CancelCommand();});
        editor.AllowDrop=true;
        editor.PreviewDragOver+=(_,e)=>{if(e.Data.GetDataPresent(DataFormats.FileDrop)){e.Effects=DragDropEffects.Copy;e.Handled=true;}};
        editor.PreviewDrop+=(_,e)=>{if(e.Data.GetDataPresent(DataFormats.FileDrop))e.Handled=PasteData(j,e.Data);};
        Paint();
        return Stack(strip,pane);
    }
}
