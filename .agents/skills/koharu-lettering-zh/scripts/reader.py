"""Build a local, two-up reader with editable review marks.
Usage: python reader.py 工程/读本清单.json 对照阅读.html
Image paths in the manifest are relative to its folder. Only use locally prepared manifests.
"""
from pathlib import Path
from html import escape
from urllib.parse import quote
from PIL import Image
import argparse
import json
import re

from review import ASSETS, attach_review, compact

ADAPTER="""({
 before:'#mid',index:()=>n,
 slots:()=>[{img:$('jp'),side:'source'},{img:$('zh'),side:'final'}],
 jump:i=>{drawer(false);page(i);view('both');setZoom('fit')},
 fit:()=>size()
})"""


def build(info, base, output):
    """Return HTML, generating only the on-demand local review image payloads."""
    base,output=Path(base).resolve(),Path(output).resolve()
    title=info['title'].strip()
    manifest=info['pages']
    if not title or not manifest:
        raise ValueError('需要书名和有序书页')
    root=output.parent
    def path(value):
        p=(base/value).resolve()
        p.relative_to(root)
        if not p.is_file():
            raise FileNotFoundError(p.name)
        return p
    def link(p):
        return quote(p.relative_to(root).as_posix(),safe='/.-_')
    pages,views=[],[]
    for i,rec in enumerate(manifest):
        a,b=path(rec['source']),path(rec['final'])
        with Image.open(a) as im:
            w,h=im.size
        lines=[]
        for c in rec.get('text',[]):
            item={k:str(c.get(k,'')) for k in ('num','s','zh','ja','font','loc')}
            box=c.get('box')
            if box is not None:
                if len(box)!=4 or not all(type(v) in (float,int) for v in box) or min(box[2:])<=0:
                    raise ValueError(f'阅读页 {i+1} 缺少有效文字位置')
                item['box']=box
            lines.append(item)
        reading=rec.get('reading',[])
        if not all(isinstance(pair,(tuple,list)) and len(pair)==2 and
                   all(isinstance(s,str) for s in pair) for pair in reading):
            raise ValueError(f'阅读页 {i+1} 的译稿应为说话者和译文的二元组')
        pages.append(dict(title=rec.get('title',f'第 {i+1} 页'),filename=a.name,
                          description=rec.get('description',''),keep=bool(rec.get('keep',False)),
                          size=[w,h],text=lines,reading=reading,source=link(a),final=link(b)))
        views.append(dict(source=a,final=b,pageId=rec.get('pageId',''),text=rec.get('text',[])))
    places=max(3,len(str(len(pages))))
    settings=dict(title=title,actors=info.get('actors',[]),places=places)
    rating=info.get('rating','')
    href=link(path(info['transcript'])) if info.get('transcript') else ''
    values={'TITLE':escape(title),'OPTIONS':compact(settings),'TOTAL':str(len(pages)),
            'PLACES':str(places),'COUNT':str(len(pages)).zfill(places),'BOOK':compact(pages),
            'JS':(ASSETS/'reader.js').read_text('utf-8-sig'),
            'RATING':f'<span class="rating">{escape(rating)}</span>' if rating else '',
            'LINK':f'<a href="{href}" target="_blank" rel="noopener">完整译稿 ↗</a>' if href else ''}
    template=(ASSETS/'reader.html').read_text('utf-8-sig')
    out=re.sub(r'__([A-Z]+)__',lambda m: values[m[1]],template)
    return attach_review(out,output,title,views,ADAPTER,book_id=info.get('bookId'),
                         assets_dir=root/'工程'/'标记图源')


def render(manifest,output):
    manifest,output=Path(manifest),Path(output)
    if output.exists() or output.suffix.lower()!='.html':
        raise FileExistsError('请另存到新的 HTML 路径')
    info=json.loads(manifest.read_text('utf-8-sig'))
    html=build(info,manifest.parent,output)
    with output.open('x',encoding='utf-8') as f:
        f.write(html)
    print(output.name,len(info['pages']),'页，左右对照与返修标记')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest',type=Path)
    parser.add_argument('output',type=Path)
    params=parser.parse_args()
    render(params.manifest,params.output)
