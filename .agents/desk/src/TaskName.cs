namespace Shiba;

internal sealed class RenameTaskPrompt:Window {
    internal readonly TextBox Input;
    internal readonly Button Save,Back;
    internal RenameTaskPrompt(Window parent,string original,string id,Action<string> save){
        Owner=parent;Title="重命名任务";FontFamily=parent.FontFamily;FontSize=14;
        ShowInTaskbar=false;ResizeMode=ResizeMode.NoResize;Background=Brushes.White;
        WindowStartupLocation=WindowStartupLocation.CenterOwner;
        Width=Math.Min(448,SystemParameters.WorkArea.Width);SizeToContent=SizeToContent.Height;
        var name=T("任务名称",15,Ink,true);
        var code=T(id[..8],12,Gray);code.HorizontalAlignment=HorizontalAlignment.Right;
        Input=new TextBox{Text=original,FontSize=15,Foreground=ColorOf(Ink),BorderThickness=new(0),
            Padding=new(3),MinHeight=26,VerticalContentAlignment=VerticalAlignment.Center,
            TextWrapping=TextWrapping.NoWrap,AcceptsReturn=false};
        System.Windows.Automation.AutomationProperties.SetName(Input,"任务名称");
        var field=Box(Input,Paper,Accent,8,6);field.Margin=Gap(top:10,bottom:8);
        var info=T("",13,Gray);info.TextWrapping=TextWrapping.Wrap;info.LineHeight=20;
        void Hint(string problem){
            info.Text=problem.Length==0?"只更改工作台中的显示名称，保留原稿和文件夹名称。":problem;
            info.Foreground=ColorOf(problem.Length==0?Gray:Rose);
            field.BorderBrush=ColorOf(problem.Length==0?Accent:Rose);
        }
        Back=ButtonFor("取消",()=>DialogResult=false);Back.IsCancel=true;
        Save=ButtonFor("保存",()=>{
            try{save(Input.Text.Trim());DialogResult=true;}
            catch(Exception e){
                Hint(e is DeskError?e.Message:"无法保存名称，请检查任务目录是否可写或文件是否被占用。");
                Input.Focus();
            }
        },true);
        Save.IsDefault=true;Save.Margin=Gap(left:10);Save.MinWidth=80;
        void Validate(){
            var value=Input.Text.Trim();
            string problem=string.IsNullOrWhiteSpace(value)?"请输入任务名称。":
                value.Any(c=>char.IsControl(c)||c is '\u2028' or '\u2029')?"请使用单行文字。":"";
            Save.IsEnabled=problem==""&&value!=original;
            Hint(problem);
        }
        Input.TextChanged+=(_,_)=>Validate();Validate();
        var buttons=Row(Back,Save);buttons.Margin=Gap(top:19);buttons.HorizontalAlignment=HorizontalAlignment.Right;
        var body=Stack(Layer(name,code),field,info,buttons);body.Margin=new(22,18,22,20);
        Content=new Border{Child=body,Background=Brushes.White};
        Loaded+=(_,_)=>{Input.Focus();Input.SelectAll();};
    }
}

internal partial class Desk {
    readonly Dictionary<string,(TextBlock title,Button card)> taskNames=new(StringComparer.OrdinalIgnoreCase);
    TextBlock? taskHeading;
    FrameworkElement TaskHeading(Job task,bool focused){
        var label=taskHeading=T(task.Label,focused?18:24,Ink,true);
        label.ToolTip=label.Text;
        var edit=ButtonFor(Glyph("\uE70F",14,Gray),()=>RenameTask(task),false,true);
        edit.MinHeight=28;edit.Width=28;edit.Padding=Gap();edit.Margin=Gap(left:5);
        edit.VerticalAlignment=VerticalAlignment.Center;
        edit.ToolTip="重命名任务　F2";
        System.Windows.Automation.AutomationProperties.SetName(edit,"重命名任务");
        var header=new Grid{HorizontalAlignment=HorizontalAlignment.Left,Margin=Gap(right:task.DeskTools?162:132)};
        header.ColumnDefinitions.Add(new());
        header.ColumnDefinitions.Add(new(){Width=GridLength.Auto});
        Grid.SetColumn(edit,1);header.Children.Add(label);header.Children.Add(edit);
        return header;
    }
    void SaveTaskName(Job task,string original,string name){
        // Stage, version and epoch may change while the dialog is open. Only the job ID owns the label.
        if(!DeskId.IsMatch(task.Id)||!string.Equals(task.Dir,BridgeJob(task.Id).Dir,StringComparison.OrdinalIgnoreCase))
            throw new DeskError("任务已移动，请刷新后重试。");
        var file=Combine(task.Dir,".desk-name");
        bool exists=Regular(file,false,true);
        if(task.Label!=original)throw new DeskError("任务名称已更改，请取消并重新打开。");
        string temp=file+"."+Guid.NewGuid().ToString("N")+".tmp";
        bool created=false;
        try{
            using(var stream=new FileStream(temp,FileMode.CreateNew,FileAccess.Write,FileShare.None)){
                created=true;
                stream.Write(Encoding.UTF8.GetBytes(name));stream.Flush(true);
            }
            File.Move(temp,file,exists);created=false;
        }finally{if(created)try{File.Delete(temp);}catch{}}
    }
    void RenameTask(Job task){
        if(!DeskId.IsMatch(task.Id))return;
        string original;
        try{original=task.Label;}
        catch{MessageBox.Show(this,"读不到原来的任务名称，请检查任务目录。",Title);return;}
        var prompt=new RenameTaskPrompt(this,original,task.Id,name=>SaveTaskName(task,original,name));
        if(prompt.ShowDialog()!=true)return;
        var updated=prompt.Input.Text.Trim();
        if(taskNames.TryGetValue(task.Dir,out var item)){
            item.title.Text=updated;item.card.ToolTip=updated;
        }
        if(visible==task.Dir&&taskHeading!=null){taskHeading.Text=updated;taskHeading.ToolTip=updated;}
    }
}

