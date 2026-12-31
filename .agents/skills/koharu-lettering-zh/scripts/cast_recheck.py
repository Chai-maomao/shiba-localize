"""Reproduce an earlier local layout in a private scratch folder. Never touch the source job."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json,sys
from cast_flow import check_path,snapshot,clone,Fault
from cast_trial import attempt,save_trial,explain

def check(file,dest):
    if file.name!='layout.json' or file.parent.name!='B': raise Fault('DESIGN_ONLY')
    original=check_path(file.parent,True)
    raw=check_path(file).read_text(encoding='utf-8-sig')
    data,files,fingerprint=snapshot(original/'input')
    dest.mkdir(parents=True,exist_ok=True)
    check_path(dest,True)
    with TemporaryDirectory(dir=dest,ignore_cleanup_errors=True) as tmp:
        work=Path(tmp)/'B'
        work.mkdir()
        clone(original/'input',work/'input',files)
        if snapshot(work/'input')[2]!=fingerprint: raise Fault('CHANGED')
        layout=work/'layout.json'
        layout.write_text('{}',encoding='utf8')
        result=attempt(work,data,layout,'{"placement":'+json.dumps(data['anchors'])+',"layout":'+raw+'}')
        if result['code']=='OK':
            page=(work/'proof.html').read_text(encoding='utf8')
            result['file']=save_trial(work,raw,page,'本地复查通过','本次可成页。插入位置取自定稿，无法复原旧清单中未保存的位置或模型复核意见。',prefix='复查')
        name=result.get('file')
        if not name: raise Fault('SAVE')
        check_path(work/'工作台校样'/name).rename(dest/name)
        return name

if __name__=='__main__':
    try: print(check(Path(sys.argv[1]),Path(sys.argv[2])))
    except Exception as exc:
        print(explain(exc)[0])
        sys.exit(2)
