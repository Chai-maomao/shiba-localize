"""Read-only local presentation of a designer's attempt, outside the delivery set."""
from datetime import datetime
from html import escape
import json, subprocess
from uuid import uuid4
from cast_flow import Fault,check_path,write

def validate(obj,data,lang='ja'):
    def need(ok,code,message):
        if not ok: raise Fault(code,message)
    need(isinstance(obj,dict) and isinstance(obj.get('layout'),dict),'LAYOUT','缺少完整的 layout 对象。')
    need(obj.get('placement')==data['anchors'],'INSERT_PLAN','插页位置与定稿不符，请按定稿原样返回 placement。')
    p=obj['layout']
    need(p.get('lang')==lang,'LANGUAGE',f'附页语言应为 {lang}。')
    for k,t in [('people',list),('edges',list),('notes',list),('lead',str),('warning',str)]:
        need(isinstance(p.get(k),t),'LAYOUT',f'layout.{k} 缺失或格式错误。')
    people=data['people']
    need(len(p['people'])==len(people),'PEOPLE',f'定稿有 {len(people)} 人，清单有 {len(p["people"])} 人。')
    for i,(key,row) in enumerate(zip(people,p['people']),1):
        need(isinstance(row,dict) and row.get('id')==key,'PEOPLE',f'第 {i} 人的编号应为 {key}，请保留定稿顺序。')
        row.setdefault('title','')
        for k,field,limit in [('name','姓名',0),('body','简介',1200),('title','短标题',200),('meta','人物标注',0)]:
            v=row.get(k)
            need(isinstance(v,str) and (k in ('title','meta') or v.strip()),'TEXT',f'{key} 的{field}（{k}）缺失或格式错误。')
            if limit and len(v)>limit: raise Fault('OVERFLOW',f'{key} 的{field}有 {len(v)} 字，最多 {limit} 字。请精简。')
        n=len(people[key]['photos'])
        if not n:
            row.setdefault('captions',[])
        caps=row.get('captions')
        need(isinstance(caps,list) and len(caps)==n and all(isinstance(x,str) and x.strip() for x in caps),
             'CAPTIONS',f'{key} 需要 {n} 条非空图注，与头像一一对应。' if n else f'{key} 无头像，captions 请留空数组 []。')
    need(len(p['edges'])==len(data['edges']),'EDGES',f'关系数量应为 {len(data["edges"])} 条，实际为 {len(p["edges"])} 条。')
    for i,(a,b) in enumerate(zip(data['edges'],p['edges']),1):
        need(isinstance(b,dict) and all(a[k]==b.get(k) for k in ('a','b','mutual')),'EDGES',f'第 {i} 条关系的编号、顺序或方向不符，请只修改 label。')
        need(isinstance(b.get('label'),str) and b['label'].strip(),'TEXT',f'第 {i} 条关系缺少说明。')
    need(p['edges'] or p['notes'],'NO_RELATION_NOTE','无连线时请在 notes 写一条简短的关系说明。')
    need(all(isinstance(x,str) and x.strip() for x in p['notes']),'TEXT','请去掉 notes 中的空项。')

def explain(e):
    if isinstance(e,json.JSONDecodeError):return 'JSON',f'清单第 {e.lineno} 行第 {e.colno} 列无法解析，请返回完整 JSON。',True
    if isinstance(e,subprocess.TimeoutExpired):return 'TIMEOUT','浏览器打印超过 100 秒，请检查本机浏览器进程。',False
    if isinstance(e,subprocess.CalledProcessError):return 'PRINT',f'浏览器打印失败，退出码 {e.returncode}。请检查 Chrome 或 Edge。',False
    if isinstance(e,PermissionError):return 'PERMISSION','无法读写制页文件，请关闭占用文件的程序并检查目录权限。',False
    if isinstance(e,OSError):return 'IO',f'制页文件读写失败（系统错误 {e.errno}），请检查磁盘空间和文件。',False
    if isinstance(e,Fault):
        code,*detail=e.args
        if len(detail)==1:return code,detail[0],True
        if code=='OVERFLOW' and len(detail)==3:
            pg,row,kind=detail
            if pg=='count':return code,f'预计 {row} 页，浏览器实际生成 {kind} 页。请检查分页。',False
            label={'article':'整行内容','by':'姓名或人物标注','figcaption':'头像图注','p':'简介','b':'短标题','header':'页眉','footer':'页脚','aside':'导语','strong':'提示语','via':'关系说明','h3':'姓名','img':'头像'}.get(kind,'文字')
            place=f'附页第 {pg} 页'+(f'第 {row} 行' if row!='0' else '')
            if kind=='img':return 'IMAGE',place+'头像加载失败，请检查定稿头像。',False
            return code,place+label+'超出版面，请缩短该处文字。',True
        tips={'BROWSER':'找不到 Chrome 或 Edge，请检查本机浏览器。','CHANGED':'制页期间定稿或版式发生变化，请核对后再试。','SIZE':'输出尺寸不符，请检查定稿尺寸。','OVERFLOW':'试排超出版面，请精简标红区域的内容。','INPUT_CHANGED':'定稿发生变化，请重新确认。','RENDER_AGAIN':'清单或图片已变化，请重新生成校样。','MISSING_OR_LINKED_FILE':'缺少必需文件或文件为链接，请核对头像与清单。','EXTRA_FILES':'校样目录的文件与清单不符。','PAGE_SIZE':'校样图片尺寸与定稿不符。'}
        return code,tips.get(code,'本地核验失败，请检查制页文件。'),code=='OVERFLOW'
    return 'LOCAL','本地制页异常（'+type(e).__name__+'），请检查渲染环境。',False

def save_trial(work,raw,html,code,message,prefix='试排'):
    folder=work/'工作台校样'
    folder.mkdir(exist_ok=True)
    check_path(folder,True)
    key=datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    name=prefix+'-'+key+'-'+uuid4().hex[:6]+'.html'
    banner='<div id="trial"><b>仅供检查 · '+escape(code)+'</b> '+escape(message)+'</div>'
    style='<style>#trial{position:sticky;top:0;z-index:10;background:#fff2e9;color:#8c311b;padding:16px 24px;font:20px/1.6 sans-serif;border-bottom:2px solid #e39479}#trial b{display:inline;margin-right:15px;font:inherit;font-weight:bold}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:white;padding:24px;font:17px/1.65 monospace}details{margin:24px;cursor:pointer}</style>'
    try: text=json.dumps(json.loads(raw),indent=2,ensure_ascii=False)
    except Exception:text=raw
    more='<details'+('' if html else ' open')+'><summary>本次提交的清单</summary><pre>'+escape(text)+'</pre></details>'
    if html:
        view=html.replace('<body>','<body>'+style+banner,1).replace('</body>',more+'</body>',1)
    else:
        view='<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">'+style+banner+'<p>未生成画面，以下为提交内容。</p>'+more
    with (folder/name).open('x',encoding='utf8',errors='replace') as dst:dst.write(view)
    return name

def submission_text(raw):
    """Accept one fenced submission after a plain progress note. Never pick among alternatives."""
    cleaned=raw.lstrip('\ufeff').strip().replace('\r\n','\n')
    if cleaned.count('```')==2 and cleaned.endswith('```'):
        lead,block,_=cleaned.split('```')
        lang,sep,body=block.partition('\n')
        if sep and lang.strip().lower() in ('json','') and not any(ch in lead for ch in ('{','}','？','?','USER_ACTION','BLOCKED')):
            return body.strip()
    return cleaned

def parse_layout(raw,data,lang='ja'):
    """Read either an editor's file or a workbench reply with the same defaults."""
    obj=json.loads(submission_text(raw))
    if isinstance(obj,dict):
        if 'lang' in obj and 'people' in obj and 'layout' not in obj and 'placement' not in obj:
            obj={'layout':obj}
        if isinstance(obj.get('layout'),dict):
            obj.setdefault('placement',data['anchors'])
            layout_obj=obj['layout']
            for field,default in [('notes',[]),('lead',''),('warning','')]:
                layout_obj.setdefault(field,default)
            if isinstance(layout_obj.get('people'),list):
                for row in layout_obj['people']:
                    if isinstance(row,dict):row.setdefault('meta','')
    validate(obj,data,lang)
    return obj['layout']

def repair_context(error,raw):
    """Compare the bad row, ignoring JSON formatting and edits on unrelated pages."""
    import hashlib
    kind=getattr(error,'row_kind','')
    item=getattr(error,'row_item',None)
    hint=''
    if kind=='people':
        which={'figcaption':['captions'],'by':['name','meta'],'b':['title'],'p':['body']}.get(
            error.args[-1],['name','title','meta','body','captions'])
        values={k:item.get(k) for k in which}
        hint=item['id']+'　'+'、'.join(k+' '+str(len(v))+' 字' if isinstance(v,str) else
             k+' '+str([len(t) for t in v])+' 字' for k,v in values.items() if v)
        if error.args[-1]=='figcaption':
            hint+='。图注只留原页码。'
        elif error.args[-1]=='article':
            hint+='。已单独占一页，优先精简简介和短标题。'
        item=[item['id'],values]
    elif kind=='edges':
        hint=f'{item["a"]} → {item["b"]}　label {len(item["label"])} 字。只精简关系说明。'
    elif kind=='notes':
        hint=f'notes　{len(item)} 字。可拆成两条短注。'
    else:
        cleaned=submission_text(raw)
        try:item=json.loads(cleaned)
        except (ValueError,RecursionError):item=cleaned
    try:key=json.dumps(item,sort_keys=True,separators=(',',':'),ensure_ascii=True)
    except (TypeError,RecursionError):key=raw
    return dict(hint=hint,revision=hashlib.sha256(key.encode('utf8','replace')).hexdigest())

def attempt(work,data,layout,raw):
    from cast_pages import render
    previous=layout.read_bytes()
    pages=[]
    changed=False
    try:
        prepared=parse_layout(raw,data)
        changed=True
        write(layout,prepared)
        limits=render(work,preview=lambda page:pages.__setitem__(slice(None),[page]))
    except Exception as e:
        code,message,retry=explain(e)
        if changed:
            try: check_path(layout).write_bytes(previous)
            except OSError: retry=False;message+=' 未能恢复上一份清单。'
        try: name=save_trial(work,raw,pages[0] if pages else '',code,message)
        except Exception:name=''
        info=repair_context(e,raw) if retry else {}
        return dict(code=code,message=message,retry=retry,file=name,**info)
    return dict(code='OK',reflow=bool(limits))

