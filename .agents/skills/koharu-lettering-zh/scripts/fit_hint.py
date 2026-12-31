"""Real font metrics and repair hints. Never rewrite a caption or change its font automatically."""
import math

def font_coverage(ws,fonts,cfg):
    """Compare the whole proposed text against each cmap once, before any layout."""
    from local_letter import coverage
    from desk_access import Face,Live,solid
    from desk_review import ensure
    text=cfg.get("text")
    ensure(isinstance(text,str) and 1<=len(text)<=60000, "text 请填本批拟用文字，最多 60000 字。")
    chars=sorted(set(c for c in text if not c.isspace()))
    ensure(0<len(chars)<=8192,"请提供 1 至 8192 个不同的待查字符。")
    selected=cfg.get("fonts",[k for k,v in fonts.items() if not isinstance(v,Live)][:96])
    ensure(isinstance(selected,list) and 1<=len(selected)<=96 and all(isinstance(n,str) for n in selected),
           "fonts 可填 1 至 96 个完整字面名，不填则检查本书和本地文件字库。")
    groups={}
    for name in dict.fromkeys(selected):
        obj=fonts.get(name)
        if obj is None:
            groups.setdefault(face_hint(name,fonts),[]).append(name[:84])
            continue
        try:
            if isinstance(obj,Live):
                from system_fonts import raster
                absent=sorted(set(''.join(raster(obj.name,18,''.join(chars[i:i+128]),False,0)[1] for i in range(0,len(chars),128))))
            else:
                file,index=(solid(obj.path),obj.index) if isinstance(obj,Face) else (ws.path("字体/"+obj),0)
                cmap=coverage(file,index)
                absent=[c for c in chars if ord(c) not in cmap]
            detail="覆盖全部" if not absent else ("缺 "+" ".join(f"{c}(U+{ord(c):04X})" for c in absent[:12])+
                      (f" 等 {len(absent)} 字" if len(absent)>12 else ""))
        except Exception:
            detail="无法读取字面，未验证"
        groups.setdefault(detail,[]).append(name)
    return "\n".join([f"已查 {len(chars)} 个不同字符，未修改字体。"]+
                     [detail+"　"+"、".join(names) for detail,names in groups.items()])

def face_hint(value,fonts):
    """Report an unambiguous name, without silently changing a chosen face."""
    if isinstance(value,str) and 0<len(value)<=150:
        from desk_access import Face
        key=value.strip().casefold().removeprefix("字体/")
        names=[]
        for name,obj in fonts.items():
            file=obj if isinstance(obj,str) else obj.path.name if isinstance(obj,Face) else None
            if key==name.casefold() or file and key==file.casefold():
                names.append(name)
        if len(names)==1:
            return "font 需要完整字面名，对应名称为「"+names[0]+"」"
        if names:return "此文件含多个字面，请按选字回执指定 font，可选 "+"、".join(names[:4])
    usable=[name for name,file in fonts.items() if isinstance(file,str)]
    return "字面未接入。请按 list 字体 的字面名填写 font"+("，内置名为 "+"、".join(usable[:5]) if usable else "")


def missing_groups(ws,fonts,rows):
    """Batch reports for the same face. A suggested font must cover the entire affected set."""
    grouped={}
    for idx,layer,missing in rows:
        indices,characters,absent=grouped.setdefault(layer["font"],([],set(),set()))
        indices.append(idx)
        characters.update(layer["text"])
        absent.update(missing)
    result=[]
    for face,(indices,characters,absent) in grouped.items():
        if len(result)==6:
            result.append(f"另有 {len(grouped)-6} 种字面缺字")
            break
        label="框"+"、".join(map(str,indices[:24]))
        if len(indices)>24:label+=f" 等 {len(indices)} 框"
        hint=missing_hint(ws,fonts,{"font":face,"text":"".join(characters)},absent)
        if len(indices)>1:hint=hint.replace("覆盖本框","覆盖上述框")
        result.append(label+" "+hint)
    return result


def missing_hint(ws,fonts,layer,missing):
    from local_letter import coverage
    from desk_access import Face
    pts={ord(c) for c in layer['text'] if not c.isspace()}
    variants=[]
    for name,obj in fonts.items():
        if layer["font"]==name:continue
        try:
            if type(obj)==str:
                file,index=ws.path("字体/"+obj),0
            elif isinstance(obj,Face):file,index=obj.path,obj.index
            else:continue
            if file.is_file() and pts<=coverage(file,index):
                variants.append(name)
                if len(variants)==2:break
        except Exception:continue
    suffix="。覆盖本框全部字形的候选 "+"、".join(variants) if variants else "。请核对已确认的后备字体"
    codes="、".join(f"{ch} U+{ord(ch):04X}" for ch in sorted(set(missing))[:4])
    return f"「{layer['font']}」缺少 {len(set(missing))} 个字形（{codes}）。保留定稿，先按手册补字。仅无法增补时考虑后备"+suffix

def split_hint(typeset,ws,fonts,row):
    """Find a measured, same-size alternative. Return break offsets only, never print automatically."""
    if row.get("kind") in ("sfx","拟声","拟声词") or abs(row.get("angle",0))>8:return ""
    text=row["text"].replace("\n","")
    if not 3<=len(text)<=160 or not text.strip():return ""
    vertical=row.get("vertical",True);angle=row.get("angle",0)
    size=row["size"];stroke=row.get("stroke",0)
    w,h=row["box"][2:];w-=stroke*2;h-=stroke*2
    width,height=(w,h) if vertical else (h,w)
    if width<.50*size or height<.55*size:return ""
    groups=int((width+size*.55)/(size*1.18))
    limit=min(10,len(text)//2,groups)
    for count in range(max(2,math.ceil(len(text)/(height/size+.55))),limit+1):
        stops=[0]
        for pos in range(1,count):
            slot=round(len(text)*pos/count)
            def penalty(k):
                return abs(slot-k) - 1.65*(text[k-1] in '，。！？、…,”」）') + 0.8*(k-stops[-1]<2)
            valid=[k for k in range(max(stops[-1]+1,slot-2),min(len(text)-count+pos,slot+2)+1)
                   if text[k] not in "、，。！？…：；,!?）”」』" and text[k-1] not in "（「『“" and not(text[k-1].isascii() and text[k-1].isalnum() and text[k].isascii() and text[k].isalnum())]
            if not valid:break
            stops.append(min(valid,key=penalty))
        if len(stops)!=count:continue
        stops.append(len(text))
        lines=[text[u:v] for u,v in zip(stops,stops[1:])]
        if min(map(len,lines))<2 or max(map(len,lines))>height/size+.7:continue
        try:ink,missing=typeset(ws,fonts,row["font"],size,"\n".join(lines),vertical,angle)
        except Exception:continue
        if not missing and ink.width<=w and ink.height<=h:
            kind="列" if vertical else "行"
            return f"。实测同字号可分 {count} {kind}（各 "+"、".join(map(lambda s:str(len(s)),lines))+f" 字，含描边 {ink.width+stroke*2}×{ink.height+stroke*2}），先核语义断点"
    return ""

def preflight(im,erase,cfg,tiles):
    # The measured preview can find clipped stems before spending time on LaMa.
    from desk_geometry import rectangle,pad
    from plate_guard import _slice,_cut_edges,_raw,sfx_obstacles
    import numpy as np
    if not erase.getbbox() and not tiles:return []
    ink=_raw(im)
    clear=np.asarray(erase)>0
    kept=np.zeros_like(clear)
    for box in cfg.get("protect",[]):kept[_slice(rectangle(box,*im.size))]=True
    risks=sfx_obstacles(ink,cfg,tiles,clear,kept)
    hints=[v["what"]+" "+str(v["box"]) for v in risks[:12]]
    for i,layer in enumerate(cfg["layers"],1):
        value=layer.get("sourceSize",layer["size"])
        if value<.3*layer["size"] or value>3.5*layer["size"]:
            hints.append(f"框{i} 原字字身请按源图像素量取，填写值 {value}，印字 {layer['size']} px")
        if len(hints)>=16:break
    count=0
    for i,b in enumerate(cfg["erase"],1):
        area=rectangle(b,*im.size)
        sample=pad(area,im.size,12)
        local=_slice(sample)
        if (ink[local]>204).mean()<.51:continue
        prev=ink[local]<145
        cross=_cut_edges(prev&clear[local],prev&~clear[local]&~kept[local])
        num=int(cross.sum())
        if num>=3:
            hints.append(f"清底{i} 的边缘横切 {num} 处原笔，核对外列、泡线和保护范围")
            count+=1
            if count==6:break
    return hints
