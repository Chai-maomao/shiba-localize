using System.Text.RegularExpressions;
namespace Shiba;

internal partial class Desk {
    sealed record HistoryTarget(string JobDir,string Journal);
    static readonly Regex journalName=new(@"\A\.desk-(?:[0-9]{3}|[1-9][0-9]{3})-(SCOPE|READ|REVIEW|DESIGN|SPLIT|LOCALIZE|MERGE|DONE)\.jsonl\z");
    static readonly Regex archiveName=new(@"\A(READ|REVIEW|DESIGN|SPLIT|LOCALIZE|MERGE|DONE)-[0-9a-f]{32}\z");
    static readonly EnumerationOptions historyEntries=new(){AttributesToSkip=0,IgnoreInaccessible=false};

    void CheckHistoryJob(Job job){
        if(!DeskId.IsMatch(job.Id)||!string.Equals(job.Dir,Combine(engine.Jobs,job.Id),StringComparison.OrdinalIgnoreCase)
            ||BridgeJob(job.Id)!=job)
            throw new DeskError("任务已经变化。请刷新后再操作。");
        if(rollbackPending||posting&&running?.Dir==job.Dir||Directory.Exists(Combine(job.Dir,".busy")))
            throw new DeskError("工作台正在提交消息或切换阶段，请稍后重试。");
    }

    // Only the controller's per-node journals and the exact copies stashed by cast_rollback.py.
    // Never recurse into the workspaces, source, or delivery folders.
    static List<string> Journals(Job job,string? phase){
        var result=new List<string>();
        void Add(string file){
            if(Regular(file,false,true)){
                if(File.GetAttributes(file).HasFlag(FileAttributes.ReadOnly))
                    throw new DeskError("有对话记录为只读，未执行删除。");
                result.Add(file);
            }
        }
        if(phase!=null){
            Add(HistoryPath(job,phase));
            return result;
        }
        void Scan(string dir,string? rollback){
            foreach(var file in Directory.EnumerateFiles(dir,".desk-*.jsonl",historyEntries)){
                var match=journalName.Match(GetFileName(file));
                if(!match.Success)continue;
                string name=match.Groups[1].Value;
                if(rollback!=null&&rollback!=name)continue;
                if(name is "SCOPE" or "READ" && !GetFileName(file).StartsWith(".desk-000-",StringComparison.Ordinal))continue;
                Add(file);
            }
        }
        Scan(job.Dir,null);
        string vault=Combine(job.Dir,"回退存档");
        if(Regular(vault,true,true)){
            foreach(var dir in Directory.EnumerateDirectories(vault,"*",historyEntries)){
                var match=archiveName.Match(GetFileName(dir));
                if(!match.Success)continue;
                Regular(dir,true);
                Scan(dir,match.Groups[1].Value);
            }
        }
        return result;
    }
    void ClearLocalHistory(Job job,string? phase){
        if(phase==null||phase==job.Phase){ForgetSide(job);ClearDrops(job);}
        string? path=phase==null?null:HistoryPath(job,phase);
        bool activeNode=path==null||path==HistoryPath(job,job.Phase);
        if(logs.TryGetValue(job.Dir,out var feed)){
            feed.RemoveAll(row=>{
                if(path!=null&&path!=row.journal)return false;
                // A pending token report must not recreate a deleted message in the journal.
                if(row.stamp is TurnStamp mark){mark.Saved=null;mark.Changed=null;}
                return true;
            });
            if(feed.Count==0)logs.Remove(job.Dir);
        }
        if(phase==null)loadedFeed.Add(job.Dir);
        if(phase==null||phase is "READ" or "DESIGN" or "SPLIT" or "LOCALIZE" or "MERGE"){
            string prefix=phase==null?job.Dir+DirectorySeparatorChar:(job with{Phase=phase}).Stage+"|";
            foreach(var memory in new[]{draft,recentSent}){
                foreach(var key in memory.Keys.Where(k=>k.StartsWith(prefix,StringComparison.OrdinalIgnoreCase)
                    ||phase==null&&k.StartsWith(job.Dir+"|",StringComparison.OrdinalIgnoreCase)).ToArray())
                    memory.Remove(key);
            }
        }
        if(activeNode&&running?.Dir!=job.Dir){
            streams.Remove(job.Dir);progress.Remove(job.Dir);notices.Remove(job.Dir);
        }
        readingOffset.Remove(job.Dir);
        if(activeFeed==job.Dir)activeFeed=null;
        // Close all open copies of the affected node, never the proof reader or another task's window.
        foreach(var win in OwnedWindows.OfType<Window>().Where(w=>w.Tag is HistoryTarget t&&t.JobDir==job.Dir&&
            (path==null||t.Journal==path)).ToArray())win.Close();
    }
    void EraseHistory(Job job,string? phase){
        CheckHistoryJob(job);
        var journals=Journals(job,phase);
        // Refuse the entire operation if any existing file cannot be opened with delete access.
        // Keep every handle open through preflight. No data is read, copied or backed up.
        var handles=new List<Microsoft.Win32.SafeHandles.SafeFileHandle>();
        try{
            foreach(string file in journals){
                var h=CreateFileW(file,0x00010000,0x00000005,IntPtr.Zero,3,0x00200000,IntPtr.Zero);
                handles.Add(h);
                var info=new uint[13];
                if(h.IsInvalid||!GetFileInformationByHandle(h,info)||info[10]!=1||
                   (info[0]&(uint)(FileAttributes.Directory|FileAttributes.ReparsePoint|FileAttributes.ReadOnly))!=0)
                    throw new DeskError("记录正在使用或不可删除。请关闭占用文件的程序后重试。");
            }
            CheckHistoryJob(job);
            // Dispositions are pending until handles close. If marking fails, unmark the earlier files first.
            for(int i=0;i<handles.Count;i++){
                int remove=1;
                if(SetFileInformationByHandle(handles[i],4,ref remove,4))continue;
                int keep=0;bool restored=true;
                for(int n=0;n<i;n++)restored&=SetFileInformationByHandle(handles[n],4,ref keep,4);
                throw new DeskError(restored?"未能删除记录，原记录已保留。":"未能删除全部记录。请检查文件权限后重试。");
            }
        }finally{
            foreach(var h in handles)h.Dispose();
        }
        ClearLocalHistory(job,phase);
    }
    // FileDispositionInfo targets the same single-link file checked above, even if a name changes.
    [System.Runtime.InteropServices.DllImport("kernel32.dll",SetLastError=true)]
    static extern bool SetFileInformationByHandle(Microsoft.Win32.SafeHandles.SafeFileHandle file,
        int infoClass,ref int value,uint size);
}

