"""Offline manga review marks. Import attach_review from a local reader builder,
or run python review.py read feedback.html --reader 对照阅读.html.
The feedback file is untrusted data. Never open it as a script to extract notes.
"""
from pathlib import Path
from base64 import b64encode, b64decode
from hashlib import sha256
from urllib.parse import quote
import argparse
import io
import json
import re

from PIL import Image

ASSETS = Path(__file__).resolve().parents[1] / 'assets'
SCHEMA = 'koharu-review-1'
KINDS = {'arrow':'箭头 · 指向处有问题，需核查', 'dashed':'虚线框 · 排版需要改进',
         'solid':'实线框 · 影响阅读的大错误'}
SIDES = {'source':'原稿', 'final':'简中', 'previous':'校订前',
         'beforeClean':'原清底', 'clean':'清底'}
MAX_COUNT = 2000
MAX_NOTE = 2000


def compact(obj):
    return (json.dumps(obj, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
            .replace('&',r'\u0026').replace('<',r'\u003c').replace('>',r'\u003e')
            .replace('\u2028',r'\u2028').replace('\u2029',r'\u2029'))


def image_info(entry):
    if isinstance(entry,str) and entry.startswith('data:image/'):
        head, body = entry.split(',',1)
        if head not in ['data:image/'+f+';base64' for f in ('png','webp','jpeg')]:
            raise ValueError('只接受本地 PNG、JPEG、WEBP')
        data = b64decode(body,validate=True)
        name = ''
    else:
        p = Path(entry)
        data = p.read_bytes()
        name = p.name
    with Image.open(io.BytesIO(data)) as im:
        if im.format not in ('JPEG','PNG','WEBP'):
            raise ValueError('请为校对网页提供 PNG、JPEG 或 WEBP 图片')
        mime = Image.MIME[im.format]
        size = list(im.size)
        im.verify()
    return name, size, sha256(data).hexdigest(), 'data:'+mime+';base64,'+b64encode(data).decode('ascii')


def assets_for(output, folder, key, pair):
    """Local generated image payload, used only when exporting the marked pages."""
    directory = Path(folder).resolve()
    rel = directory.relative_to(Path(output).resolve().parent)
    directory.mkdir(parents=True,exist_ok=True)
    filename = 'p-'+key[:24]+'.js'
    script = directory / filename
    code = ('"use strict";document.currentScript.krPair='+compact(pair)+';\n').encode('ascii')
    if not script.exists():
        with script.open('xb') as stream:
            stream.write(code)
    elif script.read_bytes() != code:
        raise ValueError('图源与索引不一致，请换一个图源目录后重建')
    return quote((rel/filename).as_posix(), safe='/-._')


def attach_review(html, output, title, pages, adapter, *, assets_dir=None, book_id=None):
    """Return HTML with an offline review toolbar. Does not write the reader.
    pages in viewer order: dicts with source, final paths; optional page (1-based),
    pageId, sourceName, finalName, text, box (original xywh for cropped proofs),
    pageSize ([W,H] for proofs), viewId. Paths are relative to the build cwd.
    adapter is a trusted JavaScript object expression with before, index(), slots(),
    jump(i), optional fit(), and optional pair(i) for already embedded proof images.
    """
    if not title.strip() or not pages or 'id="kr-config"' in html or html.count('</body>')!=1:
        raise ValueError('书名、页面或模板无效，或已安装标记工具')
    if not assets_dir and not re.search(r'\bpair\b',adapter):
        raise ValueError('请提供 assets_dir 或内嵌图像 pair(i)')
    items=[]
    for i,rec in enumerate(pages):
        a, b = (image_info(rec[k]) for k in ('source','final'))
        if a[1]!=b[1]:
            raise ValueError(f'第 {i+1} 组原稿和成稿尺寸不一致')
        width,height=rec.get('pageSize',a[1])
        x,y,w,h=rec.get('box',[0,0,*a[1]])
        pg=rec.get('page',i+1)
        if (any(type(v)!=int for v in (pg,width,height,x,y,w,h)) or
                pg<1 or [w,h]!=a[1] or min(x,y)<0 or min(w,h)<2 or
                x+w>width or y+h>height):
            raise ValueError(f'第 {i+1} 组页码或校样选区无效')
        key=sha256((a[2]+b[2]).encode()).hexdigest()
        p=dict(page=pg, pageId=str(rec.get('pageId','')), viewId=str(rec.get('viewId',i+1)),
               source=rec.get('sourceName',a[0]) or f'{pg:03d} 原稿',
               final=rec.get('finalName',b[0]) or f'{pg:03d} 成稿',
               size=[width,height], view=[x,y,w,h], imageId=key)
        if any(Path(str(p[k])).name!=p[k] or '/' in p[k] or '\\' in p[k] for k in ('source','final')):
            raise ValueError('导出中的文件名仅允许基本名')
        if assets_dir:
            p['asset']=assets_for(output,assets_dir,key,[a[3],b[3]])
        cues=[]
        for c in rec.get('text',[]):
            box=c.get('box',[])
            if len(box)!=4 or not all(type(v) in (int,float) for v in box):
                continue
            cues.append({k:c[k] for k in ('num','box','layerId','zh','center') if k in c})
        if cues:
            p['cues']=cues
        items.append(p)
    if len({p['viewId'] for p in items})!=len(items):
        raise ValueError('校样 viewId 不能重复')
    book_id=str(book_id or title.strip())
    identity=[{k:v for k,v in p.items() if k not in ('asset','cues')} for p in items]
    revision=sha256(compact([book_id,identity]).encode()).hexdigest()[:24]
    config=dict(schema=SCHEMA,title=title,bookId=book_id,revision=revision,
                kinds=KINDS,sides=SIDES,limit=MAX_COUNT,maxNote=MAX_NOTE,pages=items)
    def asset(name):
        return (ASSETS/name).read_text(encoding='utf-8-sig')
    code=asset('review.js')
    styles=asset('review.css')
    bar=asset('review-bar.html')
    # Permit local image payloads. No web origin is required.
    if assets_dir and 'Content-Security-Policy' in html:
        html=html.replace("script-src 'unsafe-inline';","script-src 'unsafe-inline' file:;")
    cfg_tag='<script type="application/json" id="kr-config">'+compact(config)+'</script>'
    wheel='<script>\n'+asset('wheel.js')+'\n</script>'
    html=html.replace('</head>','<style>\n'+styles+'\n</style>\n'+cfg_tag+'\n'+wheel+'\n</head>',1)
    injection=('\n'+bar+'\n<script>\n'+code+'\n;window.koharuReview=mountKoharuReview('+
               adapter+');\n</script>\n')
    return html.replace('</body>',injection+'</body>')


def data_block(path, name):
    """Read the first JSON island without evaluating markup, images or any JavaScript."""
    with Path(path).open('rb') as f:
        raw=f.read(16*1024*1024+1)
    if raw.lstrip(b'\xef\xbb\xbf \r\n\t').startswith(b'{'):
        if len(raw)>16*1024*1024:
            raise ValueError('标记数据超过 16 MiB')
        return json.loads(raw.decode('utf-8-sig'))
    pattern=(r'<script type="application/json" id="'+re.escape(name)+r'">(.*?)</script>').encode()
    found=re.search(pattern,raw,re.S)
    if not found:
        raise ValueError('未找到标记数据，请使用「导出标记」得到的 HTML 或 JSON')
    return json.loads(found.group(1).decode('utf-8'))


def read_feedback(artifact,reader):
    cfg=data_block(reader,'kr-config')
    data=data_block(artifact,'kr-feedback')
    if (not all(isinstance(o,dict) for o in (cfg,data)) or cfg.get('schema')!=SCHEMA or
            any(data.get(k)!=cfg[k] for k in ('schema','bookId','title','revision'))):
        raise ValueError('不是这本书或稿次不同，请核对当时的对照网页')
    marks=data.get('marks')
    if not isinstance(marks,list) or not 0<len(marks)<=MAX_COUNT:
        raise ValueError('标记清单长度异常')
    seen=set()
    by_view={p['viewId']:p for p in cfg['pages']}
    for m in marks:
        if not isinstance(m,dict):
            raise ValueError('无效标记')
        view=by_view.get(m.get('viewId'))
        uid=m.get('id','')
        if (not view or not isinstance(uid,str) or not re.fullmatch('[A-Za-z0-9_-]{1,90}',uid)
                or uid in seen or not isinstance(m.get('kind'),str) or not isinstance(m.get('side'),str)
                or m.get('kind') not in KINDS or m.get('side') not in SIDES or
                not isinstance(m.get('note'),str) or len(m['note'].encode('utf-16-le'))>2*MAX_NOTE):
            raise ValueError('标记条目无效或编号重复')
        seen.add(uid)
        if any(m.get(k)!=view[k] for k in ('page','source','final','pageId','size','imageId')):
            raise ValueError('与当时的原稿、页码或成稿不一致')
        a,b,w,h=view['view']
        xy=m.get('points')
        if not isinstance(xy,list) or len(xy)!=4 or not all(type(v)==int for v in xy):
            raise ValueError('需要四个整数坐标')
        x,y,u,v=xy
        if (not (a<=x<a+w and a<=u<a+w and b<=y<b+h and b<=v<b+h) or
                (x==u and y==v) or (m['kind']!='arrow' and (x>=u or y>=v))):
            raise ValueError('标记坐标错误')
        if m['kind']=='arrow':
            if m.get('tip')!=[u,v]:
                raise ValueError('箭尖与线段坐标不符')
        elif m.get('box')!=[x,y,u-x,v-y]:
            raise ValueError('框线与范围坐标不符')
        if 'meaning' in m and m['meaning']!=KINDS[m['kind']]:
            raise ValueError('标记类型与说明不符')
    return data


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action',choices=['read'])
    ap.add_argument('feedback',type=Path)
    ap.add_argument('--reader',required=True,type=Path)
    ap.add_argument('--json',action='store_true',help='将完整数据写到标准输出')
    q=ap.parse_args()
    batch=read_feedback(q.feedback,q.reader)
    if q.json:
        print(json.dumps(batch,ensure_ascii=False,indent=2))
    else:
        print(batch['title'],batch['revision'],len(batch['marks']),'处')
        for m in sorted(batch['marks'],key=lambda m:(['solid','dashed','arrow'].index(m['kind']),m['page'])):
            x,y,u,v=m['points']
            where=f'箭尖 ({u}, {v})' if m['kind']=='arrow' else f'框 ({x}, {y}) 到 ({u}, {v})'
            print(f"{m['page']:03d}",m['source'],SIDES[m['side']],KINDS[m['kind']],where,
                  json.dumps(m['note'],ensure_ascii=False))
