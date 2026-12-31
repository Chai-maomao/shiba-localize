using System.Text.RegularExpressions;
using System.Windows.Controls.Primitives;
using System.Windows.Documents;
namespace Shiba;

internal partial class Desk {
    // Only the inline label is displayed. No URL is passed to the shell or WPF navigation.
    static readonly Regex InlineFile=new(
        @"\[(?<label>[^\[\]\r\n]+)\]\((?<path>(?:[^()\r\n]|\([^()\r\n]*\))+)\)",
        RegexOptions.NonBacktracking|RegexOptions.CultureInvariant);
    static readonly Regex Emphasis=new(@"\*\*([^*\r\n]+)\*\*",RegexOptions.NonBacktracking);

    static Job MessageJob(Job job,string journal,string title){
        var name=GetFileName(journal);
        if(!journalName.IsMatch(name))return job;
        var parts=GetFileNameWithoutExtension(name).Split('-');
        var part=title.Split('·',StringSplitOptions.TrimEntries)[^1];
        return job with{Phase=parts[2],Version=int.Parse(parts[1]),
            Part=part is "对象一" or "对象二"?part:job.Part};
    }

    static (string file,string kind)? MessageTarget(Job j,string raw){
        try{
            var path=raw.Trim();
            if(path.StartsWith('<')&&path.EndsWith('>'))path=path[1..^1];
            if(path.StartsWith("file:///",StringComparison.OrdinalIgnoreCase))path=path[8..];
            path=Uri.UnescapeDataString(path).Replace('/','\\');
            if(path.StartsWith('\\')&&path.Length>=4&&char.IsAsciiLetter(path[1])&&path[2]==':'&&path[3]=='\\')path=path[1..];
            if(path.StartsWith('\\')||path.Any(char.IsControl))return null;
            if(path.StartsWith(@".\"))path=path[2..];
            bool absolute=IsPathFullyQualified(path);
            if(absolute?path[2..].Contains(':'):path.Contains(':'))return null;
            if(path.Split('\\').Any(p=>p is ".." or "."||p.EndsWith('.')||p.EndsWith(' ')))return null;
            var home=StageFolder(j)??j.Dir;
            var first=path.Split('\\')[0];
            var parent=first=="A"||first==GetFileName(j.Edition)?j.Dir:
                first is "对象一" or "对象二" or "B" or "C" or "S" or "收尾"?j.Edition:home;
            string file=TrimEndingDirectorySeparator(GetFullPath(path,parent));
            bool Under(string dir)=>file.Equals(dir,StringComparison.OrdinalIgnoreCase)||
                file.StartsWith(dir+DirectorySeparatorChar,StringComparison.OrdinalIgnoreCase);
            if(!Under(Combine(j.Dir,"A"))&&!(j.Version>0&&Under(j.Edition)))return null;
            if(GetRelativePath(j.Dir,file).Split('\\').Any(p=>p.StartsWith('.')))return null;
            if(Directory.Exists(file))return SafeArtifact(j,file,true)?(file,"folder"):null;
            if(!absolute&&path==GetFileName(path)&&!File.Exists(file))
                file=Combine(home,"工作台校样",path);
            if(!SafeArtifact(j,file))return null;
            var kind=GetExtension(file).ToLowerInvariant() switch{
                ".htm" or ".html"=>Under(Combine(j.Edition,"B"))?"proof":"review",
                ".md" when file.Equals(j.Markdown,StringComparison.OrdinalIgnoreCase)=>"edit",
                ".md" or ".txt" or ".json" or ".csv" or ".tsv"=>"text",
                ".jpeg" or ".jpg" or ".png" or ".bmp" or ".webp"=>"picture",
                _=>""
            };
            return kind==""?null:(file,kind);
        }catch(Exception e) when(e is ArgumentException or IOException or NotSupportedException or UriFormatException){
            return null;
        }
    }

    internal static IEnumerable<string> LinkedProofs(Job j,string message){
        foreach(Match m in InlineFile.Matches(message)){
            if(MessageTarget(j,m.Groups["path"].Value) is {kind:"review"} target&&j.CanReturnProof(target.file))
                yield return target.file;
        }
    }

    TextBoxBase MessageText(Job j,string text,string color=Ink,int size=14){
        if(!text.Contains("]("))return Selectable(text,color,size);
        var para=new Paragraph{Margin=new(0),LineHeight=size+7};
        void Plain(string s){
            int at=0;
            foreach(Match m in Emphasis.Matches(s)){
                if(at<m.Index)para.Inlines.Add(new Run(s[at..m.Index]));
                para.Inlines.Add(new Bold(new Run(m.Groups[1].Value)));
                at=m.Index+m.Length;
            }
            if(at<s.Length)para.Inlines.Add(new Run(s[at..]));
        }
        int cursor=0;
        foreach(Match m in InlineFile.Matches(text)){
            if(MessageTarget(j,m.Groups["path"].Value) is not { } target)continue;
            Plain(text[cursor..m.Index]);
            var label=m.Groups["label"].Value;
            var link=new Hyperlink(new Run(label)){Foreground=ColorOf("#1263AA"),
                TextDecorations=TextDecorations.Underline,ToolTip=target.file,Cursor=Cursors.Hand};
            System.Windows.Automation.AutomationProperties.SetName(link,label);
            link.Click+=(_,e)=>{e.Handled=true;OpenArtifact(j,target.file,target.kind);};
            para.Inlines.Add(link);
            cursor=m.Index+m.Length;
        }
        if(cursor==0)return Selectable(text,color,size);
        Plain(text[cursor..]);
        var doc=new FlowDocument(para){PagePadding=new(0),FontFamily=FontFamily,FontSize=size,Foreground=ColorOf(color)};
        return new RichTextBox(doc){IsReadOnly=true,IsDocumentEnabled=true,IsUndoEnabled=false,
            Background=Brushes.Transparent,BorderThickness=new(0),Padding=new(0),
            HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled,VerticalScrollBarVisibility=ScrollBarVisibility.Disabled};
    }
}
