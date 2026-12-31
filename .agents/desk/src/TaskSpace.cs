using System.Runtime.InteropServices;
using System.Text.RegularExpressions;

namespace Shiba;

// File names and filesystem metadata only. Never follow source.txt, project
// shortcuts, or a link under a task. "C/临时" contains the whole editable book.
internal enum SpaceKind {Preview,Temporary,Proof,Rollback,Inputs,Editing,Output,Keep}
internal sealed record SpaceItem(string Name,SpaceKind Kind,long Bytes,long Written,long Created);
internal sealed record SpaceSnapshot(Job Job,string Name,SpaceItem[] Files,bool Locked,int Skipped){
    public long Bytes=>Files.Sum(x=>x.Bytes);
    public string Caption=>$"{Name}  ·  {Job.Id[..8]}";
}
internal sealed record SpaceSelection(SpaceSnapshot Scan,SpaceItem[] Files);
internal sealed record SpaceResult(int Count,long Bytes,int Skipped,string[] Issues);
internal static class TaskSpace {
    static readonly Regex Version=new(@"\Av[0-9]{3,4}\z");
    static readonly Regex Comparison=new(@"\A临时/(?:同页对照|改动复看)-[0-9a-f]{12}/[0-9]{3,}\.png\z");
    static readonly Regex ReviewImage=new(@"\A临时/复看-[0-9]{3,}-[0-9a-f]{12}/(?:(?:original|clean|final|preview|blend|abs|sign|paper|dark|mask)\.png|复看\.html|结果\.json)\z");
    static readonly Regex View=new(@"\A临时/Codex/(?:主编|[a-f0-9]{32})/预览\.jpg\z");
    internal static (string Name,string Impact) Describe(SpaceKind kind)=>kind switch{
        SpaceKind.Preview=>("可重建预览","自动生成的同页对照、改动复看和预览图，可重新生成"),
        SpaceKind.Temporary=>("临时材料","含试排、过程图和内部附页，可能影响继续制作"),
        SpaceKind.Proof=>("校样与反馈","含选字页、校样工程和用户批注，清理后可能无法复查"),
        SpaceKind.Rollback=>("回退存档","含历史工程与旧版成品，清理后无法从存档找回"),
        SpaceKind.Inputs=>("任务内原稿与资料副本","含原稿副本和分段输入，删除后可能无法续做或返修"),
        SpaceKind.Editing=>("译稿与工作文件","含人物稿、手调工程、译稿、字体和审校记录，可能无法恢复"),
        SpaceKind.Output=>("交付成果","含日文附页、合刊、汉化成图和压缩包，可能是唯一副本"),
        _=>("保留的文件","任务状态、对话、来源记录及未识别文件不参与清理")
    };
    internal static string Size(long n){
        if(n<1024)return n+" B";
        double v=n;int i=0;
        while(v>=1024&&i<4){v/=1024;i++;}
        return v.ToString("0.##",System.Globalization.CultureInfo.InvariantCulture)+" "+new[]{"B","KB","MB","GB","TB"}[i];
    }
    internal static SpaceKind Category(string name){
        var rel=name.Replace('\\','/');
        string[] parts=rel.Split('/');
        if(parts.Length<2||parts.Any(p=>p.Length==0||p is "." or ".."))return SpaceKind.Keep;
        if(parts.Any(p=>p.StartsWith(".desk-",StringComparison.OrdinalIgnoreCase))||
            parts[^1] is "status.json" or "source.txt" or "授权.json")return SpaceKind.Keep;
        if(parts[0]=="回退存档")return SpaceKind.Rollback;
        if(parts[0]=="A")return parts[1] switch{
            "原稿"=>SpaceKind.Inputs,"临时"=>SpaceKind.Temporary,
            "avatars" or "人物.md" or "归档"=>SpaceKind.Editing,_=>SpaceKind.Keep};
        if(!Version.IsMatch(parts[0])||parts.Length<3)return SpaceKind.Keep;
        var i=parts[1] is "对象一" or "对象二"?2:1;
        if(parts.Length<=i+1)return SpaceKind.Keep;
        var section=parts[i];var sub=parts[i+1];
        if(section=="日文合刊")return SpaceKind.Output;
        if(section is "B" or "S" or "收尾")return sub switch{
            "pages" or "交付" or "zh-cn"=>SpaceKind.Output,"工作台校样" or "用户反馈"=>SpaceKind.Proof,
            "input" or "附页" or "原稿"=>SpaceKind.Inputs,"临时"=>SpaceKind.Temporary,
            "归档" or "工程" or "layout.json"=>SpaceKind.Editing,_=>SpaceKind.Keep};
        if(section!="C"||sub!="临时"||parts.Length<i+5||parts[i+2]!="汉化工作区")return SpaceKind.Keep;
        var local=string.Join('/',parts[(i+3)..]);
        if(Comparison.IsMatch(local)||View.IsMatch(local)||ReviewImage.IsMatch(local))return SpaceKind.Preview;
        return parts[i+3] switch{
            "交付"=>SpaceKind.Output,"工作台校样" or "用户反馈"=>SpaceKind.Proof,
            "原稿"=>SpaceKind.Inputs,"临时" when !local.StartsWith("临时/Codex/",StringComparison.Ordinal)=>SpaceKind.Temporary,
            "译稿" or "工程" or "回稿" or "校对台账" or "归档" or "字体" or "保留记录"=>SpaceKind.Editing,
            _=>SpaceKind.Keep
        };
    }
    static Job Read(string jobs,string id){
        if(!Regex.IsMatch(id,@"\A[0-9a-f]{32}\z"))throw new InvalidDataException();
        var dir=Combine(jobs,id);
        Desk.Regular(jobs,true);Desk.Regular(dir,true);
        var status=Combine(dir,"status.json");Desk.Regular(status,false);
        if(new FileInfo(status).Length>524288)throw new InvalidDataException();
        return Job.Read(dir);
    }
    internal static bool Busy(Job job)=>Path.Exists(Combine(job.Dir,".busy"));
    internal static (SpaceSnapshot[] Tasks,int Skipped) Scan(string jobs,string? running,CancellationToken stop){
        var result=new List<SpaceSnapshot>();int skipped=0;
        if(!Desk.Regular(jobs,true,true))return ([],0);
        foreach(var dir in new DirectoryInfo(jobs).EnumerateDirectories()){
            stop.ThrowIfCancellationRequested();
            if(!Regex.IsMatch(dir.Name,@"\A[0-9a-f]{32}\z"))continue;
            try{
                var job=Read(jobs,dir.Name);
                var label="任务 "+job.Id[..8];
                var name=Combine(job.Dir,".desk-name");
                if(Desk.Regular(name,false,true)&&new FileInfo(name).Length<32768)label=job.Label;
                var entries=new List<SpaceItem>();int missed=0;
                var queue=new Stack<DirectoryInfo>();queue.Push(dir);
                while(queue.TryPop(out var scope)){
                    stop.ThrowIfCancellationRequested();
                    try{
                        Desk.Regular(scope.FullName,true);
                        foreach(var item in scope.EnumerateFileSystemInfos()){
                            stop.ThrowIfCancellationRequested();
                            if(item.Attributes.HasFlag(FileAttributes.ReparsePoint)){missed++;continue;}
                            if(item is DirectoryInfo sub){queue.Push(sub);continue;}
                            var info=(FileInfo)item;
                            var relative=GetRelativePath(dir.FullName,info.FullName);
                            var kind=info.IsReadOnly?SpaceKind.Keep:Category(relative);
                            entries.Add(new(relative,kind,info.Length,info.LastWriteTimeUtc.Ticks,info.CreationTimeUtc.Ticks));
                        }
                    }catch(OperationCanceledException){throw;}catch{missed++;}
                }
                result.Add(new(job,label,entries.ToArray(),job.Dir==running||Busy(job),missed));
            }catch(OperationCanceledException){throw;}catch{skipped++;}
        }
        return (result.OrderByDescending(x=>x.Bytes).ToArray(),skipped);
    }
    // Use the same exclusive directory lock as cast_flow.lock(). A check followed
    // by CreateDirectory from System.IO would not be an atomic acquisition.
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,ExactSpelling=true,SetLastError=true)]
    static extern bool CreateDirectoryW(string path,IntPtr security);
    static string Verify(Job job,SpaceItem file){
        var path=GetFullPath(Combine(job.Dir,file.Name));
        if(file.Kind==SpaceKind.Keep||Category(file.Name)!=file.Kind||
            !path.StartsWith(job.Dir+DirectorySeparatorChar,StringComparison.Ordinal)||
            !string.Equals(GetRelativePath(job.Dir,path),file.Name,StringComparison.Ordinal))throw new InvalidDataException();
        for(string? p=GetDirectoryName(path);p!=null&&p!=job.Dir;p=GetDirectoryName(p))Desk.Regular(p,true);
        Desk.Regular(path,false);
        var fi=new FileInfo(path);
        if(fi.IsReadOnly||fi.Length!=file.Bytes||fi.CreationTimeUtc.Ticks!=file.Created||
            fi.LastWriteTimeUtc.Ticks!=file.Written)throw new IOException();
        return path;
    }
    // This is called only after a modal confirmation. Never enumerate again to
    // delete: material added after the preview is not part of the selection.
    internal static SpaceResult Clear(string jobs,IReadOnlyList<SpaceSelection> choices,string? running,bool acknowledged){
        if(!acknowledged&&choices.Any(c=>c.Files.Any(f=>f.Kind!=SpaceKind.Preview)))throw new DeskError("请先确认重要文件的清理范围。");
        int count=0;long bytes=0;
        var issues=new List<string>();
        foreach(var choice in choices){
            var scan=choice.Scan;var job=scan.Job;
            try{
                if(scan.Locked||running==job.Dir||Read(jobs,job.Id)!=job||Busy(job))throw new DeskError("任务正在使用或状态已变化");
                var selected=new HashSet<SpaceItem>(scan.Files);
                if(!choice.Files.All(selected.Remove))throw new InvalidDataException();
                var gate=Combine(job.Dir,".busy");
                if(!CreateDirectoryW(gate,IntPtr.Zero))throw new DeskError("任务正在使用");
                try{
                    if(Read(jobs,job.Id)!=job)throw new DeskError("任务状态已变化");
                    foreach(var file in choice.Files)Verify(job,file);
                    foreach(var file in choice.Files){
                        File.Delete(Verify(job,file));count++;bytes+=file.Bytes;
                    }
                }finally{Directory.Delete(gate,false);}
            }catch(Exception e){
                issues.Add(job.Id[..8]+" · "+(e is DeskError?e.Message:"文件已变化、被占用或无权清理，请刷新后重试"));
            }
        }
        return new(count,bytes,choices.Sum(c=>c.Files.Length)-count,issues.ToArray());
    }
}
