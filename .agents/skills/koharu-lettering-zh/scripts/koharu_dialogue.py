"""Optional in-book hints. No network, file discovery, image export, or automatic edits.
Based on Koharu d72fc4d7 recognize and inpaint/flat (see koharu-mit.txt).
"""
from pathlib import Path
import json
import numpy as np
from PIL import Image
import desk_review as review
from desk_geometry import pad, rectangle, bounds
from repair_masks import paper_color

LAYOUT="mayocream--koharu-layout-highres/snapshots/68077eb09401a46e548190ff2786bd405113ea8b"
HAYAI="JustANormalTinkerer--hayai-ocr-v2.7-supernova/snapshots/b00317ed69fccee5f787187d913fcf8a96f37f65"
VERSION="dialogue-1:"+LAYOUT+":"+HAYAI

def intersection(a,b):
    x,y,r,h=a;u,v,s,t=b
    return max(0,min(r,s)-max(x,u))*max(0,min(h,t)-max(y,v))

def project(obj,rect):
    """Slice a detection-local mask into a crop, without allocating a page mask."""
    x,y,w,h=obj["box"]
    u,v,r,b=rect
    result=np.zeros((b-v,r-u),dtype=bool)
    a,c,d,e=max(x,u),max(y,v),min(x+w,r),min(y+h,b)
    if a<d and c<e:
        result[c-v:e-v,a-u:d-u]=obj["mask"][c-y:e-y,a-x:d-x]
    return result

def candidates(im,detections):
    """Keep dialogue near a detected balloon. SFX, loose writing and ambiguous borders stay manual."""
    from desk_geometry import rectangle
    bubbles=[];inks=[]
    for obj in detections:
        rect=rectangle(obj["box"],*im.size)
        (bubbles if obj["kind"]=="bubble" else inks).append((obj,rect))
    rows=[];crops=[]
    for obj,rect in inks:
        if obj["kind"]!="text":continue
        x,y,w,h=obj["box"]
        if w*h>im.width*im.height//3:continue
        matches=[(intersection(rect,box)/(w*h),b) for b,box in bubbles
                 if b["box"][2]*b["box"][3]>w*h and intersection(rect,box)>=.9*w*h]
        if not matches:continue
        region=pad(rect,im.size,3)
        own=project(obj,region)
        other=np.zeros_like(own)
        conflict=False
        for neighbor,box in inks:
            if neighbor is obj or not intersection(region,box):continue
            if neighbor["kind"]=="sfx" and intersection(rect,box)>.2*min(w*h,neighbor["box"][2]*neighbor["box"][3]):
                conflict=True
                break
            other|=project(neighbor,region)
        if conflict:continue
        crop=np.array(im.crop(region).convert("RGB"))
        # A neighbouring line may graze this crop. Mask only the neighbour, never the shared pixels.
        if other.any() and own.any():
            border=np.concatenate((crop[0],crop[-1],crop[:,0],crop[:,-1]))
            crop[other & ~own]=np.median(border,axis=0)
        interior=pad(region,im.size,3)
        paper=(obj["score"]>=.65 and own.any() and not other.any()
               and any(b["score"]>=.65 and project(b,interior).all() for _,b in matches)
               and paper_color(im,region) is not None)
        rows.append(dict(box=bounds(region),paper=bool(paper),
                         flow="V" if h>=1.45*w else "H" if w>=1.45*h else "?"))
        crops.append(Image.fromarray(crop))
    return rows,crops

class Engine:
    def __init__(self):
        from local_letter import model_root
        base=model_root(Path(LAYOUT)/"model.safetensors",Path(HAYAI)/"model.safetensors",Path(HAYAI)/"tokenizer.json")
        if not base.is_absolute() or not all((base/sub/name).is_file() for sub,name in (
                (LAYOUT,"model.safetensors"),(HAYAI,"model.safetensors"),(HAYAI,"tokenizer.json"))):
            raise FileNotFoundError("Koharu weights")
        import torch
        from koharu_layout import Layout
        from koharu_hayai import Hayai
        torch.set_num_threads(4)
        self.device="cuda:0" if torch.cuda.is_available() else "cpu"
        self.layout=Layout(base/LAYOUT,self.device)
        self.ocr=Hayai(base/HAYAI,self.device)

    def run(self,im):
        # Detection feeds coordinates back at full resolution. Bound temporary pixel allocations.
        if im.width*im.height>20_000_000:raise ValueError("page size")
        rows,crops=candidates(im,self.layout.detect(im))
        for row,text in zip(rows,self.ocr.recognize(crops),strict=True):
            row["text"]=" ".join(text.split())[:240]
        return sorted(rows,key=lambda r:(r["box"][1],-r["box"][0]))

def cache(page):
    return f"校对台账/对白定位/{page:03}.json"

def lookup(ws,page,key,sha):
    try:
        path=ws.path(cache(page))
        if not path.is_file() or path.stat().st_size>500000:return None
        data=review.read(ws,cache(page))
        if (data["source"],data["sha"],data["version"])!=(key,sha,VERSION):return None
        rows=data["rows"]
        if not isinstance(rows,list) or len(rows)>160:return None
        for row in rows:
            if not (len(row["box"])==4 and all(type(a)==int for a in row["box"]) and
                    row["flow"] in ("H","V","?") and isinstance(row["text"],str) and
                    len(row["text"])<=240 and type(row["paper"])==bool):return None
        return rows
    except (KeyError,ValueError,OSError,TypeError):return None

def interiors_for(ws,key,page):
    rows=lookup(ws,page,key,review.digest(ws,key))
    return {tuple(r["box"]) for r in rows or [] if r["paper"]}

def dialogue(ws,body):
    arg=json.loads(body or "{}")
    if isinstance(arg,list):arg={"pages":arg}
    review.ensure(isinstance(arg,dict) and set(arg)<={"pages","boxes"} and type(arg.get("boxes",False))==bool,
                  'dialogue 的 body 如 {"pages":[1,2],"boxes":true}，boxes 只返回坐标和方向。')
    nums=arg.get("pages")
    index=review.read(ws,review.INDEX)
    review.ensure(isinstance(nums,list) and 1<=len(nums)<=8 and all(
        type(n)==int and f"{n:03}" in index for n in nums),"dialogue 每次填 pages 中的 1 到 8 个正文页号。")
    engine=None;lines=[];hits=0;failed=None
    for n in dict.fromkeys(nums):
        key=index[f"{n:03}"]
        review.ensure(ws.allowed(key),"请使用本书已分配的页号。")
        if ws.path(f"保留记录/{n:03}.json").is_file():
            lines.append(f"{n:03} 保留页")
            continue
        sha=review.digest(ws,key)
        rows=lookup(ws,n,key,sha)
        if rows is not None:hits+=1
        elif failed is None:
            try:
                if engine is None:engine=Engine()
                rows=engine.run(ws.image(key))
                review.save(ws,cache(n),dict(version=VERSION,source=key,sha=sha,rows=rows))
            except (ImportError,OSError,RuntimeError,ValueError,MemoryError) as exc:
                failed=type(exc).__name__
        if rows is None:
            lines.append(f"{n:03} 本地识别不可用（{failed}），直接用原生看图，勿重复调用。")
            continue
        lines.append(f"{n:03} {len(rows)} 处" if rows else f"{n:03} 未定位到框内字，需看图。")
        for row in rows:
            box=",".join(map(str,row["box"]))
            extra=" paper" if row["paper"] else ""
            if not arg.get("boxes"):extra+=" "+json.dumps(row["text"],ensure_ascii=False)
            lines.append(f'[{box}] {row["flow"]}{extra}')
    header=f"对白候选，复用 {hits} 页。坐标为原图 x,y,w,h。OCR 仅作原文参考，顺序与分泡须看图。"
    return "\n".join([header,*lines])
