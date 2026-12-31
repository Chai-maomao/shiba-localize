"""Independent clean-plate, whole-bubble and letter placement diagnostics.
No inferred pixels are ever erased. All decisions use original coordinates.
"""
import re
from PIL import Image,ImageFilter,ImageChops
import numpy as np
from desk_geometry import rectangle,bounds,union,pad
from desk_review import ensure

SFX={"sfx","拟声","拟声词"}
def speech(a):return a.get("kind") not in SFX|{"free","hand","标题","散字","手写"}
def union_erase(cfg,size):
    plate=Image.new("L",size)
    for box in cfg["erase"]:plate.paste(255,rectangle(box,*size))
    locked=Image.new("L",size)
    for box in cfg.get("protect",[]):locked.paste(255,rectangle(box,*size))
    return ImageChops.subtract(plate,locked),locked

def protected(locked,tiles):
    if not locked.getbbox():return
    for i,(mark,x,y) in enumerate(tiles,1):
        overlay=locked.crop((x,y,x+mark.width,y+mark.height))
        if not overlay.getbbox():continue
        alpha=ImageChops.multiply(mark,overlay)
        ensure(alpha.getextrema()[1]<64,f"框{i} 实际字迹或描边压到 protect 保护范围。请移动中文，不要移除保护标记。")

def rect_of(bits):
    if not bits.size:return None
    p=np.flatnonzero(bits.any(0));q=np.flatnonzero(bits.any(1))
    if not len(p) or not len(q):return None
    return int(p[0]),int(q[0]),int(p[-1])+1,int(q[-1])+1

def _dims(b):return b[2]-b[0],b[3]-b[1]
def _center(b):return ((b[2]+b[0])/2,(b[3]+b[1])/2)
def _inside(a,b):return a[0]<=b[0] and a[1]<=b[1] and a[2]>=b[2] and a[3]>=b[3]
def _inter(a,b):return max(0,min(a[2],b[2])-max(a[0],b[0]))*max(0,min(a[3],b[3])-max(a[1],b[1]))
def _area(b):return (b[2]-b[0])*(b[3]-b[1])
def _local(b,x,y):return b[0]-x,b[1]-y,b[2]-x,b[3]-y
def _clip(a,size):return max(0,a[0]),max(0,a[1]),min(size[0],a[2]),min(size[1],a[3])
def _slice(b):return np.s_[b[1]:b[3],b[0]:b[2]]
def _raw(im):return np.asarray(im.convert("L"))
def _run_groups(occupied,gap):
    indices=np.flatnonzero(occupied)
    if not len(indices):return
    for line in np.split(indices,np.flatnonzero(np.diff(indices)>gap+1)+1):
        yield int(line[0]),int(line[-1]+1)

def _component(plane,x,y):
    # Scanline flood fill. No extra OCR/CV dependency. Reject open balloons and panel gutters.
    h,w=plane.shape
    if not (0<=x<w and 0<=y<h) or not plane[y,x]:return None
    seen=np.zeros_like(plane)
    todo=[(y,x)]
    while todo:
        row,col=todo.pop()
        if seen[row,col]:continue
        if row==0 or row==h-1:return None
        line=plane[row]
        a=np.flatnonzero(~line[:col]);b=np.flatnonzero(~line[col+1:])
        if not len(a) or not len(b):return None
        left,right=int(a[-1])+1,col+1+int(b[0])
        seen[row,left:right]=True
        for nxt in (row-1,row+1):
            more=plane[nxt,left:right]&~seen[nxt,left:right]
            if more.any():
                starts=np.flatnonzero(more&~np.r_[False,more[:-1]])
                for t in starts:todo.append((nxt,int(t)+left))
    return seen

def _balloon(white,anchor):
    # Do not equate a bubble with a text box. Fit only an enclosed, fairly regular, clean background.
    x,y,rx,bot=anchor
    cx,cy=map(int,_center(anchor))
    for p,q in [(cx,cy),((cx+x)//2,cy),((cx+rx)//2,cy),(cx,(y+cy)//2),(cx,(bot+cy)//2)]:
        if not white[q,p]:continue
        region=_component(white,p,q)
        if region is None:return None
        box=rect_of(region)
        if not box:continue
        w,h=_dims(box)
        if min(w,h)<25 or max(w,h)/min(w,h)>7 or _area(box)>1_600_000:continue
        if region.sum()<_area(box)*.52 or _inter(box,anchor)<.65*_area(anchor):continue
        return region,box
    return None

def _body(region,box):
    # Ignore narrow balloon tails when estimating an optical center.
    x,y,r,b=box
    pane=region[y:b,x:r]
    horizontal=pane.sum(axis=0);vertical=pane.sum(axis=1)
    cols=np.flatnonzero(horizontal>=horizontal.max()*.28)
    rows=np.flatnonzero(vertical>=vertical.max()*.28)
    return x+int(cols[0]),y+int(rows[0]),x+int(cols[-1])+1,y+int(rows[-1])+1

def _append(notes,code,rect,label,size,*,inspect=False):
    if rect is None or len(notes)>=96:return
    rect=pad(rect,size,5)
    if min(_dims(rect))<=0:return
    for row in reversed(notes[-16:]):
        if row["code"]!=code:continue
        old=rectangle(row["box"],*size)
        if _inter(rect,old)<.68*min(_area(old),_area(rect)):continue
        row["box"]=bounds(union(rect,old));return
    notes.append(dict(code=code,box=bounds(rect),what=label,critical=inspect))

def _inks(original,clean,masked,locked):
    # Signed grey-level differences avoid uint8 wraparound. Measure old strokes on the plate, never through new ink.
    bright=(original>204).mean()
    if bright>=.51:
        strokes=original<145
    elif (original<64).mean()>.62:
        strokes=original>174
    else:return None
    delta=np.abs(original.astype(np.int16)-clean)
    return strokes&masked&(delta>33),strokes&~masked&~locked&(delta<13)

def _cut_edges(gone,kept):
    out=np.zeros_like(gone)
    # Continuous original strokes crossing a mask seam in either direction, not just boxes in contact.
    out[1:,:]|=kept[1:,:]&gone[:-1,:]
    out[:-1,:]|=kept[:-1,:]&gone[1:,:]
    out[:,1:]|=kept[:,1:]&gone[:,:-1]
    out[:,:-1]|=kept[:,:-1]&gone[:,1:]
    return out

def _ends(kept,gone,band,em,vertical):
    # Follow each printed column beyond both ends, including an isolated final glyph or original dot sequence.
    if not vertical:
        kept=kept.T;gone=gone.T;band=band[1],band[0],band[3],band[2]
    x,y,r,b=band
    rows,cols=kept.shape
    strips=list(_run_groups(gone[y:b,x:r].any(0),max(1,int(em*.10))))
    for l,h in strips[:14]:
        if h-l<max(3,.22*em) or h-l>2.1*em:continue
        a,z=max(x,x+l-2),min(r,x+h+2)
        sample=gone[y:b,a:z];active=np.flatnonzero(sample.any(1))
        if not len(active) or len(active)<em*.48:continue
        start=y+int(active[0]);end=y+int(active[-1])+1
        reach=int(3.35*em)
        for front,c,d in ((True,max(0,start-reach),start),(False,end,min(rows,end+reach))):
            if d<=c:continue
            segment=kept[c:d,a:z]
            # Suppress long strokes of a wall and dense drawing texture.
            parts=[]
            for lo,hi in _run_groups(segment.any(1),max(1,round(em*.11))):
                tile=segment[lo:hi,:]
                if not tile.size:continue
                px=int(tile.sum());bbox=rect_of(tile)
                if not bbox or px<4:continue
                iw,ih=_dims(bbox)
                if ih>em*1.56 or iw>em*1.85 or max(iw,ih)>7*max(1,min(iw,ih)):continue
                if ih<.21*em or iw<.19*em:
                    if max(ih,iw)>.35*em:continue
                    dot=True
                else:dot=False
                if px>max(12,(iw*ih)*.71) and not dot:continue
                box=(a+bbox[0],c+lo+bbox[1],a+bbox[2],c+lo+bbox[3])
                dist=(start-box[3] if front else box[1]-end)
                parts.append((dist,box,dot,px))
            if not parts:continue
            parts.sort()
            if parts[0][0]>.99*em and len(parts)<2:continue
            if len(parts)<2 and (parts[0][2] or parts[0][3]<max(7,.025*em*em)):continue
            box=parts[0][1]
            for _,other,_,_ in parts[1:]:box=union(box,other)
            yield (box if vertical else (box[1],box[0],box[3],box[2])),all(v[2] for v in parts)

def sfx_obstacles(old,cfg,tiles,selected,protected):
    """Check actual ink and the proposed removal against nearby artwork, not just bounding boxes."""
    if not any(a.get("kind") in SFX for a in cfg["layers"]):return []
    import ornaments
    size=old.shape[1],old.shape[0]
    reserved=np.zeros_like(selected)
    boxes=[]
    for a in cfg["layers"]:
        box=rectangle(a.get("sourceBox",a["box"]),*size)
        boxes.append(box)
        if "sourceBox" in a:reserved[_slice(pad(box,size,2))]=True
    notes=[];checked=set();work=0
    for i,(a,(alpha,x,y),ref) in enumerate(zip(cfg["layers"],tiles,boxes),1):
        if a.get("kind") not in SFX:continue
        # Check the interior too. A broad erase may contain a whole ornament without
        # cutting a single edge. Inspect nearby components even when sourceBox was omitted.
        radius=max(18,min(96,round(a["size"]*1.15)))
        probe=pad(union(ref,rectangle(a["box"],*size)),size,radius)
        l,t,r,b=probe
        if _area(probe)<=210000 and work<4_000_000:
            work+=_area(probe)
            sample=old[_slice(probe)]
            ink=sample<190 if np.mean(sample<82)<.55 else sample>65
            for (u,v,e,f),n in ornaments.touched(ink,selected[_slice(probe)]):
                target=l+u,t+v,l+e,t+f
                if target in checked:continue
                checked.add(target)
                _append(notes,"ornament",pad(target,size,7),f"框{i} 清底可能擦到独立尾饰 {bounds(target)}，请和原字分开量，需保留时加 protect",size,inspect=True)
        if "sourceBox" not in a:
            _append(notes,"sfx_source",ref,f"框{i} 缺原字范围 sourceBox，无法核对拟声和周边笔画",size)
            continue
        stroke=(x,y,x+alpha.width,y+alpha.height)
        # Keep enough context for hearts, speed lines and dots. A neighbouring mapped glyph
        # belongs to its own layer. Thin out uniform dark fills and light-on-dark backgrounds.
        em=min(160,max(10,a["size"]))
        rect=pad(union(stroke,ref),size,min(90,round(1.1*em)))
        if _area(rect)>3_000_000:continue
        l,t,r,b=rect
        cut=_slice(rect)
        px=old[cut]
        img=Image.fromarray(px)
        light=np.asarray(img.filter(ImageFilter.MaxFilter(5)))
        dark=np.asarray(img.filter(ImageFilter.MinFilter(5)))
        lines=(px<154)&(light.astype(np.int16)-px>48)
        if np.mean(px<96)>.48:
            lines=(px>171)&(px.astype(np.int16)-dark>65)
        lines&=~(reserved[cut]|protected[cut])
        if not lines.any():continue
        # Local edge pixels are evidence for inspection, not proof that a decoration was lost.
        def mark(bits,dx,dy,code,text):
            n=int(bits.sum())
            if n<max(5,min(36,round(.16*em))):return
            a1,b1,a2,b2=rect_of(bits)
            target=(a1+dx,b1+dy,a2+dx,b2+dy)
            _append(notes,code,pad(target,size,round(.65*em)),f"框{i} {text}（{n} 个高反差像素），核对尾饰、点列和原画线",size)
        mark(lines&selected[cut],l,t,"sfx_erase","拟声清底范围触及原字框外笔画")
        part=_slice(_local(stroke,l,t))
        landed=lines[part]&~selected[cut][part]&(np.asarray(alpha)>=64)
        mark(landed,x,y,"sfx_ink","中文或描边压到保留线条")
    notes.sort(key=lambda d:not d.get("critical"))
    return notes

def check_plate(im,clean,cfg,tiles,mask,locked):
    """Use actual mask/plate and glyph alpha. Return a compact list of regions to inspect."""
    size=im.size;notes=[];geometry=[]
    old=_raw(im);plate=_raw(clean)
    selected=np.asarray(mask)>0;protected=np.asarray(locked)>0
    obstacles=sfx_obstacles(old,cfg,tiles,selected,protected)
    erase=[rectangle(v,*size) for v in cfg["erase"]]
    boxes=[rectangle(l["box"],*size) for l in cfg["layers"]]
    actual=[(x,y,x+m.width,y+m.height) for m,x,y in tiles]
    done=set()
    for i,(layer,anchor,drawn) in enumerate(zip(cfg["layers"],boxes,actual,strict=True),1):
        em=layer["size"]
        hint=layer.get("sourceSize",em)
        if not .3*em<=hint<=3.5*em:hint=em
        hint=min(180,max(9,round(hint)))
        speech_layer=speech(layer)
        source=rectangle(layer["sourceBox"],*size) if layer.get("sourceBox") else anchor
        s=layer.get("sourceSize")
        if s and (s<4 or s<em*.19 or s>em*5):
            _append(notes,"units",source,f"框{i} sourceSize 应为原图字身像素，当前填 {s}，印字 {em} px",size)
        if speech_layer and "sourceVertical" in layer and layer["sourceVertical"]!=layer.get("vertical",True):
            _append(notes,"direction",union(anchor,source),f"框{i} 与原排横竖方向不同，核对读序",size)
        lines=layer["text"].splitlines()
        if speech_layer and any(re.match(r"^[、，。？！：；…!?」』）]",l) or re.search(r"[「『（]$",l) for l in lines[1:]):
            _append(notes,"break",drawn,f"框{i} 核对列首标点及引号断点",size)
        if speech_layer and len(lines)>1 and min(map(len,lines))==1 and max(map(len,lines))>=5:
            _append(notes,"break",drawn,f"框{i} 多列中只剩单字成列，核对语义断点和字距",size)
        if not speech_layer:continue
        # Compute a clean-background contour only when it closes without reaching the crop boundary.
        stretch=max(95,min(620,round(max(8*hint,1.65*max(_dims(anchor))))))
        probe=pad(union(source,anchor),size,stretch)
        if _area(probe)>2_600_000:continue
        x,y,_,_=probe
        window=_slice(probe)
        bright=plate[window]>212
        region=None
        local=_local(anchor,x,y)
        if bright[_slice(local)].mean()>.70:
            found=_balloon(bright,local)
            if found:
                region,outline=found
                a,b,r,d=_body(region,outline)
                body=x+a,y+b,x+r,y+d
                geometry.append(dict(layer=i,interior=bounds(body)))
                shared=sum(_inter(body,q)>.58*_area(q) for q in actual)>1
                if not shared:
                    cx,cy=_center(body);tx,ty=_center(drawn)
                    bw,bh=_dims(body)
                    # Compare against the original text footprint as well as the geometric center.
                    history=((old[window]<145)&selected[window]&region)
                    orig=rect_of(history)
                    if orig is not None:
                        sx,sy=_center(orig);sx+=x;sy+=y
                        if (abs(tx-cx)>max(.115*bw,.52*hint) and abs(tx-cx)>abs(sx-cx)+.33*hint or
                            abs(ty-cy)>max(.115*bh,.52*hint) and abs(ty-cy)>abs(sy-cy)+.33*hint):
                            _append(notes,"bubble_center",body,f"框{i} 印字中心距泡心横 {round(tx-cx)}、纵 {round(ty-cy)} px，核对原字心与尾饰",size)
                        margin=max(2,min(22,round(.46*hint)))
                        # Measure actual glyph mask near the outline, rather than using the entire rectangle.
                        tile,ox,oy=tiles[i-1]
                        region_mask=Image.fromarray(region).convert("L")
                        crop=region_mask.crop((ox-x-margin,oy-y-margin,ox-x+tile.width+margin,oy-y+tile.height+margin))
                        old_border=min(orig[0]-a,orig[1]-b,r-orig[2],d-orig[3])
                        if old_border>=margin*1.48:
                            small=crop.filter(ImageFilter.MinFilter(margin*2+1)).crop((margin,margin,margin+tile.width,margin+tile.height))
                            if ImageChops.subtract(tile,small).getextrema()[1]>105:
                                _append(notes,"tight",body,f"框{i} 墨迹到泡沿或保留线条不足约 {margin} px，试恢复原列数再量",size)
    # Pair each erase run with the closest matching layer. Include unmatched erasures; a missing layer must not hide a clipped source.
    for i,area in enumerate(erase,1):
        if area in done:continue
        done.add(area)
        if len(notes)>=96:break
        j=max(range(len(boxes)),key=lambda n:_inter(area,boxes[n]),default=-1)
        layer=cfg["layers"][j] if j>=0 and _inter(area,boxes[j]) else {}
        em=layer.get("size",min(_dims(area)))
        hinted=layer.get("sourceSize",em)
        em=max(9,min(170,round(hinted if .3*em<=hinted<=3.5*em else em)))
        zone=pad(area,size,round(3.4*em));x,y,_,_=zone
        if _area(zone)>3_500_000:continue
        cut=_slice(zone)
        pair=_inks(old[cut],plate[cut],selected[cut],protected[cut])
        if pair is None:continue
        gone,kept=pair
        if not kept.any() or not gone.any():continue
        band=_local(area,x,y)
        a,b,r,d=band
        mask_local=np.zeros_like(gone);mask_local[b:d,a:r]=True
        gone=gone&mask_local
        if not gone.any():continue
        edge=_cut_edges(gone,kept)
        if int(edge.sum())>=max(2,int(.065*em)):
            q=rect_of(edge)
            at=(x+q[0],y+q[1],x+q[2],y+q[3])
            _append(notes,"cut",pad(at,size,max(8,round(.78*em))),f"清底{i} 有 {int(edge.sum())} 处跨擦除边界的连续原笔，放大查半字或原画线",size,inspect=True)
        if speech(layer) and abs(layer.get("angle",0))<=18:
            for q,dots in _ends(kept,gone,band,em,layer.get('sourceVertical',layer.get('vertical',True))):
                at=(x+q[0],y+q[1],x+q[2],y+q[3])
                _append(notes,"tails",pad(at,size,max(6,round(.55*em))),f"清底{i} 原列首尾外仍有"+("连续点列" if dots else "独立旧墨")+"，核对整列和保留符号",size,inspect=not dots)
    for i,layer in enumerate(cfg["layers"],1):
        if "sourceBox" not in layer:continue
        area=rectangle(layer["sourceBox"],*size)
        cut=_slice(area)
        pair=_inks(old[cut],plate[cut],selected[cut],protected[cut])
        if pair is None:continue
        gone,kept=pair
        n=int(kept.sum())
        if n>=max(10,min(180,round(.055*(int(gone.sum())+n)))):
            _append(notes,"uncovered",area,f"框{i} 原字范围内有 {n} 个深浅未变的墨点在清底和保护区外，请核整列",size,inspect=True)
    notes=obstacles+notes
    notes.sort(key=lambda d:not d.get("critical"))
    return notes,geometry

def unique(rows):
    seen=set()
    keep=[]
    for row in rows:
        key=(row["code"],tuple(row["box"]),row["what"])
        if key not in seen:keep.append(row);seen.add(key)
    return keep

def combine(additional,existing,size):
    # Combine coincident findings only. Never lose a high-severity code or an unrelated position.
    out=[]
    for row in unique([*additional,*existing]):
        area=rectangle(row["box"],*size)
        merged=False
        if row["code"] in {"clean","edge"}:
            for old in out:
                if old["code"]!=row["code"] or old["what"].split(" ",1)[-1]!=row["what"].split(" ",1)[-1]:continue
                other=rectangle(old["box"],*size)
                shared=_inter(area,other)
                if shared>=.7*min(_area(area),_area(other)) and _area(union(area,other))<=1.6*max(_area(area),_area(other)):
                    old["box"]=bounds(union(area,other));merged=True;break
        if not merged:out.append(dict(row))
    return out
