"""Preflight all layers before running LaMa. Only reuse signed work from this page."""
import hashlib,json,math
from PIL import ImageColor
from desk_review import ensure,ReviewError,digest,read,save

def _finite(x):
    return type(x) in (int,float) and abs(x)<1e9 and math.isfinite(x)

def check_config(cfg,size,fonts):
    width,height=size
    page=cfg["page"]
    errors=[]
    def problem(location,text):
        if len(errors)<6:errors.append(f"{location} {text}")
    def rectangle(place,value):
        if not isinstance(value,list) or len(value)!=4 or any(type(x)!=int for x in value):
            problem(place,"填 [左,上,宽,高] 四个整数")
            return
        x,y,w,h=value
        if x<0 or y<0 or w<=0 or h<=0:
            problem(place,f"左上不能为负，宽高须大于零。原图 {width}×{height}")
        elif x+w>width or y+h>height:
            problem(place,f"右下到 {x+w}×{y+h}，超出原图 {width}×{height}。末两项填宽高，不能填右下坐标")
    for field,limit in [('erase',4096),('protect',512),('layers',512)]:
        rows=cfg.get(field,[] if field=="protect" else None)
        ensure(isinstance(rows,list) and len(rows)<=limit,f"第 {page} 页 {field} 要用数组，最多 {limit} 项，无内容请填 []。")
        if field!='layers':
            for i,v in enumerate(rows,1):rectangle(f"{field} 第{i}项",v)
    for i,layer in enumerate(cfg['layers'],1):
        at=f"框{i}"
        if not isinstance(layer,dict):
            problem(at,"layers 每项用对象，至少包含 text、box、size、font")
            continue
        rectangle(at+" box",layer.get("box"))
        font=layer.get('font')
        if (type(font)!=str or font not in fonts) and len(errors)<6:
            from fit_hint import face_hint
            problem(at,face_hint(font,fonts))
        size=layer.get('size')
        if type(size)!=int or not 6<=size<=512:problem(at,"size 填 6 到 512 的整数像素")
        text=layer.get("text")
        if type(text)!=str or not 1<=len(text)<=800 or not all(row.strip() for row in text.split("\n")):
            problem(at,"text 需要 1 至 800 字，换列不能留空行")
        elif isinstance(size,int) and 6<=size<=512:
            rows=text.split("\n")
            if round(size*1.18)*len(rows)*size*max(map(len,rows))>=16000000:
                problem(at,"文字图层过大，请分段")
        stroke=layer.get("stroke",0)
        if type(stroke)!=int or not 0<=stroke<=24:problem(at,"stroke 填 0 至 24 的整数")
        for field in ("color","strokeColor"):
            if field in layer:
                try:
                    color=layer[field]
                    if type(color)!=str or len(color)>64 or len(ImageColor.getrgb(color))!=3:raise ValueError()
                except (TypeError,ValueError,AttributeError):problem(at,field+" 填 #RRGGBB")
        if "sourceBox" in layer:rectangle(at+" sourceBox",layer["sourceBox"])
        if "safe" in layer:
            contour=layer["safe"]
            if type(contour)==list and len(contour)==4 and type(contour[0])==int:
                rectangle(at+" safe",contour)
            elif not (isinstance(contour,list) and 3<=len(contour)<=80 and
                      all(isinstance(p,list) and len(p)==2 and all(type(c)==int for c in p)
                          and 0<=p[0]<width and 0<=p[1]<height for p in contour)):
                problem(at,"safe 填净空矩形，或 3 至 80 个原图内的 [x,y] 轮廓点")
        for k in ("angle","sourceAngle","sourceSize"):
            if k in layer and (not _finite(layer[k]) or k=="sourceSize" and not 0<layer[k]<=4096):
                problem(at,k+" 需要有效数值")
        for k in ("vertical","sourceVertical"):
            if k in layer and type(layer[k])!=bool:problem(at,k+" 填 true 或 false")
        group=layer.get("group","")
        if type(group)!=str or len(group)>64:problem(at,"group 用不超过 64 字的组名")
    if errors:raise ReviewError(f"第 {page} 页尚未写入。"+"。".join(errors)+"。")

def tile(typeset,ws,fonts,page,i,layer,*,direction=None,requested=None):
    try:
        if direction and direction.get("along"):
            import ink_letter
            try:
                return ink_letter.tile(typeset,ws,fonts,layer,direction)
            except ink_letter.NoFit as e:
                if requested is None or layer.get("flow","auto")!="auto":
                    raise
                layer.clear()
                layer.update(requested)
                direction.update(along=False,used="",fallback=str(e)+"，已沿用指定排法。")
        return typeset(ws,fonts,layer["font"],layer["size"],layer["text"],layer.get("vertical",True),layer.get("angle",0))
    except (ValueError,TypeError,OSError,KeyError,OverflowError,ReviewError) as e:
        detail=str(e) if isinstance(e,ReviewError) else "无法取得字形。核对字体全名、激活状态、文字和字号。"
        raise ReviewError(f"第{page}页框{i} {detail}") from None

def regions(mask):
    """The model sees 96 pixels of context on all four sides of a 512 tile."""
    width,height=mask.size
    for y in range(0,height,512):
        for x in range(0,width,512):
            rect=x,y,min(x+512,width),min(y+512,height)
            if not mask.crop(rect).getbbox():continue
            yield rect,(max(0,x-96),max(0,y-96),min(width,x+608),min(height,y+608))

def region_marks(mask):
    # Include the neighbourhood, even when its changed pixels fall outside the output tile.
    return {f"{rect[0]},{rect[1]}":hashlib.sha256(mask.crop(context).tobytes()).hexdigest()
            for rect,context in regions(mask)}

def split_clean(im,mask,carry=None):
    out=im.copy()
    todo=[]
    for rect,context in regions(mask):
        if carry is not None and f"{rect[0]},{rect[1]}" in carry[1]:
            out.paste(carry[0].crop(rect),rect[:2],mask.crop(rect).point(lambda b:255 if b else 0))
        else:todo.append((rect,context))
    return out,todo

def clean_copy(ws,key,im,mask,page,inpaint,weights,*,plan=None):
    if not mask.getbbox():return im,None,False
    from pathlib import Path
    try:
        st=Path(weights).stat()
        model=[st.st_mtime_ns,st.st_size]
    except OSError:model=None
    # The agent cannot write to this ledger. No source bytes or image copies go into the ledger.
    criteria=dict(version=2,source=key,original=digest(ws,key),mask=hashlib.sha256(mask.tobytes()).hexdigest(),
                  dimensions=list(im.size),model=model)
    clean_file=f"工程/{page:03}-clean.png"
    record=f"校对台账/清底复用/{page:03}.json"
    if plan is None:
        blocks=region_marks(mask) if model else {}
    else:
        # The same pixels can be written with different model inputs or context windows.
        blocks=plan.marks()
        criteria.update(version=3,mask=hashlib.sha256(json.dumps(blocks,sort_keys=True).encode()).hexdigest())
    carry=None
    if model and ws.path(record).is_file() and ws.path(clean_file).is_file():
        try:
            receipt=read(ws,record)
            prior=receipt.get("basis",{})
            if all(prior.get(k)==v for k,v in criteria.items() if k!="mask") and digest(ws,clean_file)==receipt.get("output"):
                clean=ws.image(clean_file)
                if clean.size==im.size:
                    if prior==criteria:return clean,None,True
                    old=receipt.get("regions",{})
                    reuse={k for k,v in blocks.items() if old.get(k)==v}
                    if reuse:carry=clean,reuse
        except (ValueError,OSError,TypeError,AttributeError):pass
    if plan is None:out=inpaint(im,mask,carry=carry) if carry else inpaint(im,mask)
    else:out=inpaint(im,mask,plan=plan,carry=carry)
    return out,(record,criteria,blocks,len(carry[1]) if carry else 0),False

def mark_clean(ws,signature,encoded):
    if signature:
        ledger,basis,blocks,_=signature
        save(ws,ledger,dict(basis=basis,output=hashlib.sha256(encoded).hexdigest(),regions=blocks))

# An edit is bound to the full, previously rendered page. It never carries a file path of its own.
_LAYER_FIELDS=frozenset("text box size font vertical angle color stroke strokeColor group kind sourceBox sourceAngle sourceVertical sourceSize safe sourceKana sourceBoxes sourcePolarity flow".split())
_ARRAYS=("layers","erase","protect")

def _existing(ws,key,page):
    from desk_review import files
    n=f"{page:03}"
    name=f"工程/{n}.json"
    if ws.role=="汉化":
        from desk_review import original
        original(ws,page,key)
    else:
        ensure(ws.role=="嵌字" and key in ws.scope,"未授权当前原稿和对应的工程。")
    ensure(ws.allowed(name),"未授权当前原稿和对应的工程。")
    ensure(ws.path(name).is_file(),"本页还没有完整方案，先用 letter 提交全页。")
    paths=files(ws,n,key)
    ensure(len(paths)==4 and paths[-1]==name and all(ws.allowed(p) for p in paths),"本页不是已授权的可修改正文。")
    return paths

def _base(ws,paths):
    from desk_review import stamp
    payload=json.dumps(stamp(ws,paths),sort_keys=True,separators=(",",":")).encode()
    return hashlib.sha256(payload).hexdigest()[:16]

def require_current(ws,key,page,version):
    ensure(type(version)==str and version==_base(ws,_existing(ws,key,page)),
           "上次查看后本页文件已变化。先用 measure 查看最新方案，按新编号和 base 提交局部修改。")

def inspect_page(ws,key,request):
    page=request["page"]
    start=request.get("start",1)
    ensure(set(request)<={"page","inspect","start"} and request["inspect"] is True and type(start)==int and 1<=start<=4096,
           "查看时用 measure，填 page 和 inspect=true。start 是从 1 开始的编号。")
    files=_existing(ws,key,page)
    version=_base(ws,files)
    spec=read(ws,files[-1])
    ensure(spec.get('source')==key and spec.get("page")==page,"当前方案与原稿不匹配。")
    result={"page":page,"base":version,"count":{}}
    span=16
    for name in _ARRAYS:
        parts=spec.get(name,[])
        ensure(isinstance(parts,list),"请先检查已存工程的 "+name+"。")
        result["count"][name]=len(parts)
        rows={}
        for i,part in enumerate(parts[start-1:start-1+span],start):
            if name=="layers":
                ensure(isinstance(part,dict),"已存工程图层格式不对。")
                part={k:v for k,v in part.items() if k in _LAYER_FIELDS}
            rows[str(i)]=part
        result[name]=rows
    if start+span<=max(result["count"].values()):result["next"]=start+span
    return json.dumps(result,ensure_ascii=False,separators=(",",":"))

def patched_page(ws,key,request):
    import re
    page=request["page"]
    patch=request.get("patch")
    ensure(set(request)=={"page","base","patch"} and isinstance(patch,dict) and patch and set(patch)<=set(_ARRAYS),
           "局部修改只填 page、base、patch。patch 内只改 layers、erase 或 protect，不要混入整页方案。")
    require_current(ws,key,page,request["base"])
    spec=read(ws,f"工程/{page:03}.json")
    ensure(spec.pop("source",None)==key and spec.get("page")==page,"本页方案和原稿不匹配。")
    spec.pop("measurement",None)
    changed=False
    for name,edits in patch.items():
        rows=spec.setdefault(name,[])
        ensure(isinstance(rows,list) and isinstance(edits,dict) and edits,name+" 用已有编号作键，从 1 开始。")
        count=len(rows)
        for where,values in edits.items():
            if where=="+" and name in ("erase","protect"):
                ensure(isinstance(values,list) and len(values)>0,"新增范围用数组，erase 可混合矩形和选区对象。")
                rows.extend(values)
                changed=True
                continue
            ensure(isinstance(where,str) and re.fullmatch("[1-9][0-9]{0,3}",where) and int(where)<=count,
                   f"本页 {name} 共 {count} 项，按 inspect 返回的编号修改。")
            i=int(where)-1
            if name=="layers":
                ensure(isinstance(rows[i],dict) and isinstance(values,dict) and values and set(values)<=_LAYER_FIELDS,
                       "文字层只提交有变化的字段。层数变化时请使用整页方案。")
                values={**rows[i],**values}
            else:
                ensure((isinstance(values,list) and len(values)==4) or (name=="erase" and isinstance(values,dict)),
                       "每个替换项填完整矩形，erase 还可填完整选区对象。")
            if rows[i]!=values:changed=True
            rows[i]=values
    ensure(changed,"这些值已在当前方案中，没有变化。请先核对现有成图。")
    return spec
