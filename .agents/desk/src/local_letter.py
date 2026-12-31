"""Fixed local LaMa inference and editable text layers for the workspace tool."""
import base64, io, json, math
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont,ImageOps,ImageFilter,ImageColor
from functools import lru_cache
import os

RUNTIME=Path(__file__).resolve().parents[2]/"资源"/"运行环境"
LAMA=Path("mayocream--lama-manga/snapshots/f91c85b26913b3e83f9877867b4c336da3675238/lama-manga.safetensors")

def model_root(*files):
    candidates=[os.environ.get("SHIBA_KOHARU_MODELS"), RUNTIME/"models"]
    config=RUNTIME/"koharu-models.path"
    if config.is_file():
        candidates.append(config.read_text(encoding="utf-8-sig").strip())
    for value in candidates:
        if not value:continue
        base=Path(value)
        if base.is_absolute() and all((base/file).is_file() for file in files):
            return base
    return RUNTIME/"models"

WEIGHTS=model_root(LAMA)/LAMA

def check(value):
    if not value:raise ValueError("invalid layout")

def inpaint(image,mask,*,carry=None,plan=None):
    check(min(image.size)>=32)
    from letter_guard import split_clean
    if plan is None:
        out,blocks=split_clean(image,mask,carry)
        todo=[(rect,region,None) for rect,region in blocks]
    else:
        from repair_masks import predict_region
        out=image.copy()
        for rect,color in plan.flats:out.paste(color,rect)
        todo=[]
        for key,rect,region,part in plan.pieces():
            if carry is not None and key in carry[1]:
                out.paste(carry[0].crop(rect),rect[:2],part)
            else:todo.append((rect,region,part))
    if not todo:return out
    import torch
    import numpy as np
    import torch.nn.functional as F
    from safetensors.torch import load_file
    torch.set_num_threads(4)
    weights=load_file(WEIGHTS,device="cpu")
    def get(k):
        v=weights.get(k)
        return v.float() if v is not None else None
    def conv(x,k,stride=1):
        w=get(k+".weight")
        p=w.shape[-1]//2
        if p:x=F.pad(x,[p]*4,mode="reflect")
        return F.conv2d(x,w,get(k+".bias"),stride)
    def bn(x,k):
        return F.relu(F.batch_norm(x,*(get(k+"."+a) for a in ("running_mean","running_var","weight","bias"))))
    def spectral(x,k):
        x=bn(conv(x,k+".conv1.0"),k+".conv1.1")
        f=torch.fft.rfft2(x,norm="ortho")
        y=torch.view_as_real(f).permute(0,1,4,2,3).flatten(1,2)
        y=bn(conv(y,k+".fu.conv_layer"),k+".fu.bn")
        y=y.reshape(f.size(0),f.size(1),2,f.size(2),f.size(3)).permute(0,1,3,4,2).contiguous()
        z=torch.fft.irfft2(torch.view_as_complex(y),s=x.shape[-2:],norm="ortho")
        return conv(x+z,k+".conv2")
    def predict(im,m):
        t=torch.from_numpy(np.array(im)).permute(2,0,1).float()[None]/255
        a=torch.from_numpy(np.array(m)).float()[None,None]/255
        x=F.pad(torch.cat((t*(1-a),a),1),(0,-im.width%8,0,-im.height%8),mode="reflect")
        for i in range(1,4):
            k=f"model.{i}"
            x=bn(conv(x,k+".ffc.convl2l",1 if i==1 else 2),k+".bn_l")
        l=bn(conv(x,"model.4.ffc.convl2l",2),"model.4.bn_l")
        g=bn(conv(x,"model.4.ffc.convl2g",2),"model.4.bn_g")
        for i in range(5,23):
            left,glob=l,g
            for j in (1,2):
                k=f"model.{i}.conv{j}"
                u=conv(l,k+".ffc.convl2l")+conv(g,k+".ffc.convg2l")
                v=conv(l,k+".ffc.convl2g")+spectral(g,k+".ffc.convg2g")
                l,g=bn(u,k+".bn_l"),bn(v,k+".bn_g")
            l,g=l+left,g+glob
        x=torch.cat((l,g),1)
        for i in (24,27,30):
            x=F.conv_transpose2d(x,get(f"model.{i}.weight"),get(f"model.{i}.bias"),2,1,1)
            x=bn(x,f"model.{i+1}")
        a=conv(x,"model.34").sigmoid()[0,:,:im.height,:im.width].permute(1,2,0)
        return Image.fromarray((a*255).round().byte().numpy())
    with torch.inference_mode():
        for rect,region,part in todo:
            x,y=rect[:2]
            if plan is None:
                patch=predict(image.crop(region),mask.crop(region))
                part=mask.crop(rect)
            else:
                patch=predict_region(predict,image.crop(region),plan.paint.crop(region))
            out.paste(patch.crop((x-region[0],y-region[1],rect[2]-region[0],rect[3]-region[1])),(x,y),part)
    return out

def encode(im,fmt="PNG"):
    b=io.BytesIO()
    im.save(b,format=fmt,quality=97,subsampling=0)
    return b.getvalue()

def coverage(path,index=0):
    stat = Path(path).stat()
    return _coverage(path,index,stat.st_mtime_ns,stat.st_size)

@lru_cache(maxsize=10)
def _coverage(path,index,mtime,size):
    from fontTools.ttLib import TTFont
    with TTFont(path,fontNumber=index) as face:return set(face.getBestCmap())

def typeset(ws,fonts,name,sz,text,vertical=True,angle=0,*,wrapped=False,loaded=None):
    check(type(sz)==int and 6<=sz<=512 and (0<len(text)<=800 or wrapped and 0<len(text)<=1600 and len(text.replace("\n",""))<=800) and math.isfinite(angle))
    entry=fonts[name]
    if not isinstance(entry,str):
        from desk_access import Live
        if isinstance(entry,Live):
            from system_fonts import raster
            lines=text.split("\n")
            check(all(lines) and round(sz*1.18)*len(lines)*sz*max(map(len,lines))<16000000)
            return raster(entry.name,sz,text,vertical,angle)
    if isinstance(entry,str):
        fontpath=ws.path("字体/"+entry)
        index=0
    else:
        from desk_access import Face, solid
        check(isinstance(entry,Face))
        fontpath=solid(entry.path)
        index=entry.index
    check(fontpath.is_file())
    chars=coverage(fontpath,index)
    missing="".join(sorted({c for c in text if not c.isspace() and ord(c) not in chars}))
    lines=text.split("\n")
    check(all(lines))
    # Keep a single face open for the current page. A Windows font in a Unicode
    # path can otherwise be read entirely into memory for every individual mark.
    key=(fontpath,index,sz,fontpath.stat().st_mtime_ns)
    if loaded is not None and key in loaded:
        face=loaded[key]
    else:
        face=ImageFont.truetype(str(fontpath),sz,index=index)
        if loaded is not None:
            loaded.clear()
            loaded[key]=face
    gap=round(sz*1.18)
    w,h=gap*len(lines),sz*max(map(len,lines))
    check(w*h<16000000)
    if not vertical:w,h=h,w
    tile=Image.new("L",(w+2*sz,h+2*sz))
    d=ImageDraw.Draw(tile)
    for i,line in enumerate(lines):
        for j,c in enumerate(line):
            x,y=(w-(i+.5)*gap,(j+.5)*sz) if vertical else ((j+.5)*sz,(i+.5)*gap)
            if vertical:
                alt=dict(zip("，。！？（）「」『』：；…—","︐︒︕︖︵︶﹁﹂﹃﹄︓︔︙︱")).get(c,c)
                if ord(alt) in chars:c=alt
            a,b,r,t=face.getbbox(c)
            d.text((round(x+sz-(a+r)/2),round(y+sz-(b+t)/2)),c,font=face,fill=255)
    if angle:tile=tile.rotate(angle,expand=True,resample=Image.Resampling.BICUBIC)
    check(tile.getbbox())
    return tile.crop(tile.getbbox()),missing

def samples(ws,faces,groups,fonts):
    result=[]
    loaded={}
    for name in faces:
        rows=[]
        for group in groups:
            for sample in group["samples"]:
                mask,missing=typeset(ws,fonts,name,42,sample["zh"].replace("/","\n"),loaded=loaded)
                im=Image.new("RGB",(mask.width+12,mask.height+12),"white")
                im.paste("black",(6,6,6+mask.width,6+mask.height),mask)
                rows.append(dict(src="data:image/png;base64,"+base64.b64encode(encode(im)).decode("ascii"),missing=missing))
        result.append(dict(name=name,local=name,weight=getattr(fonts[name],"weight",400),samples=rows))
    return result

def render(ws,key,cfg,fonts,*,guarded=False,measure=False,base=None,probe=False):
    """probe returns measured geometry and masks only, before cleanup or any write."""
    if probe:guarded=measure=True
    page=cfg["page"]
    check(type(page)==int and 1<=page<=9999)
    im=ws.image(key)
    original=cfg
    plan=None
    if guarded:
        import letter_guard,repair_masks
        cfg=repair_masks.validate(cfg,im.size,fonts)
    def bounds(box):
        x,y,w,h=box
        check(all(type(i)==int for i in box) and min(w,h)>0 and min(x,y)>=0 and x+w<=im.width and y+h<=im.height)
        return x,y,w,h
    check(len(cfg["erase"])<=4096 and len(cfg["layers"])<=512)
    if guarded:
        import plate_guard,fit_hint
        mask,locked=plate_guard.union_erase(cfg,im.size)
    else:
        mask=Image.new("L",im.size)
        for box in cfg["erase"]:
            x,y,w,h=bounds(box)
            mask.paste(255,(x,y,x+w,y+h))
    directions={};flow_alerts=[];requested=cfg["layers"]
    if guarded:
        import ink_flow
        if probe or ink_flow.active(ws):
            cfg,directions,flow_alerts=ink_flow.arrange(ws,im,cfg,locked,fonts,measure)
    stamp=typeset
    if directions:
        from functools import partial
        stamp=partial(typeset,loaded={})
    layers=[];tiles=[];problems=[];metrics=[];missing_rows=[]
    from desk_review import ensure
    ensure(isinstance(cfg.get("protect",[]),list) and len(cfg.get("protect",[]))<=512,"protect 用需要保护的矩形数组。")
    for index,a in enumerate(cfg["layers"],1):
        x,y,w,h=bounds(a["box"])
        if guarded:
            direction=directions.get(index)
            tile,missing=letter_guard.tile(stamp,ws,fonts,page,index,a,direction=direction,requested=requested[index-1])
            if direction and direction.get("fallback"):
                flow_alerts.append(dict(code="direction",box=a["box"],what=f"框{index} "+direction["fallback"]))
            if missing:
                missing_rows.append((index,a,missing))
                continue
        else:
            tile,missing=typeset(ws,fonts,a["font"],a["size"],a["text"],a.get("vertical",True),a.get("angle",0))
        ensure(not missing,f"第{page}页框{index} 当前字体缺字，先补入所选工作字面再重排。")
        tx,ty=x+(w-tile.width)//2,y+(h-tile.height)//2
        stroke=a.get("stroke",0)
        check(type(stroke)==int and 0<=stroke<=24)
        # A layout box is a positioning hint. Actual clipping at the canvas
        # boundary or a collision with a protected region would lose content.
        overflow=tile.width+stroke*2>w or tile.height+stroke*2>h
        if overflow:
            clipped=min(tx-stroke,ty-stroke,im.width-tx-tile.width-stroke,im.height-ty-tile.height-stroke)<0
            suggestion=fit_hint.split_hint(typeset,ws,fonts,a) if guarded and (clipped or measure) and len(problems)<6 else ""
            if clipped:
                problems.append(f"框{index} 越界，含描边越出画布，墨迹 {tile.width+stroke*2}×{tile.height+stroke*2}，排版框 {w}×{h}"+suggestion)
                continue
            if measure:
                metrics.append(f"框{index} 墨迹越出排版框，仍在画布内，仅供参考。"+suggestion)
        if index in directions:
            if not overflow:tx,ty=ink_flow.position(directions[index],a,tile,tx,ty)
            ink_flow.record_place(directions[index],tx,ty,a,tile)
        if measure:metrics.append(f"框{index} 含描边 {tile.width+stroke*2}×{tile.height+stroke*2}，左右共余 {w-tile.width-stroke*2}，上下共余 {h-tile.height-stroke*2} px")
        if stroke:
            outline=ImageOps.expand(tile,stroke).filter(ImageFilter.MaxFilter(2*stroke+1))
            layers.append((outline,tx-stroke,ty-stroke,ImageColor.getrgb(a.get("strokeColor","#ffffff"))))
        tiles.append((outline,tx-stroke,ty-stroke) if stroke else (tile,tx,ty))
        layers.append((tile,tx,ty,ImageColor.getrgb(a.get("color","#000000"))))
    if missing_rows:
        problems=fit_hint.missing_groups(ws,fonts,missing_rows)+problems
    if problems:
        extra=f"。另有 {len(problems)-6} 处" if len(problems)>6 else ""
        if directions:
            for i,msg in enumerate(problems):
                idx=next((j for j in directions if msg.startswith(f"框{j} ")),None)
                if idx is not None:problems[i]=msg+"。"+ink_flow.line(directions[idx])
        ensure(False,f"第{page}页暂未清底。"+"。".join(problems[:6])+extra+"。请调整后重试。")
    if guarded:
        plate_guard.protected(locked,tiles)
        import proof_guard,desk_review
        enabled=not probe and ws.path(proof_guard.CAPS).is_file() and desk_review.read(ws,proof_guard.CAPS).get("adaptive_erase") is True
        choices=repair_masks.selections(original["erase"],cfg,im,enabled)
        if any(isinstance(p,dict) for p in choices):
            interiors=()
            if not probe and any(isinstance(p,dict) and p.get("mode")=="paper" for p in choices):
                from koharu_dialogue import interiors_for
                interiors=interiors_for(ws,key,page)
            plan=repair_masks.Plan(im,choices,cfg,locked,tiles,interiors=interiors)
            mask=plan.write
            metrics.insert(0,plan.summary())
    if measure:
        flow_hints=[a["what"] for a in flow_alerts]+[ink_flow.line(d) for d in directions.values()]
        if probe:
            return dict(cfg=cfg,tiles=tiles,mask=mask,locked=locked,plan=plan,directions=directions,
                        alerts=flow_alerts,metrics=metrics,flow=flow_hints)
        return "\n".join([f"第{page}页，按原图 {im.width}×{im.height} 实测，未写入。"]+flow_hints+fit_hint.preflight(im,mask,cfg,tiles)+metrics)[:8000]
    signature=None;reused=False
    if guarded:
        clean,signature,reused=letter_guard.clean_copy(ws,key,im,mask,page,inpaint,WEIGHTS,plan=plan)
    else:clean=inpaint(im,mask) if mask.getbbox() else im
    final=clean.copy()
    for tile,x,y,color in layers:final.paste(color,(x,y,x+tile.width,y+tile.height),tile)
    import desk_geometry
    evidence=desk_geometry.inspect(im,clean,final,cfg,tiles,selection=mask if plan else None,directions=directions)
    if guarded:
        additional,interiors=plate_guard.check_plate(im,clean,cfg,tiles,mask,locked)
        if plan:
            evidence["cleanup"]=plan.stats
            additional=plan.visible_alerts(im,clean)+additional
        if directions:
            evidence["directions"]=list(directions.values())
            additional=flow_alerts+additional
        evidence["interiors"]=interiors
        evidence["alerts"]=plate_guard.combine(additional,evidence["alerts"],im.size)
    stem=f"工程/{page:03}"
    dest=f"交付/zh-cn/{page:03}.jpg"
    if base is not None:
        letter_guard.require_current(ws,key,page,base)
    if not reused:
        clean_bytes=encode(clean)
        ws.out(stem+"-clean.png",clean_bytes)
        if guarded:letter_guard.mark_clean(ws,signature,clean_bytes)
    plan_bytes=json.dumps(dict(original,source=key,measurement=evidence),ensure_ascii=False,indent=2).encode("utf8")
    jpeg=encode(final,"JPEG")
    ws.out(stem+".json",plan_bytes)
    ws.out(dest,jpeg)
    if guarded:
        # Optional provenance for reusing a source check after re-typesetting.
        # Without it the usual two reviewers still see the entire change.
        try:desk_review.note_render(ws,key,page,plan_bytes,jpeg)
        except (OSError,ValueError,TypeError):pass
    if base is not None:dest+="\n已完成局部修改，保留未指定的图层与清底范围。"
    if reused:dest+="\n已核对原图、清除范围和清底文件，沿用上次清底。"
    elif signature and signature[3]:
        dest+=f"\n清底复用 {signature[3]} 块，重新计算 {len(signature[2])-signature[3]} 块。"
    if plan:dest+="\n"+plan.summary()
    if directions:
        applied=sum(1 for o in directions.values() if o.get("used") and o["method"]!="speech")
        if applied:dest+=f"\n已按原字排 {applied} 组拟声。逐字落点和倾角见 {stem}.json 的 measurement.directions。"
    alerts=evidence["alerts"]
    if alerts:
        details="；".join(row["what"]+(" "+str(row["box"]) if guarded else "") for row in alerts[:8])
        return dest+f"\n版面提示 {len(alerts)} 项，仅供参考。"+details
    return dest
