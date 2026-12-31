namespace Shiba;

internal partial class Desk {
    // This is a local UI checkpoint. No conversation, paths or model state goes into it.
    sealed record LastRun(int Schema,string Phase,int Version,string Epoch,string State,
                          long SavedAt,int Current,int Total,string Unit){
        internal bool Interrupted=>State is "running" or "standby" or "html";
        internal string Caption=>State switch{
            "standby"=>"上次等回复","html"=>"上次等校样","paused"=>"已暂停","stopped"=>"已停止",_=>"上次中断"
        };
        internal bool Matches(Job j)=>Schema==1&&Phase==j.Phase&&Version==j.Version&&Epoch==j.Epoch&&
            !j.AtEnd&&Phase is ("SCOPE" or "READ" or "DESIGN" or "SPLIT" or "LOCALIZE" or "MERGE")&&
            State is ("running" or "standby" or "html" or "paused" or "stopped")&&
            SavedAt is >=1577836800 and <253402214400 && Current>=0&&Current<=Total&&Total<=99999&&
            (Total==0?Unit=="":Unit is ("pages" or "steps"));
    }
    static readonly JsonSerializerOptions checkpointJson=new(){PropertyNamingPolicy=JsonNamingPolicy.CamelCase};
    long lastCheckpointAt;
    string reportUnit="";
    string? CheckpointFile(Job j){
        if(!DeskId.IsMatch(j.Id)||j.AtEnd||j.Phase is "DONE" or "REVIEW"||
           !string.Equals(GetFullPath(j.Dir),Combine(engine.Jobs,j.Id),StringComparison.OrdinalIgnoreCase))return null;
        Regular(engine.Jobs,true);Regular(j.Dir,true);
        return Combine(j.Dir,".desk-resume.json");
    }
    LastRun? ReadCheckpoint(Job j){
        try{
            var file=CheckpointFile(j);
            if(file==null||!Regular(file,false,true)||new FileInfo(file).Length>4096)return null;
            var data=JsonSerializer.Deserialize<LastRun>(File.ReadAllBytes(file),checkpointJson);
            return data!=null&&data.Matches(j)?data:null;
        }catch{return null;}
    }
    void Checkpoint(Job j,string state,bool pulse=false){
        if(running!=j||!busy||pulse&&Environment.TickCount64-lastCheckpointAt<30000)return;
        string? temp=null;
        bool created=false;
        try{
            var file=CheckpointFile(j);
            if(file==null)return;
            Regular(file,false,true);
            var (n,total)=counts.GetValueOrDefault(j.Dir);
            if(reportUnit==""||total<=0||n<0||n>total||total>99999)n=total=0;
            var row=new LastRun(1,j.Phase,j.Version,j.Epoch,state,DateTimeOffset.UtcNow.ToUnixTimeSeconds(),n,total,total>0?reportUnit:"");
            if(!row.Matches(j)||!System.Text.RegularExpressions.Regex.IsMatch(j.Epoch,@"\A(?:[0-9a-f]{32})?\z"))return;
            temp=file+"."+Guid.NewGuid().ToString("N")+".tmp";
            using(var outFile=new FileStream(temp,FileMode.CreateNew,FileAccess.Write,FileShare.None)){
                created=true;
                JsonSerializer.Serialize(outFile,row,checkpointJson);
                outFile.Flush(true);
            }
            File.Move(temp,file,true);temp=null;
            lastCheckpointAt=Environment.TickCount64;
        }catch{/* A locked optional status file must never block work. */}
        finally{if(created&&temp!=null)try{File.Delete(temp);}catch{}}
    }
    internal static bool PendingProof(Job j){
        if(j.Phase!="LOCALIZE"||j.AtEnd)return false;
        try{
            var file=Engine.WaitMarker(j);
            if(!Regular(j.Edition,true,true)||!Regular(file,false,true)||new FileInfo(file).Length>1048576)return false;
            using var doc=JsonDocument.Parse(File.ReadAllBytes(file));
            var pages=doc.RootElement;
            return pages.ValueKind==JsonValueKind.Array&&pages.GetArrayLength()>0&&
                pages.EnumerateArray().All(p=>p.ValueKind==JsonValueKind.String&&
                    System.Text.RegularExpressions.Regex.IsMatch(p.GetString()!,@"\A[0-9a-f]{64}\z"));
        }catch{return false;}
    }
    static string SavedFiles(Job j){
        // Count only ordinary files under the expected stage. Never open source pages or text.
        try{
            int Count(string subfolder,string pattern){
                var dir=j.Dir;
                foreach(var part in subfolder.Split('/')){
                    dir=Combine(dir,part);
                    if(!Regular(dir,true,true))return 0;
                }
                return Directory.EnumerateFiles(dir,"*",new EnumerationOptions{AttributesToSkip=FileAttributes.ReparsePoint,IgnoreInaccessible=false})
                    .Where(path=>System.Text.RegularExpressions.Regex.IsMatch(GetFileName(path),pattern,System.Text.RegularExpressions.RegexOptions.IgnoreCase))
                    .Take(1000).Count();
            }
            string edition=$"v{j.Version:000}";
            return j.Phase switch{
                "READ"=>(Count("A",@"\A人物\.md\z")==1?"已有人物稿":"尚无人物稿")+" · 头像 "+Count("A/avatars",@"\A[\w-]+\.(jpg|jpeg|png|webp)\z")+" 张",
                "DESIGN"=>"附页文件 "+Count(edition+"/B/pages",@"\A[0-9]{3}\.jpg\z")+" 张",
                "LOCALIZE"=>"简中成图 "+Count(edition+"/C/临时/汉化工作区/交付/zh-cn",@"\A[0-9]{3}\.jpg\z")+" 页",
                _=>""
            };
        }catch{return "文件数量暂不可用";}
    }
    static string LastRunLine(Job j,LastRun info){
        var labels=new List<string>{DateTimeOffset.FromUnixTimeSeconds(info.SavedAt).LocalDateTime.ToString("MM.dd HH:mm")};
        if(info.Total>0)labels.Add($"模型上报 {info.Current}/{info.Total} "+(info.Unit=="pages"?"页":"步"));
        var saved=SavedFiles(j);
        if(saved!="")labels.Add(saved);
        return string.Join("　·　",labels);
    }
    void ForgetStage(Job j){
        ForgetSide(j);ClearDrops(j);
        draft.Remove(DraftKey(j));recentSent.Remove(DraftKey(j));
        // A redraw must not replay the previous timeline. Earlier nodes remain available in history.
        logs.Remove(j.Dir);loadedFeed.Add(j.Dir);streams.Remove(j.Dir);progress.Remove(j.Dir);
        tabs.Remove(j.Dir);counts.Remove(j.Dir);notices.Remove(j.Dir);readingOffset.Remove(j.Dir);
        if(activeFeed==j.Dir)activeFeed=null;
    }
}

