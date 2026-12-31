"""Read cropped source and export pixels into an offline lettering comparison sheet.
python compare.py manifest.json output.html
Only use a manifest prepared on the local machine. Requires Pillow.
"""
from pathlib import Path
from functools import lru_cache
from PIL import Image
import io,json,base64,argparse,re
from review import attach_review

@lru_cache(maxsize=6)
def page(p):
    if p.suffix.lower() not in {'.png','.jpg','.jpeg','.webp','.tif','.tiff','.bmp','.avif'}:
        raise ValueError('输入必须是图片')
    with Image.open(p) as a:
        a.load()
        return a.copy()
def encode(im,rect):
    cut=im.crop(rect)
    if cut.mode not in ('1','L','RGB','RGBA','P'):cut=cut.convert('RGB')
    buf=io.BytesIO()
    cut.save(buf,format='PNG')
    return 'data:image/png;base64,'+base64.b64encode(buf.getvalue()).decode('ascii')
def check_sample(pages, info, ids, caches):
    """Check text anchor placement; the full rendered ink still needs inspection."""
    from verify_text import layer_index, _world, plain
    n = info["page"]
    if not isinstance(ids, list) or not ids or len(set(ids)) != len(ids):
        raise ValueError(f"{info['id']} layers 需要不重复的文字层 ID")
    if n > len(pages):
        raise ValueError(f"{info['id']} 超出快照页数")
    if n not in caches:
        pg = pages[n-1]
        matrices = {}
        _world(pg['layers'], matrices)
        caches[n] = (layer_index(pg), matrices)
    index, matrices = caches[n]
    x, y, w, h = info['box']
    for uid in ids:
        if uid not in index:
            raise ValueError(f"{info['id']} 对应页没有该层 {uid}")
        t, shown, _ = index[uid]
        if not shown or t['kind'] != 'text' or not plain(t['content']).strip():
            raise ValueError(f"{info['id']} 对应层并非可见非空文字 {uid}")
        a = matrices[uid]
        if not (x <= a[0][2] < x+w and y <= a[1][2] < y+h):
            raise ValueError(f"{info['id']} 选区没有覆盖目标文字定位点 {uid}")


def render(manifest,output):
    if output.suffix.lower()!='.html' or output.exists():
        raise FileExistsError('需另存为新的 HTML 文件')
    src=json.loads(manifest.read_text('utf-8-sig'))
    pages = []
    cache = {}
    if src.get('pages'):
        from book_check import pages as read_pages
        pages = read_pages((manifest.parent / src['pages']).resolve())
    page.cache_clear()
    layout=('source','previous','beforeClean','clean','final')
    start=src.get('start_mode','compare')
    if start not in ('compare','original','reading','proof','erase'):
        raise ValueError('start_mode 应为 compare、original、reading、proof 或 erase')
    views=[]
    data=dict(title=src['title'],start_mode=start,items=[])
    ids=set()
    for rec in src['items']:
        info={k:rec[k] for k in ('id','page','label','note','box')}
        if info['id'] in ids or not re.fullmatch('[A-Za-z0-9_-]+',info['id']):raise ValueError('标识重复或格式有误')
        ids.add(info['id'])
        if type(info['page'])!=int or info['page']<1:raise ValueError('阅读页从 1 开始')
        if any(type(i)!=int for i in info['box']):raise ValueError('坐标用整数像素')
        x,y,w,h=info['box']
        if x<0 or y<0 or min(w,h)<4:raise ValueError('选区无效')
        if 'layers' in rec:
            if not pages:
                raise ValueError('使用 layers 时请在校样清单提供 pages 快照路径')
            check_sample(pages, info, rec['layers'], cache)
        size=None
        for role in layout:
            if role=='beforeClean' and not rec.get(role):continue
            file=(manifest.parent/rec[role]).resolve()
            im=page(file)
            if size is None:
                size=im.size
                if pages:
                    if info['page'] > len(pages):raise ValueError('选区页数超过快照')
                    pg=pages[info['page']-1]['size']
                    if size != (pg['width'], pg['height']):raise ValueError('图片与工程尺寸不同 '+info['id'])
            if size!=im.size or x+w>size[0]or y+h>size[1]:
                raise ValueError('原图和各阶段输出须同尺寸，选区不可越界 '+info['id'])
            info[role]=encode(im,(x,y,x+w,y+h))
        p=dict(source=info['source'],final=info['final'],page=info['page'],viewId=info['id'],
               pageId=pages[info['page']-1]['id'] if pages else rec.get('pageId',''),
               sourceName=Path(rec['source']).name,finalName=Path(rec['final']).name,
               box=info['box'],pageSize=list(size))
        if rec.get('layers'):
            p['text']=[dict(layerId=uid,box=info['box'],num=info['id']) for uid in rec['layers']]
        views.append(p)
        data['items'].append(info)
    if not data['items']:raise ValueError('未指定校样')
    raw=json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c').replace('>',r'\u003e').replace('&',r'\u0026')
    tmpl=(Path(__file__).resolve().parents[1]/'assets'/'compare.html').read_text('utf-8-sig')
    if tmpl.count('<!--DATA-->')!=1:raise ValueError('模板错误')
    output.parent.mkdir(parents=True,exist_ok=True)
    adapter="""({
     before:'section.frame',index:()=>k,
     slots:()=>figs.map((fig,i)=>({img:fig.im,side:viewState(mode,rows[k].beforeClean).fields[i]})),
     jump:i=>{mode='compare';zoom=0;enhance=0;move(i)},
     pair:i=>[rows[i].source,rows[i].final],
     stage:(i,side)=>rows[i][side]
    })"""
    html=attach_review(tmpl.replace('<!--DATA-->',raw),output,data['title'],views,adapter)
    with output.open('x',encoding='utf-8')as f:f.write(html)
    page.cache_clear()
    print(output.name,len(data['items']),'groups')
if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('manifest',type=Path)
    a.add_argument('output',type=Path)
    args=a.parse_args()
    render(args.manifest,args.output)

