"""Make a self-contained local proof of the actual lettering. Input is read-only.
Usage: python specimen.py ORIGINALS selection.json proof.html
       python specimen.py --book selection.json
Requires Pillow for image directories, PyMuPDF for a source PDF.
"""
from pathlib import Path
import argparse, base64, hashlib, io, json, re, shutil, subprocess, tempfile, sys
if __name__ == '__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parent))
from workspace_fonts import trial_face

def render_samples(fonts, groups):
    """Build the font × sample matrix before writing a standalone HTML file."""
    if not fonts:
        raise ValueError('分组试排须提供可用字体。')
    specs=[]
    for item in fonts:
        if isinstance(item,str):
            item={'name':item}
        name=item['name'].strip()
        family=item.get('family',name).strip()
        local=item.get('local',family).strip()
        weight=item.get('weight',400)
        if any(not v or len(v)>100 or re.search(r'[\x00-\x1f\x7f]',v) for v in (name,family,local)):
            raise ValueError('请填写有效的字体名、字族与本机名称')
        if type(weight)!=int or not 1<=weight<=999 or any(f['name']==name for f in specs):
            raise ValueError('请分开标注不同字重且使用唯一名称：'+name)
        face=trial_face(dict(name=name,family=family,local=local,weight=weight,sha256=item.get('sha256','')))
        if any(f['name']==face['name'] for f in specs):
            raise ValueError('同一工作区字面只列一次：'+face['name'])
        specs.append(face)
    shell=shutil.which('powershell.exe') or shutil.which('pwsh.exe')
    if not shell:
        raise RuntimeError('本机位图试排需要 Windows PowerShell 和 WPF。')
    phrases=[{'zh':s['zh']} for g in groups for s in g['samples']]
    with tempfile.TemporaryDirectory() as folder:
        config=Path(folder)/'input.json'
        output=Path(folder)/'output.json'
        config.write_text(json.dumps(dict(fonts=specs,groups=[dict(samples=phrases)]),ensure_ascii=False),encoding='utf-8')
        script=Path(__file__).resolve().with_name('render_samples.ps1')
        subprocess.run([shell,'-NoProfile','-NonInteractive','-STA','-File',str(script),str(config),str(output)],check=True)
        faces=json.loads(output.read_text(encoding='utf-8-sig'))
    if [f['name'] for f in faces]!=[f['name'] for f in specs] or any(len(f['samples'])!=len(phrases) for f in faces):
        raise ValueError('试字数量与原字清单不一致')
    return faces

def build(source, selection, output, *, auto_fonts=False, renderer=None):
    cfg=json.loads(selection.read_text(encoding='utf-8-sig'))
    title=cfg['title'].strip()
    groups=cfg['groups']
    if not title or not (1 <= len(groups) <= 7):
        raise ValueError('需要书名及一到七组实际字样')
    if not output.suffix.lower()=='.html' or output.exists():
        raise FileExistsError('请用新的 HTML 文件名，保留上一版')
    data={'title':title,'groups':[],'fonts':cfg.get('fonts',[])}
    grouped=any('zh' in s or 'use' in s for g in groups for s in g['samples'])
    if not grouped and len(groups)>5:
        raise ValueError('简表支持一至五组，六、七组请使用含 zh 和 use 的分组试排')
    if not grouped and not all(isinstance(f,str) and f.strip() for f in data['fonts']):
        raise ValueError('字体名需要是非空字符串')
    pdf=None
    if source.is_file() and source.suffix.lower()=='.pdf':
        import pymupdf as fitz
        pdf=fitz.open(source)
        if pdf.is_encrypted:
            raise PermissionError('请使用可直接阅读的原稿')
        if pdf.layer_ui_configs() and 'hide_layers' not in cfg:
            raise ValueError('带图层的 PDF 须指定 hide_layers 列表，确认裁的是日文原字')
        for layer in cfg.get('hide_layers',[]):
            info=pdf.layer_ui_configs()
            match=[s for s in info if s.get('text')==layer]
            if len(match)!=1:raise ValueError('图层不唯一或不存在 '+str(layer))
            pdf.set_layer_ui_config(match[0]['number'],action=2)
    elif source.is_dir():
        from PIL import Image
    else:
        raise ValueError('原件应为图片目录或 PDF')
    for i,g in enumerate(groups):
        optional=g.get('optional',False)
        if type(optional)!=bool or (optional and i==0):
            raise ValueError('optional 必须为布尔值，首组 A 须独立选字')
        if not grouped and ((optional and i!=len(groups)-1) or (i==4 and not optional)):
            raise ValueError('简表只允许最后一组可选，若有第五组则必须可选')
        if not 1<=len(g['samples'])<=3:
            raise ValueError('每组放一到三处字样，能找到时取两处')
        grp={k:g[k].strip() for k in ('name','cue')}
        if not grouped:grp['demo']=g['demo'].strip()
        if not all(grp.values()):raise ValueError('类别、形态说明和中文试字不能为空')
        grp.update(key=chr(65+i),optional=optional,samples=[])
        for sample in g['samples']:
            page=sample['page']
            xy=sample['box']
            if type(page)!=int or page<1 or len(xy)!=4 or any(type(v)!=int or v<0 for v in xy):
                raise ValueError('page 从 1 计数，box 为整数 x y w h')
            x,y,w,h=xy
            if min(w,h)<8 or max(w,h)>3200:raise ValueError('请截取清晰的局部字样')
            if pdf is not None:
                pg=pdf[page-1]
                rect=fitz.Rect(x,y,x+w,y+h)
                if rect not in pg.rect:raise ValueError(f'第 {page} 页截取越界')
                blob=pg.get_pixmap(clip=rect,alpha=False).tobytes('png')
            else:
                p=(source/sample['file']).resolve()
                if not p.is_relative_to(source.resolve()) or p.suffix.lower() not in ('.png','.jpeg','.jpg','.webp','.bmp','.tif','.tiff','.avif'):
                    raise ValueError('图片须在原件目录内')
                with Image.open(p) as img:
                    if x+w>img.width or y+h>img.height:raise ValueError(f'{p.name} 截取越界')
                    b=io.BytesIO()
                    # Copy a rectangle of the source at native resolution, with no resampling.
                    patch=img.crop((x,y,x+w,y+h))
                    if patch.mode not in ('L','RGB','RGBA','P','1'):patch=patch.convert('RGB')
                    patch.save(b,format='PNG')
                    blob=b.getvalue()
            entry=dict(page=page,box=xy,caption=sample['caption'],url='data:image/png;base64,'+base64.b64encode(blob).decode('ascii'))
            if grouped:
                use=sample.get('use','').strip()
                zh=sample.get('zh','').strip()
                if not use or not entry['caption'].strip() or not re.fullmatch(r'[^/\r\n]{1,5}(/[^/\r\n]{1,5})?',zh):
                    raise ValueError(f'第 {page} 页请填写用途、原文和一至两列试字，每列一至五字')
                entry.update(file=source.name if pdf else sample['file'],use=use,zh=zh)
            grp['samples'].append(entry)
        data['groups'].append(grp)
    if pdf:pdf.close()
    if grouped:
        if renderer is not None:
            data['faces']=renderer(data['fonts'],data['groups'])
        elif auto_fonts:
            from specimen_fonts import render
            data['faces']=render(data['groups'],source.parent.resolve(),data['fonts'])
        else:
            data['faces']=render_samples(data['fonts'],data['groups'])
        data['fonts']=[f['name'] for f in data['faces']]
    write_proof(data,output,grouped)


def refresh_fonts(previous,output):
    """Reuse the exact same grouped proof data without executing the old page or reading originals."""
    if not previous.is_file() or previous.stat().st_size>96*1024*1024:
        raise ValueError('请选择本机已有的分组试字 HTML。')
    if output.suffix.lower()!='.html' or output.exists():
        raise FileExistsError('请用新文件名，保留上一版。')
    old=previous.read_text('utf-8-sig')
    block=re.search(r'<script type="application/json" id="data">(.*?)</script>',old,re.S)
    if not block:
        raise ValueError('该页没有标准分组数据，无法复用样本。')
    cfg=json.loads(block[1])
    key=cfg.pop('key','')
    raw=json.dumps(cfg,ensure_ascii=False,separators=(',',':'),sort_keys=True)
    if hashlib.sha256(raw.encode()).hexdigest()[:20]+'-group1'!=key:
        raise ValueError('试字页数据已变化，未刷新。')
    groups=cfg['groups']
    if not isinstance(groups,list) or not 1<=len(groups)<=7 or not isinstance(cfg.get('title'),str):
        raise ValueError('试字分组无效。')
    for i,g in enumerate(groups):
        if g.get('key') != chr(65+i) or not 1<=len(g['samples'])<=3:
            raise ValueError('组号或样本数无效。')
        for s in g['samples']:
            if (not re.fullmatch(r'[^/\r\n]{1,5}(/[^/\r\n]{1,5})?',s['zh']) or
                    not re.fullmatch(r'data:image/(png|jpeg|webp);base64,[A-Za-z0-9+/=]+',s['url'])):
                raise ValueError('样本内容格式无效。')
    from specimen_fonts import render
    folder=previous.resolve().parent
    if folder.name=='工作台校样':folder=folder.parent
    faces=render(groups,folder)
    data=dict(title=cfg['title'],groups=groups,fonts=[f['name'] for f in faces],faces=faces)
    write_proof(data,output,True)


def write_proof(data,output,grouped):
    groups=data['groups']
    # WPF's PowerShell hashtables can return fields in a different order each run.
    # Preserve the original insertion order for legacy proof IDs.
    payload=json.dumps(data,ensure_ascii=False,separators=(',',':'),sort_keys=grouped)
    data['key']=hashlib.sha256(payload.encode()).hexdigest()[:20]
    if grouped:data['key']+='-group1'
    template='grouped-proof.html' if grouped else 'proof.html'
    tmpl=(Path(__file__).resolve().parents[1]/'assets'/template).read_text('utf-8-sig')
    if grouped:tmpl=tmpl.replace('__DATA__','<!--PROOF_DATA-->')
    inline=json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c').replace('>',r'\u003e').replace('&',r'\u0026')
    if tmpl.count('<!--PROOF_DATA-->')!=1:raise ValueError('缺少样张数据槽')
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x',encoding='utf-8') as f:f.write(tmpl.replace('<!--PROOF_DATA-->',inline))
    print(f"{output.name} · {len(groups)} 组 · {sum(len(g['samples']) for g in groups)} 个原字局部 · {data['key']}")


def next_book_proof(book):
    folder = book / '工作台校样'
    versions = (int(m[1]) for file in folder.glob('选字*.html')
                if (m := re.fullmatch(r'选字([0-9]{1,9})\.html', file.name, re.I)))
    return folder / f'选字{max(versions, default=0)+1:02}.html'


def proof_link(output):
    # Preserve readable Chinese and drive letters, escape Markdown/URL delimiters.
    from urllib.parse import quote
    path = re.sub(r'[%#?()\[\]<>\s]', lambda m: quote(m[0]), output.resolve().as_posix())
    return f'[打开选字页]({path})'


def publish_book_proof(output):
    """Publish only a versioned basename for a resumed conversation, never proof data."""
    folder = output.absolute().parent
    if folder.name != '工作台校样' or not re.fullmatch(r'选字[0-9]{2,9}\.html', output.name):
        return
    scratch = folder.parent / '临时'
    try:
        if not scratch.is_dir() or scratch.resolve() != scratch:
            return
        with tempfile.TemporaryDirectory(dir=scratch) as tmp:
            stamp = Path(tmp) / '.shiba-font-proof'
            stamp.write_text(output.name, encoding='utf8')
            stamp.replace(scratch / stamp.name)
    except OSError:
        pass  # The HTML and direct link are usable even if progress metadata is read-only.


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    mode=ap.add_mutually_exclusive_group()
    mode.add_argument('--book',action='store_true',help='在本稿目录用 原稿/ 和指定选区 JSON 生成 工作台校样/选字NN.html。')
    mode.add_argument('--refresh-fonts',action='store_true',help='仅重扫字库和重排中文试样。参数为旧版 HTML 和新版 HTML。')
    ap.add_argument('--only-listed',action='store_true',help='仅按输入清单渲染指定字面')
    ap.add_argument('paths',type=Path,nargs='+')
    args=ap.parse_args()
    output=args.paths[-1]
    if args.book and len(args.paths)==1:
        book=Path.cwd()
        output=next_book_proof(book)
        build(book/'原稿',args.paths[0],output,auto_fonts=not args.only_listed)
    elif args.refresh_fonts and len(args.paths)==2 and not args.only_listed:
        refresh_fonts(*args.paths)
    elif not args.book and not args.refresh_fonts and len(args.paths)==3:
        build(*args.paths,auto_fonts=not args.only_listed)
    else:
        ap.error('需要 --book 选区.json、原稿目录 选区.json 新版.html，或 --refresh-fonts 旧版.html 新版.html')
    publish_book_proof(output)
    print(proof_link(output))

