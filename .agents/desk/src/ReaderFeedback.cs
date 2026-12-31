using Microsoft.Web.WebView2.Core;
namespace Shiba;

internal sealed partial class ReaderWindow {
    readonly string clickKey="shiba"+Guid.NewGuid().ToString("N");
    internal string? TestExports;
    string ExportDir=>TestExports??Combine(Engine.Storage,"Exports",job!.Id,GetFileName(job.Edition));
    void OpenExports(){
        try{
            Directory.CreateDirectory(ExportDir);
            Process.Start(new ProcessStartInfo(ExportDir){UseShellExecute=true});
        }catch{state.Text="无法打开导出目录。";}
    }
    async Task InstallClickCheck(CoreWebView2 c){
        // Keep web messaging and host objects disabled. A saved blob must follow a real button click.
        await c.AddScriptToExecuteOnDocumentCreatedAsync("""
        (()=>{
          if(window!==window.top)return;
          let until=0;
          Object.defineProperty(window,'KEY',{value:()=>{
            const ok=performance.now()<until;until=0;return ok;
          }});
          window.addEventListener('DOMContentLoaded',()=>{
            for(const node of document.querySelectorAll('#kr-toast,#status')){
              new MutationObserver(()=>{
                if(/把这个文件发回即可|只需回传这一个文件|把文件交给嵌字者即可/.test(node.textContent))
                  node.textContent='工作台会自动核验并交回，请查看窗口顶部的状态。';
              }).observe(node,{childList:true,characterData:true,subtree:true});
            }
          });
          window.addEventListener('click',event=>{
            if(event.isTrusted && event.target.closest?.('button#save,button#kr-export,button#kr-json'))
              until=performance.now()+120000;
          },true);
        })();
        """.Replace("KEY",clickKey));
    }
    async Task<bool> ExportClicked(CoreWebView2 c)=>
        await c.ExecuteScriptAsync("window."+clickKey+"?.()")=="true";

    readonly HashSet<CoreWebView2DownloadOperation> transfers=new();
    void WatchDownload(CoreWebView2DownloadOperation op,string path){
        transfers.Add(op);
        state.Text="正在保存导出文件…";
        void Changed(object? sender,object args){
            if(op.State==CoreWebView2DownloadState.InProgress)return;
            op.StateChanged-=Changed;
            if(!transfers.Remove(op))return;
            if(op.State!=CoreWebView2DownloadState.Completed){state.Text="导出中断，未交回。";return;}
            downloaded=path;
            _=SubmitFile(path,false);
        }
        op.StateChanged+=Changed;
        Changed(null,EventArgs.Empty);
    }
    async Task SubmitFile(string file,bool manual){
        if(job==null)return;
        state.Text="正在核对任务和稿次…";
        try{
            var result=await engine.Receive(job,page,file,manual);
            state.Text=Report?.Invoke(job,result)??result;
        }catch{state.Text="交回失败，文件已保留，可用「手动交回」重试。";}
    }
}
