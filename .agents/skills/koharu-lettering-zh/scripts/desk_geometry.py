"""Conservative local print diagnostics. All boxes use source pixel coordinates.
A warning requests a visual comparison. It does not establish the story or overwrite artwork.
"""
import math
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps
import numpy as np

def rectangle(box,width,height):
    if not isinstance(box,(list,tuple)) or len(box)!=4 or not all(type(z)==int for z in box):
        raise ValueError("box needs x,y,width,height")
    x,y,w,h=box
    if min(x,y)<0 or min(w,h)<1 or x+w>width or y+h>height:raise ValueError("box outside page")
    return x,y,x+w,y+h

def bounds(rect):
    x,y,r,b=rect
    return [x,y,r-x,b-y]

def pad(rect,size,margin=4):
    x,y,r,b=rect
    return max(0,x-margin),max(0,y-margin),min(size[0],r+margin),min(size[1],b+margin)

def union(a,b):
    return min(a[0],b[0]),min(a[1],b[1]),max(a[2],b[2]),max(a[3],b[3])

def angle_distance(a,b):
    return abs((a-b+180)%360-180)

def changes(start,end):
    a=np.asarray(start.convert("L"),dtype=np.int16)
    b=np.asarray(end.convert("L"),dtype=np.int16)
    return int((np.abs(a-b)>28).sum())

def residue(region,after,box,selection=None):
    # Correlated original strokes on the clean plate plus a narrow ring outside the mask.
    # Work in bounded tiles; edge strokes are candidates, not a license to erase art.
    x,y,r,b=box
    zone=pad(box,region.size,4)
    for top in range(zone[1],zone[3],512):
        for left in range(zone[0],zone[2],512):
            loc=left,top,min(zone[2],left+512),min(zone[3],top+512)
            orig=region.crop(loc).convert("L")
            clean=after.crop(loc).convert("L")
            a=np.asarray(orig,dtype=np.int16)
            c=np.asarray(clean,dtype=np.int16)
            diff=a-np.asarray(orig.filter(ImageFilter.GaussianBlur(2.25)),dtype=np.int16)
            remaining=c-np.asarray(clean.filter(ImageFilter.GaussianBlur(2.25)),dtype=np.int16)
            common=(np.abs(diff)>=35)&(np.abs(remaining)>=20)&(np.sign(diff)==np.sign(remaining))
            inner=np.zeros(a.shape,dtype=bool)
            inner[max(0,y-top):max(0,b-top),max(0,x-left):max(0,r-left)]=True
            if selection is not None:
                # Ink and polygon masks intentionally leave parts of the box unchanged.
                common &= (~inner | (np.asarray(selection.crop(loc))>0))
            # Strong correlated strokes or a partly erased glyph with a new grey halo.
            hit=common & inner & ((np.abs(a-c)<65)|(np.abs(remaining)>np.abs(diff)*0.30))
            if int(hit.sum())>=7:
                z=Image.fromarray(hit).getbbox()
                return "原字笔画或灰边仍可见",pad((left+z[0],top+z[1],left+z[2],top+z[3]),region.size,8)
            rim=common&~inner
            if int(rim.sum())>=6 and int((np.abs(a-c)>30).sum())>=6:
                z=Image.fromarray(rim).getbbox()
                return "擦除区边缘仍有原笔或相邻线条",pad((left+z[0],top+z[1],left+z[2],top+z[3]),region.size,9)

def inspect(before,clean,printed,cfg,tiles,*,selection=None,directions=None):
    """tiles are (actual ink alpha including outline,x,y) for each editable layer."""
    w,h=before.size
    if any(image is not None and image.size!=before.size for image in (clean,printed)):raise ValueError("plate size")
    notes=[];actual=[];ink=[];families={}
    def flag(code,rect,text):
        notes.append(dict(code=code,box=bounds(rect),what=text))
    for i,(a,mark) in enumerate(zip(cfg["layers"],tiles,strict=True),1):
        tile,x,y=mark
        t=tile.point(lambda p:255 if p>=64 else 0)
        sub=t.getbbox() or (0,0,t.width,t.height)
        t=t.crop(sub);x+=sub[0];y+=sub[1]
        box=(x,y,x+t.width,y+t.height)
        rect=rectangle(a["box"],w,h)
        ink.append((box,t))
        group=a.get("group","")
        if type(group)!=str or len(group)>64:raise ValueError("invalid group")
        name=f"框{i}"
        if group:families.setdefault(group,[]).append((i,a))
        actual.append(dict(layer=i,box=bounds(box),size=a['size'],group=group))
        if min(x,y,w-box[2],h-box[3])<=1:
            flag("edge",box,name+" 墨迹贴到页边")
        if rect!=union(box,rect):flag("edge",box,name+" 墨迹越出文字框")
        safe=a.get("safe")
        if safe:
            if len(safe)==4 and type(safe[0])==int:
                area=rectangle(safe,w,h)
                if union(area,box)!=area:flag("edge",box,name+" 墨迹超出气泡净空")
            else:
                if not (3<=len(safe)<=80 and all(len(z)==2 and all(type(v)==int for v in z) and 0<=z[0]<w and 0<=z[1]<h for z in safe)):raise ValueError("unsafe contour")
                ok=Image.new("L",t.size)
                ImageDraw.Draw(ok).polygon([(p-x,q-y) for p,q in safe],fill=255)
                if ImageChops.subtract(t,ok).getbbox():flag("edge",box,name+" 墨迹越过净空轮廓")
        # Dark or light narrow strokes of the unlettered plate intersecting the actual glyph.
        if clean is not None and a.get('kind') not in ("sfx","拟声","拟声词"):
            plate=clean.crop(box).convert("L")
            light=np.asarray(plate,dtype=np.int16)
            base=float(np.median(light))
            if base>=205 or base<=50:
                line=(np.abs(light-base)>92)
                onink=np.asarray(t.filter(ImageFilter.MaxFilter(3)))>0
                if int((line&onink).sum())>=5:
                    flag("edge",box,name+" 墨迹压到清底线条或泡壁")
        for j,(prev,raster) in enumerate(ink[:-1],1):
            l=max(prev[0],x);top=max(prev[1],y);r=min(prev[2],box[2]);b=min(prev[3],box[3])
            if l<r and top<b:
                left=raster.crop((l-prev[0],top-prev[1],r-prev[0],b-prev[1]))
                right=t.crop((l-x,top-y,r-x,b-y))
                if ImageChops.multiply(left,right).getbbox():
                    flag("edge",union(prev,box),f"框{j}与框{i} 字迹相交")
        src=a.get("sourceBox")
        sfx=a.get("kind") in ("sfx","拟声","拟声词")
        if src:
            ref=rectangle(src,w,h)
            delta=math.hypot((x+box[2]-ref[0]-ref[2])/2,(y+box[3]-ref[1]-ref[3])/2)
            if delta>max(a['size']*.66,.26*max(src[2:])):
                flag("sfx" if sfx else "anchor",union(ref,box),name+f" 字心偏离原落点 {round(delta)} px")
        # Measured trajectories and glyph poses are checked independently in ink_flow.
        # The metadata-only comparison below assumes a single rigid text tile.
        if sfx and i not in (directions or {}):
            if not src or "sourceAngle" not in a or "sourceVertical" not in a:
                flag("sfx",box,name+" 拟声缺少原落点、倾角或方向，逐拍比对原字")
            if "sourceAngle" in a and angle_distance(float(a["sourceAngle"]),a.get("angle",0))>=12:
                flag("sfx",box,name+" 拟声倾角与原字不符")
            if "sourceVertical" in a and a["sourceVertical"]!=a.get("vertical",True):
                flag("sfx",box,name+" 拟声横竖方向改变")
    for pairs in families.values():
        for j,(i,a) in enumerate(pairs):
            for k,b in pairs[j+1:]:
                re=group_mismatch(a,b)
                if re:
                    flag("size",union(ink[i-1][0],ink[k-1][0]),f"框{i}/{k} {re}，成图 {a['size']}/{b['size']} px")
                    break
    for i,part in enumerate(cfg["erase"] if clean is not None else [],1):
        area=rectangle(part,w,h)
        mismatch=residue(before,clean,area,selection)
        if mismatch:flag("clean",mismatch[1],f"清底{i} "+mismatch[0])
    for i,part in enumerate(cfg.get("protect",[]) if printed is not None else [],1):
        area=rectangle(part,w,h)
        if changes(before.crop(area),printed.crop(area)):
            flag("sfx",area,f"保护区{i} 保留原字或装饰被擦除或覆盖")
    return dict(ink=actual,alerts=notes)

def group_mismatch(a,b):
    sa=a.get("sourceSize");sb=b.get("sourceSize")
    if sa and sb:
        if not all(type(v) in (int,float) and 0<v<=4096 for v in (sa,sb)):raise ValueError("invalid sourceSize")
        if abs(sa-sb)>.05*max(sa,sb):
            if (sa-sb)*(a["size"]-b["size"])<=0:return "原字号层级被拉平或倒置"
            return ""
    return "同号组大小不一" if a["size"]!=b["size"] else ""

