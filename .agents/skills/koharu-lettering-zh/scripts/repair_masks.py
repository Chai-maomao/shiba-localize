"""Build local LaMa masks after lettering has been measured. No edits outside the requested regions."""
from hashlib import sha256
import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps
from desk_review import ensure
from desk_geometry import rectangle, bounds, pad, union

NAMES={"ink":"沿字","box":"整框","wide":"大框","paper":"局部实测底色"}
MAX_INPUT=896

def validate(cfg,size,fonts):
    """Keep raw selections in the editable project. Box-based checks receive a projection."""
    from letter_guard import check_config
    entries=cfg.get("erase")
    if not isinstance(entries,list) or not any(isinstance(p,dict) for p in entries):
        check_config(cfg,size,fonts)
        return cfg
    ensure(len(entries)<=4096,"erase 最多 4096 项。")
    normal=dict(cfg,erase=[p.get("box") if isinstance(p,dict) else p for p in entries])
    check_config(normal,size,fonts)
    total=0
    for i,p in enumerate(entries,1):
        if not isinstance(p,dict):continue
        name=f"清底{i} "
        mode=p.get("mode","auto")
        ensure(mode in ("auto","box","ink","wide","paper"),name+"mode 可选 auto、box、ink、wide、paper。")
        ensure(set(p)<={"box","mode","pad","polarity","write"},name+"仅支持 box、mode、pad、polarity、write。")
        x,y,w,h=p["box"]
        total+=w*h
        ensure(total<=max(16_000_000,4*size[0]*size[1]),"清底选区重叠过多，请合并重复范围。")
        if "write" in p:
            points=p["write"]
            ensure(mode not in ("ink","paper") and not ({"pad","polarity"}&set(p)),name+"write 写回轮廓配合整框或大框使用。")
            ensure(isinstance(points,list) and 3<=len(points)<=80 and all(
                isinstance(pt,list) and len(pt)==2 and all(type(c)==int for c in pt)
                and x<=pt[0]<x+w and y<=pt[1]<y+h for pt in points),
                name+"write 填 box 内 3 到 80 个原图坐标点 [x,y]。")
            area=sum(a[0]*b[1]-a[1]*b[0] for a,b in zip(points,points[1:]+points[:1]))
            ensure(area!=0,name+"写回轮廓不能退化为一条线。")
        if "pad" in p or "polarity" in p:
            ensure(mode in ("ink","auto"),name+"pad 和 polarity 只用于沿字选区。")
            ensure(type(p.get("pad",0))==int and 0<=p.get("pad",0)<=12,name+"pad 是 0 至 12 的外扩像素数。")
            ensure(p.get("polarity","auto") in ("auto","dark","light"),name+"polarity 用 dark 深字、light 反白或 auto。")
    return normal

def _large(box):
    x,y,w,h=box
    return max(w,h)>=384 or (max(w,h)>=192 and
        (x//512!=(x+w-1)//512 or y//512!=(y+h-1)//512))

def selections(choices,cfg,image,adaptive):
    """Keep earlier books stable. New short-form selections can also use full context."""
    from plate_guard import SFX
    if not adaptive or not any(isinstance(c,list) for c in choices):return choices
    size=image.size
    gray=image.convert("L")
    sources=[rectangle(a.get("sourceBox",a["box"]),*size) for a in cfg["layers"] if a.get("kind") in SFX]
    def upgrade(entry):
        if not isinstance(entry,list):return entry
        b=rectangle(entry,*size)
        if _large(entry) and any(_intersects(b,s) for s in sources):return dict(box=entry,mode="wide")
        if _white_interior(gray,b) and (_ring(gray,b)<220).mean()>.08:
            return dict(box=entry,mode="box")
        return entry
    return [upgrade(entry) for entry in choices]

def _ring(gray,b):
    area=pad(b,gray.size,5)
    a=np.asarray(gray.crop(area))
    x,y,r,d=b[0]-area[0],b[1]-area[1],b[2]-area[0],b[3]-area[1]
    band=np.concatenate([a[:y].ravel(),a[d:].ravel(),a[y:d,:x].ravel(),a[y:d,r:].ravel()])
    if not band.size:
        return np.concatenate((a[0],a[-1],a[:,0],a[:,-1]))
    return band

def _white_interior(gray,box):
    # A tight, white caption interior can have a black outline just outside
    # the selected rectangle. Check its inner rim before sampling that outline.
    a=np.asarray(gray.crop(box))
    border=np.concatenate((a[0],a[-1],a[1:-1,0],a[1:-1,-1]))
    return bool(border.min()>=233 and (border>=246).mean()>=.98 and (a>=246).mean()>=.50)

def _white_box(gray,rect):
    # Do not mask all the evidence of a white background in a tightly outlined
    # caption. Leave at least one original white pixel around the single rectangle.
    crop=gray.crop(rect)
    ink=crop.point(lambda v:255 if v<233 else 0).getbbox()
    if not ink or min(crop.size)<3:return Image.new("L",crop.size,255)
    left,top,right,bottom=pad(ink,crop.size,max(2,min(6,round(min(crop.size)*.03))))
    result=Image.new("L",crop.size)
    result.paste(255,(max(1,left),max(1,top),min(crop.width-1,right),min(crop.height-1,bottom)))
    return result

def _dilate(bits,n):
    if not n:return bits
    # Two one-dimensional sliding sums. Work is independent of the requested stroke padding.
    for axis in (1,0):
        a=np.swapaxes(bits,axis,1)
        sums=np.pad(a,((0,0),(n+1,n))).cumsum(axis=1,dtype=np.int32)
        bits=np.swapaxes(sums[:,2*n+1:]!=sums[:,:-2*n-1],axis,1)
    return bits

def _isolated(gray,edge,spec,lock):
    """Retain strokes crossing the selection boundary. Do not classify semantics from geometry."""
    pixels=np.asarray(gray).astype(np.int16)
    background=int(np.median(edge))
    polarity=spec.get("polarity","auto")
    dark=polarity=="dark" or (polarity=="auto" and background>=128)
    delta=background-pixels if dark else pixels-background
    threshold=max(32,int(.32*(background if dark else 255-background)))
    # The darkest (or lightest) recurring tone in the outer ring can be screen
    # texture. Only exclude it if an even stronger text signal exists inside.
    shade=int(np.percentile(edge,8 if dark else 92))
    contrast=(background-shade if dark else shade-background)+22
    if (delta>contrast).sum()>=max(5,pixels.size*.001):
        threshold=max(threshold,contrast)
    ink=delta>=threshold
    if not ink.any():return None
    # Flood the outside and all edge-connected ink together. A small gap around
    # those runs protects linework when dilating the remaining isolated strokes.
    # Pillow floods 4-neighbours. Bridge diagonal pairs for the connectivity test
    # only, then intersect with original ink so helper pixels are never erased.
    linked=ink.copy()
    linked[:-1,1:] |= ink[:-1,:-1]&ink[1:,1:]
    linked[:-1,:-1] |= ink[:-1,1:]&ink[1:,:-1]
    frame=ImageOps.expand(Image.fromarray(linked.astype("uint8")*255),1,fill=255)
    ImageDraw.floodfill(frame,(0,0),127)
    inside=ink&(np.asarray(frame)[1:-1,1:-1]==255)
    if not inside.any():return None
    connected=ink&~inside
    n=spec.get("pad",max(1,min(4,round(min(gray.size)*.035))))
    selected=_dilate(inside,n)&~_dilate(connected,1)&~lock
    if not selected.any():return None
    return Image.fromarray(selected.astype("uint8")*255)

def _inside_paper(gray,edge,spec,lock):
    """A box on a contrasting panel can have the panel's colour on its outside.
    Retry the same edge-connected stroke test only when both inner samples agree.
    """
    if min(gray.size)<12:return None
    px=np.asarray(gray)
    rim=~lock
    rim[3:-3,3:-3]=False
    inside=px[rim]
    if len(inside)<24:return None
    outer=float(np.median(edge))
    inner=float(np.median(inside))
    center=float(np.median(px[~lock]))
    if abs(outer-inner)<120 or abs(inner-center)>32:return None
    if min(inner,center)>190 and outer<80:polarity="dark"
    elif max(inner,center)<65 and outer>175:polarity="light"
    else:return None
    if spec.get("polarity","auto") not in ("auto",polarity):return None
    if (np.abs(inside.astype(np.int16)-inner)<40).mean()<.55:return None
    if (np.abs(edge.astype(np.int16)-inner)<40).mean()<.12:return None
    return _isolated(gray,inside,spec,lock)

def _opacity(size,tiles):
    # Use the rasterized, rotated glyph and actual stroke, never its bounding rectangle.
    alpha=Image.new("L",size)
    for glyph,x,y in tiles:
        b=(x,y,x+glyph.width,y+glyph.height)
        alpha.paste(ImageChops.lighter(alpha.crop(b),glyph),(x,y))
    return alpha.point(lambda p:255 if p>=250 else 0)

def _intersects(a,b):
    return min(a[2],b[2])>max(a[0],b[0]) and min(a[3],b[3])>max(a[1],b[1])

def paper_color(im,rect):
    """Adapted from Koharu inpaint/flat.rs (d72fc4d7, koharu-mit.txt).
    Only an interior selection with an unbroken, locally flat four-pixel ring qualifies.
    """
    x,y,r,b=rect
    if min(x,y,im.width-r,im.height-b)<4:return None
    stripe=np.asarray(im.crop((x-4,y-4,r+4,b+4)).convert("RGB"))
    ring=np.ones(stripe.shape[:2],dtype=bool)
    ring[4:-4,4:-4]=False
    sample=stripe[ring].astype(np.int16)
    if len(sample)<16:return None
    color=np.median(sample,axis=0).round().astype(np.int16)
    if np.abs(sample-color).max()>16:return None
    return tuple(map(int,color))

def _wide(windows,box):
    # Assign every output pixel to exactly one inference, even with intersecting selections.
    rest=[]
    while windows:
        other=windows.pop()
        if _intersects(other,box):
            box=union(other,box)
            windows.extend(rest)
            rest=[]
        else:rest.append(other)
    windows.extend(rest+[box])

def _merge(dest,piece,rect):
    dest.paste(ImageChops.lighter(dest.crop(rect),piece),rect[:2])

class Plan:
    def __init__(self,im,choices,cfg,locked,tiles,*,interiors=()):
        self.paint=Image.new("L",im.size)
        self.write=Image.new("L",im.size)
        self.opaque=_opacity(im.size,tiles)
        self.stats=[]
        self.windows=[]
        self.flats=[]
        gray=im.convert("L")
        for i,(item,box) in enumerate(zip(choices,cfg["erase"],strict=True),1):
            rect=rectangle(box,*im.size)
            if isinstance(item,list):
                self.paint.paste(255,rect)
                self.write.paste(255,rect)
                continue
            x,y,w,h=box
            request=item.get("mode","auto")
            lock=np.asarray(locked.crop(rect))>0
            alpha=np.asarray(self.opaque.crop(rect))>0
            cover=float(alpha[~lock].mean()) if not lock.all() else 0
            edge=_ring(gray,rect)
            bg=int(np.median(edge))
            # Even a single thin line can pierce both sides of a large selection.
            contrast=np.abs(edge.astype(np.int16)-bg)
            white=_white_interior(gray,rect)
            steady=white or (float(np.mean(contrast>35))<.015 and np.count_nonzero(contrast>75)<9)
            large=_large(box)
            mode=request
            if request=="auto":
                # A manually traced contour is itself the safeguard for a broad input.
                if "write" in item:mode="wide" if large else "box"
                elif "pad" in item or "polarity" in item:mode="ink"
                elif large and (steady or cover>=.40):mode="wide"
                elif steady:mode="box"
                else:mode="ink"
            hint=""
            contrast_retry=False
            if mode=="paper":
                # Only accept a confirmed interior from this exact page. Never guess white.
                border=pad(rect,im.size,4)
                allowed=(tuple(box) in interiors and not locked.crop(border).getbbox() and
                         not any(j!=i and _intersects(border,rectangle(other,*im.size))
                                 for j,other in enumerate(cfg["erase"],1)))
                color=paper_color(im,rect) if allowed else None
                if color is None:
                    mode="box"
                    hint="未确认纯色内区，改用 LaMa"
                else:self.flats.append((rect,color))
            if mode=="ink":
                clip=_isolated(gray.crop(rect),np.array([255]) if white else edge,item,lock)
                if clip is None and not white:
                    clip=_inside_paper(gray.crop(rect),edge,item,lock)
                    if clip is not None:
                        contrast_retry=True
                        hint="内外底色相反，按内沿取字，请核对交界处"
                ensure(clip is not None,f"清底{i} 无法分离独立字迹。核对反白、字框是否切字，或指定 box 配合 write 和 protect。")
                feed=clip
            else:
                feed=Image.new("L",(w,h),255)
                if "write" in item:
                    clip=Image.new("L",(w,h))
                    ImageDraw.Draw(clip).polygon([(a-x,b-y) for a,b in item["write"]],fill=255)
                elif white and (edge<220).mean()>.08:
                    feed=clip=_white_box(gray,rect)
                else:clip=feed
                if mode=="wide" or (large and mode!="paper"):_wide(self.windows,rect)
                if not steady and cover<.40 and "write" not in item:
                    hint="边界有明暗变化，核对字缝中的画线，必要时加 write 或 protect"
            active=(np.asarray(clip)>0)&~lock
            count=int(active.sum())
            ensure(count>0,f"清底{i} 已全部被保护区排除，请移除多余的清底项。")
            _merge(self.paint,feed,rect)
            _merge(self.write,clip,rect)
            ax,ay,ar,ab=clip.getbbox()
            self.stats.append(dict(index=i,box=box,writeBox=[x+ax,y+ay,ar-ax,ab-ay],requested=request,mode=mode,whole=mode=="wide" or (large and mode=="box"),
                pixels=count,covered=int((active&alpha).sum()),contour="write" in item,white=white,hint=hint,
                contrastRetry=contrast_retry))
        self.paint=ImageChops.subtract(self.paint,locked)
        self.write=ImageChops.subtract(self.write,locked)
        self.windows.sort()
        ensure(len(self.windows)<=64,"同页大框过多，请只把跨块的大字设为 wide。")
        self.regular=self.write.copy()
        for rect,_ in self.flats:self.regular.paste(0,rect)
        for rect in self.windows:self.regular.paste(0,rect)
        # Catch empty context before an expensive model call.
        for _,rect,region,part in self.pieces():
            ensure(self.paint.crop(region).getextrema()[0]==0,
                   f"清底区域 {bounds(rect)} 周围没有可参考的底图。请收紧选区或合成一处带留边的大框。")

    def pieces(self):
        from letter_guard import regions
        for rect,region in regions(self.regular):
            yield f"tile:{rect[0]},{rect[1]}",rect,region,self.regular.crop(rect)
        for rect in self.windows:
            w,h=rect[2]-rect[0],rect[3]-rect[1]
            region=pad(rect,self.paint.size,min(256,max(96,max(w,h)//4)))
            part=self.write.crop(rect)
            for area,_ in self.flats:
                if _intersects(area,rect):
                    part.paste(0,(area[0]-rect[0],area[1]-rect[1],area[2]-rect[0],area[3]-rect[1]))
            yield "wide:"+",".join(map(str,rect)),rect,region,part

    def marks(self):
        result={}
        for rect,color in self.flats:
            result["paper:"+",".join(map(str,rect))]=sha256(bytes(color)).hexdigest()
        for key,rect,region,part in self.pieces():
            code=sha256(repr((rect,region,MAX_INPUT)).encode())
            code.update(self.paint.crop(region).tobytes())
            code.update(part.tobytes())
            result[key]=code.hexdigest()
        return result

    def visible_alerts(self,original,clean):
        """Flag a visible white plate on darker surroundings. White text outlines are a separate layer."""
        notes=[]
        source=original.convert("L")
        plate=clean.convert("L")
        for row in self.stats:
            b=rectangle(row["box"],*source.size)
            visible=(np.asarray(self.write.crop(b))>0)&(np.asarray(self.opaque.crop(b))==0)
            if row.get("contrastRetry"):
                notes.append(dict(code="plate_edge",box=bounds(b),what=f"清底{row['index']} {row['hint']}，注意残笔和跨框线"))
                if len(notes)>=12:break
            if row["white"]:
                dark=(np.asarray(plate.crop(b))<210)&visible
                if dark.sum()>=max(16,visible.sum()*.08):
                    notes.append(dict(code="plate_dark",box=bounds(b),critical=True,
                        what=f"清底{row['index']} 白框内变暗，请保留一圈白底，分成较小矩形再修"))
                if len(notes)>=12:break
                continue
            edge=_ring(source,b)
            if np.median(edge)>207 or (edge>240).mean()>.22:continue
            changed=(np.asarray(source.crop(b))<208)&(np.asarray(plate.crop(b))>=246)&visible
            if changed.sum()<max(36,visible.sum()*.16):continue
            # Thin white hairlines and dot patterns alone are not white rectangles.
            core=Image.fromarray(changed.astype("uint8")*255).filter(ImageFilter.MinFilter(5))
            hit=core.getbbox()
            if not hit:continue
            left,top=b[:2]
            pos=left+hit[0],top+hit[1],left+hit[2],top+hit[3]
            notes.append(dict(code="plate_white",box=bounds(pad(pos,source.size,12)),critical=True,
                what=f"清底{row['index']} 在中文笔画外出现疑似白块，请对照原底和清底，核对选区外缘或缩小写回范围"))
            if len(notes)>=12:break
        return notes

    def summary(self):
        descriptions=[]
        for row in self.stats[:12]:
            label="白底整框" if row["white"] and row["mode"]=="box" else NAMES[row["mode"]]
            desc=f"{row['index']} {label}"
            if row["contour"]:desc+="局部写回"
            if row["whole"] and row["mode"]!="wide":desc+="整区推理"
            desc+=f" · 中文覆盖 {row['covered']/row['pixels']:.0%}"
            if row["hint"]:desc+="（"+row["hint"]+"）"
            descriptions.append(desc)
        if len(self.stats)>12:descriptions.append(f"另有 {len(self.stats)-12} 处")
        return "清底策略　"+"，".join(descriptions)

def predict_region(predict,image,mask):
    # Limit peak memory while keeping both sides of a giant glyph in one context.
    w,h=image.size
    if max(w,h)<=MAX_INPUT:return predict(image,mask)
    size=tuple(max(16,round(n*MAX_INPUT/max(w,h))) for n in (w,h))
    clean=image.copy()
    clean.paste((0,0,0),(0,0,w,h),mask)
    small=clean.resize(size,Image.Resampling.BOX)
    # Avoid resampling the old ink into the visible context. The write mask stays full resolution.
    reduced=mask.resize(size,Image.Resampling.BOX).point(lambda b:255 if b else 0)
    ensure(reduced.getextrema()[0]==0,"大框外没有可用底图，请缩小范围后再试。")
    return predict(small,reduced).resize((w,h),Image.Resampling.BICUBIC)
