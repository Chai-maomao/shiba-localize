"""Local source typography for ShibaDesk. Read the assigned original before any LaMa pass.

The source line is an undirected geometric observation. A kana match establishes
a glyph's rotation, not its reading order. One submitted sound is the outer limit
of all grouping. Never extend a query into another sound or a neighbouring panel.
"""
from __future__ import annotations
import json
import math
import re
import unicodedata
import numpy as np
from PIL import Image, ImageFilter

from desk_geometry import angle_distance, bounds, pad, rectangle, union
from desk_review import ensure
from letter_ink import checked_box, ink_crop, overlap, slices_on_track, speech_layout, trim
from plate_guard import SFX, speech

FIELDS = {"sourceKana","sourceBoxes","flow","sourcePolarity"}
PROBE = FIELDS | {"sourceBox","kind"}
KANA = re.compile(r"[ぁ-ゖァ-ヺーゝゞヽヾ]{0,32}")


def active(ws):
    import proof_guard, desk_review
    return ws.path(proof_guard.CAPS).is_file() and desk_review.read(ws,proof_guard.CAPS).get("ink_flow") == 1


def _inputs(row, size, i, probe):
    tag = f"框{i} "
    ensure(isinstance(row,dict) and (not probe or set(row)<=PROBE),
           tag+"量方向只填 sourceBox、kind、sourceKana、sourceBoxes、sourcePolarity 和 flow。")
    kind = row.get("kind","sfx" if probe else "")
    ensure(isinstance(kind,str),tag+"kind 请填文字类别。")
    if probe:
        ensure(kind in SFX or kind=="speech",tag+"量原字请用 kind 为 sfx 或 speech。")
    area = checked_box(row.get("sourceBox",row.get("box")),size,tag+"sourceBox")
    style = row.get("flow","auto")
    ensure(style in ("auto","upright","tangent","manual"), tag+"flow 可用 auto、upright、tangent、manual。")
    ensure(row.get("sourcePolarity","auto") in ("auto","light","dark"), tag+"sourcePolarity 填 auto、light 或 dark。")
    raw = row.get("sourceKana","")
    ensure(isinstance(raw,str) and len(raw)<=64,tag+"sourceKana 填这组的原假名。")
    kana = unicodedata.normalize("NFKC",raw.strip())
    ensure(KANA.fullmatch(kana), tag+"sourceKana 只填同组假名，至多 32 字。未知可省略，装饰与标点另框。")
    items = row.get("sourceBoxes",[])
    ensure(isinstance(items,list) and len(items)<=32, tag+"sourceBoxes 按原字读序列出每个字的小框，至多 32 个。")
    members = [checked_box(b,size,tag+"sourceBoxes") for b in items]
    ensure(not members or not kana or len(kana)==len(members), tag+"sourceBoxes 与原假名数量不符。按日文逐字列框。")
    for b in members:
        ensure(union(area,b)==area, tag+"每个原字小框都要在 sourceBox 内。")
    return kind,area,members,kana,style


def _font_sources(ws,fonts):
    # Use the exact same reference set for a stand-alone probe, preflight and render.
    # A change of destination font must not change the inferred source rotation.
    from desk_access import solid
    extra = []
    for name in ("黑体","宋体","楷体"):
        value=fonts.get(name)
        try:
            if isinstance(value,str) and ws is not None:
                path=ws.path("字体/"+value)
                if path.is_file():
                    extra.append((str(solid(path)),0))
        except (OSError,ValueError,TypeError):
            continue
    return tuple(extra)


def _candidate(ink,kana,extra):
    import kana_match, ink_axis
    if kana and not re.fullmatch(r"[ぁ-ゖァ-ヺ]",kana):
        return dict(kana=kana,angle=0.,score=0.,margin=0.,font="",reliable=False,reason="长音或重复记号无法单独定向")
    base=kana_match.match(ink,kana,extra=extra)
    if base["reliable"] or base["reason"]!="字形相似度不足":
        return base
    # Some sound effects print the outlines alone. White regions enclosed
    # by those outlines can be a much closer match to a solid font glyph.
    # Use the same angle ambiguity checks and stricter similarity gates.
    bits=trim(ink)
    if min(bits.shape)<5 or max(bits.shape)>320:
        return base
    variants=[]
    inside=ink_axis.inside_outline(bits)
    if inside.sum()>=max(24,.18*bits.sum()):
        variants.extend([("inside",inside),("fill",inside|bits)])
    if bits.mean()<.29 and kana:
        expanded=Image.fromarray(np.pad(bits,1).astype("uint8")*255).filter(ImageFilter.MaxFilter(3))
        variants.append(("thin",np.asarray(expanded)>128))
    best=base
    for method,mask in variants:
        item=kana_match.match(mask,kana,extra=extra)
        if (item["reliable"] and item["score"]>(.89 if kana else .95)
                and item["score"]>max(best["score"],base["score"]+.045)):
            best=dict(item,variant=method)
    return best


def _axis_from_members(parts):
    centres=[]
    for bits,ref in parts:
        yy,xx=np.nonzero(bits)
        if len(xx)<12:
            return dict(reliable=False,reason="原字小框内有效笔画不足")
        x,y,r,b = ref
        centres.append([round(x+(.5+float(xx.min()+xx.max())*.5)*(r-x)/bits.shape[1]-.5,2),
                        round(y+(.5+float(yy.min()+yy.max())*.5)*(b-y)/bits.shape[0]-.5,2)])
    delta = np.diff(np.asarray(centres),axis=0)
    gaps = np.linalg.norm(delta,axis=1)
    if np.min(gaps)<3 or np.max(gaps)>np.median(gaps)*2.5:
        return dict(reliable=False,reason="原字间距突变，请检查读序或另分一拍",split=True)
    if len(delta)>1:
        axes = delta/gaps[:,None]
        if np.any((axes[1:]*axes[:-1]).sum(axis=1)<.14):
            return dict(reliable=False,reason="轨迹突然折返，请按读序分段",split=True)
    x,y = delta.sum(axis=0)
    vertical = bool(abs(y)>=abs(x))
    angle = math.degrees(math.atan2(x,y) if vertical else math.atan2(-y,x))
    return dict(reliable=True,vertical=vertical,angle=round((angle+90)%180-90,2),points=centres,
                reason="采用逐字框读序",anchored=True)


def _translate_axis(track, area, scale):
    x,y,r,b = area
    sx,sy = scale
    for key in ("points","centres"):
        if track.get(key):
            track[key] = [[round(min(r-1,max(x,x+(u+.5)*sx-.5)),2),
                           round(min(b-1,max(y,y+(v+.5)*sy-.5)),2)] for u,v in track[key]]
    groups=[]
    for a,d,w,h in track.get("groups",[]):
        l,t = x+math.floor(a*sx), y+math.floor(d*sy)
        groups.append([l,t,min(r,x+math.ceil((a+w)*sx))-l,min(b,y+math.ceil((d+h)*sy))-t])
    if groups:
        track["groups"]=groups
    else:
        track.pop("groups",None)
    if groups:
        track["split"]=True


def _centres_ok(centres,points):
    """An internal gap in a kana is not necessarily a space between two characters."""
    pts=np.asarray(centres)
    line=np.asarray(points)
    delta=np.diff(pts,axis=0)
    axis=line[-1]-line[0]
    pitch=np.linalg.norm(delta,axis=1)
    typical=np.median(pitch)
    if typical<5 or min(pitch)<.54*typical or max(pitch)>1.62*typical:
        return False
    if np.any(delta@axis<.43*pitch*np.linalg.norm(axis)):
        return False
    residual=np.min(np.linalg.norm(pts[:,None,:]-line,axis=2),axis=1)
    return max(residual)<=.39*typical


def _orient(track,glyphs,kana,extra,ordered):
    poses=[_candidate(g,c,extra) for g,c in zip(glyphs,kana,strict=True)]
    # A rising path can be read either way. Try the opposite sequence only
    # when the known original kana fail to support the geometric convention.
    # Never reverse an explicit reading order, nor infer order from rotation.
    different=[i for i,c in enumerate(kana) if c!=kana[-i-1]]
    if (not ordered and different and
            sum(poses[i]["reliable"] for i in different)*2<=len(different)):
        alt=poses.copy()
        for i in different:
            alt[i]=_candidate(glyphs[i],kana[-i-1],extra)
        wins=sum(alt[i]["reliable"] and alt[i]["score"]-poses[i]["score"]>.055 for i in different)
        gain=sum(alt[i]["score"]-poses[i]["score"] for i in different)
        if wins>=max(2,math.ceil(len(different)*.60)) and gain>.08*len(different):
            poses=alt[::-1]
            track["points"].reverse()
            if "centres" in track:track["centres"].reverse()
            track["reversed"]=True
    track["glyphs"]=poses
    if "centres" in track and sum(g["reliable"] for g in poses)*2<len(poses):
        track.pop("centres")


def _sound(image, locked, area, members, row, kana, extra, auto_single):
    import ink_axis
    polarity = row.get("sourcePolarity","auto")
    ink,scale,mode=ink_crop(image,locked,area,polarity,members=members)
    basic=dict(polarity=mode,method="axis")
    if min(ink.shape)<3 or int(ink.sum())<16 or ink.mean()>.84:
        return dict(basic,reliable=False,reason="缺少可分辨的原笔，请核对字框和黑白方向")
    count = len(members) or len(kana) or None
    h,w = trim(ink).shape
    if count==1 or (not count and auto_single and max(w,h)<1.70*max(1,min(w,h))):
        candidate = _candidate(ink,kana,extra())
        # A near-square 2x2 run is not a single glyph simply because the translation is short.
        if not candidate["reliable"] and not members:
            test = ink_axis.trace(ink)
            _translate_axis(test,area,scale)
            if test.get("split"):
                return dict(basic,**test)
        return dict(candidate,method="kana",polarity=mode)
    if members:
        parts=[(ink_crop(image,locked,b,polarity)[0],b) for b in members]
        for idx,(_,left) in enumerate(parts):
            for _,right in parts[idx+1:]:
                if _shared(left,right)>.28:
                    return dict(basic,reliable=False,reason="两个原字小框重叠过多，请逐拍核准",split=True)
        track=_axis_from_members(parts)
        glyphs=[p for p,_ in parts]
    else:
        track=ink_axis.trace(ink,count=count)
        glyphs=[]
        if track.get("reliable") and kana:
            parts=slices_on_track(ink,track["points"],count)
            if parts:
                glyphs,centres=map(list,zip(*parts))
                if _centres_ok(centres,track["points"]):
                    track["centres"]=centres
        _translate_axis(track,area,scale)
        if count is None and not track.get("reliable") and not track.get("split") and max(w,h)<1.62*max(1,min(w,h)):
            best=_candidate(ink,"",extra())
            return dict(best,method="kana",polarity=mode)
    if track.get("reliable") and glyphs and kana:
        _orient(track,glyphs,kana,extra(),bool(members))
    return dict(basic,**track)


def _shared(a,b):
    return overlap(a,b)/min((q[2]-q[0])*(q[3]-q[1]) for q in (a,b))


def _crossed(sources):
    """Only compare the footprints explicitly attributed to different sounds."""
    collisions = {}
    active=[]
    spans=sorted((r[0],i,r) for i,area,members in sources for r in members or (area,))
    for x,i,a in spans:
        active=[(j,b) for j,b in active if b[2]>x]
        for j,b in active:
            if j==i or i in collisions and j in collisions or b[3]<=a[1] or a[3]<=b[1]:
                continue
            if _shared(a,b)>.20:
                collisions[i]=j
                collisions[j]=i
        active.append((i,a))
    return collisions


def analyse(ws,image,locked,rows,fonts,*,probe=False):
    results={}
    requests={}
    sources=[]
    budget=0
    for i,row in enumerate(rows,1):
        kind,area,members,kana,style = _inputs(row,image.size,i,probe)
        is_sfx=kind in SFX
        if is_sfx and not row.get("sourceBox"):
            ensure(not (FIELDS & set(row)), f"框{i} 拟声方向需要 sourceBox。")
            continue
        if not is_sfx and (not speech(row) or not row.get("sourceBox")):
            continue
        if not is_sfx and (members or kana or style in ("upright","tangent")):
            ensure(False,f"框{i} 逐字方向用于拟声，请核对 kind。")
        budget += sum(min(768**2,(r-x)*(b-y)) for x,y,r,b in [area,*members])
        if budget>32_000_000:
            results[i]=dict(layer=i,reliable=False,method="axis" if is_sfx else "speech",
                            sourceBox=bounds(area),reason="本页测量范围过大，请缩紧原字框")
            continue
        requests[i]=(area,members,row,kana,is_sfx)
        if is_sfx:
            sources.append((i,area,members))
    crossed=_crossed(sources)
    cache=None
    def extra():
        nonlocal cache
        if cache is None:
            import kana_match
            cache=kana_match.References(_font_sources(ws,fonts))
        return cache
    for i,(area,members,row,kana,is_sfx) in requests.items():
        if i in crossed:
            result=dict(method="axis",reliable=False,split=True,reason=f"与框{crossed[i]}的原字范围重叠，请分别圈定同组字心")
        elif is_sfx:
            result=_sound(image,locked,area,members,row,kana,extra,len(row.get("text","").strip())==1)
        else:
            ink,scale,pol=ink_crop(image,locked,area,row.get("sourcePolarity","auto"))
            layout=speech_layout(ink)
            if not layout and not probe:
                continue
            result=dict(layout or {},method="speech",reliable=bool(layout),
                        reason="原字行列间隔" if layout else "字列或行间距不明确")
        results[i]=dict(result,layer=i,sourceBox=bounds(area))
    return results


def _label(obs):
    if obs["method"]=="kana":
        if not obs.get("kana"):
            return "单字"
        return f"假名 {obs['kana']} 候选 {obs['angle']:+.1f}°，相似度 {obs['score']:.2f}，异角差 {obs['margin']:.2f}"
    if not obs.get("reliable"):
        return "分组" if obs.get("split") else "字迹"
    face="竖排" if obs["vertical"] else "横排"
    if obs["method"]=="speech":
        return f"{face} {obs['lanes']} "+("列" if obs["vertical"] else "行")
    pose=obs.get("glyphs",[])
    tilt="，字身 "+"、".join(_degrees(g["angle"]) if g["reliable"] else "待核" for g in pose[:8]) if pose else ""
    order="，按假名读序反向" if obs.get("reversed") else ""
    return f"{face}字心轴 {obs['angle']:+.1f}°"+order+tilt


def _degrees(angle):
    nearest=round(angle)
    return f"{nearest:+}°" if nearest else "0°"


def line(obs):
    status=obs.get("used","")
    if not obs.get("reliable"):
        status=obs["reason"]+("，候选框 "+str(obs["groups"]) if obs.get("groups") else "")
    return f"框{obs['layer']} 原图实测 "+_label(obs)+(" · "+status if status else "")


def preview(ws,key,cfg,fonts):
    ensure(set(cfg)<={"page","directions","protect"} and isinstance(cfg["directions"],list)
           and 1<=len(cfg["directions"])<=20,"量原字请填 page、directions 数组（每次 1 到 20 组）和可选的 protect。")
    image=ws.image(key)
    lock=Image.new("L",image.size)
    boxes=cfg.get("protect",[])
    ensure(isinstance(boxes,list) and len(boxes)<=512,"protect 使用矩形数组。")
    for b in boxes:
        lock.paste(255,checked_box(b,image.size,"protect"))
    rows=analyse(ws,image,lock,cfg["directions"],fonts,probe=True)
    output=[]
    for v in rows.values():
        row=dict(v)
        pts=row.get("points",[])
        if len(pts)>7:
            row["points"]=[pts[i] for i in np.linspace(0,len(pts)-1,7).round().astype(int)]
        if "glyphs" in row:
            row["glyphs"]=[{k:g[k] for k in ("kana","angle","score","reliable")} for g in row["glyphs"]]
        output.append(row)
    message=dict(page=cfg["page"],directions=output)
    while len(json.dumps(message,ensure_ascii=False,separators=(",",":")))>7600:
        if len(output)==1:
            break
        message["remaining"]=len(rows)-len(output)+1
        output.pop()
    return json.dumps(message,ensure_ascii=False,separators=(",",":"))


def _cross_angle(obs,row):
    vert=row.get("vertical",True)
    target=row.get("angle",0)+(0 if vert else 90)
    source=obs["angle"]+(0 if obs["vertical"] else 90)
    return abs((target-source+90)%180-90)


def arrange(ws,im,cfg,locked,fonts,measure):
    """Resolve a second, ephemeral layout. Keep users' raw controls editable on disk."""
    rows=[dict(r) for r in cfg["layers"]]
    evidence=analyse(ws,im,locked,rows,fonts)
    alerts=[]
    for i,obs in evidence.items():
        row=rows[i-1]
        style=row.get("flow","auto")
        manual=style=="manual"
        text=row["text"]
        kind=obs["method"]
        location=pad(union(rectangle(obs["sourceBox"],*im.size),rectangle(row["box"],*im.size)),im.size,5)
        def warn(detail):
            alerts.append(dict(code="direction",box=bounds(location),what=f"框{i} "+detail))
        if not obs["reliable"]:
            if obs.get("split") and not manual:
                warn(obs["reason"]+"，已保留指定排法。若确有多拍，可拆层或按读序补 sourceBoxes。")
            elif kind!="speech":
                warn(_label(obs)+"，"+obs["reason"]+"，已保留指定排法，请核对原字")
            continue
        if kind=="speech":
            if not manual and "vertical" not in row and obs["score"]>=.82:
                row["vertical"]=obs["vertical"]
                obs["used"]="按实测排"
            if row.get("vertical",True)!=obs["vertical"]:
                warn("原图墨迹显示"+_label(obs)+"，译文横竖不同，请核对原行列")
            row.pop("sourceVertical",None)
            continue
        simple="\n" not in text and not any(c.isspace() for c in text) and len(text)<=32
        if kind=="kana":
            if len(text)==1 and not manual:
                row["angle"]=0. if style=="upright" or abs(obs["angle"])<1.2 else obs["angle"]
                obs["used"]="已套用字身角" if style!="upright" else "指定正字"
            elif len(text)!=1:
                warn("单假名对应多字，已保留指定排法，请核准字序")
            if angle_distance(obs["angle"],row.get("angle",0))>=12:
                warn(_label(obs)+"，请核对译字角度")
            continue
        if not manual and simple and len(text)>=2:
            row["vertical"]=obs["vertical"]
            obs["along"]=True
            obs["used"]={"auto":"沿线排字","tangent":"逐字随切线","upright":"沿线正字"}[style]
            if style=="auto":
                glyphs=obs.get("glyphs",[])
                supported=sum(p["reliable"] for p in glyphs)
                if not supported or len(glyphs)!=len(text) and supported<2:
                    obs["used"]+="，字身沿用指定角"
                    if abs(obs["angle"])>=12 or "sourceKana" in row:
                        warn("字心走向清晰，字身角待核。请看原图，按需指定 upright、tangent 或原字小框")
        elif len(text)>1 and _cross_angle(obs,row)>=12:
            warn(_label(obs)+"，译文字心轴不同，请核对原走向")
        elif len(text)==1 and not manual:
            valid=[g["angle"] for g in obs.get("glyphs",[]) if g["reliable"]]
            if style=="tangent" or style=="upright":
                row["angle"]=obs["angle"] if style=="tangent" else 0.
                obs["used"]="按指定字身排"
            elif len(valid)>=2:
                angles=np.degrees(np.unwrap(np.radians(valid)))
                if np.ptp(angles)<=12:
                    pose=(float(np.median(angles))+180)%360-180
                    row["angle"]=round(pose,2) if abs(pose)>=1.2 else 0.
                    obs["used"]="按原字共同倾角排"
        if not manual and not simple:
            warn("含换行、空白或长串，已保留整层排法，请按拍分组")
        if manual and simple and len(text)>=2:
            if any(g.get("reliable") and angle_distance(g["angle"],row.get("angle",0))>=12 for g in obs.get("glyphs",[])):
                warn("字身与原假名倾角不同，请分开看字心走向与单字旋转")
    return dict(cfg,layers=rows), evidence,alerts


def position(obs,row,tile,tx,ty):
    """Keep the scanned centres when relettering in place, but honour a moved box."""
    placed=obs.get("placed",[])
    centres=obs.get("points",[]) if obs.get("anchored") else obs.get("centres",[])
    if not placed or len(placed)!=len(centres) or obs.get("spacing")!=1.:
        return tx,ty
    x,y,w,h=row["box"]
    a,b,r,d=obs["sourceBox"]
    if max(abs(x+w*.5-a-r*.5),abs(y+h*.5-b-d*.5))>2.:
        return tx,ty
    local=[(u+(w0-1)*.5,v+(h0-1)*.5) for u,v,w0,h0 in (p["box"] for p in placed)]
    u,v=np.rint(np.median(np.asarray(centres)-local,axis=0)).astype(int)
    border=row.get("stroke",0)
    return (int(np.clip(u,x+border,x+w-tile.width-border)),
            int(np.clip(v,y+border,y+h-tile.height-border)))


def record_place(obs,tx,ty,row,tile):
    obs["appliedVertical"]=row.get("vertical",True)
    if not obs.get("along"):
        obs["appliedAngle"]=row.get("angle",0)
        if obs["method"]!="speech" and len(row["text"])==1:
            obs["placed"]=[dict(box=[tx,ty,tile.width,tile.height],angle=obs["appliedAngle"],cross=1.)]
        return
    for glyph in obs.get("placed",[]):
        glyph["box"][0]+=int(tx)
        glyph["box"][1]+=int(ty)
    if obs.get("placed"):
        obs["used"]+="，成图字身 "+"、".join(_degrees(g["angle"]) for g in obs["placed"][:8])


def instructions(name,content):
    """Only attach the new controls to the roles which use them, on opt-in books."""
    if name=="工具.md":
        text=content.decode("utf-8-sig")
        text=text.replace("sourceAngle 为原字逆时针角，sourceVertical 为原字是否竖排。目标角 angle 和横竖 vertical 按原字。",
                          "能确定原假名时按读序填 sourceKana。工作台分别量字心走向和字身倾角，角度为逆时针。")
        text+=''' 
- 嵌字用 measure 可一次预量同页原字，path 填获派的原稿，body 如 {"page":1,"directions":[{"sourceBox":[80,42,300,70],"sourceKana":"ドドドド"},{"sourceBox":[90,240,74,82],"sourceKana":"ポ"}]}。每次至多 20 组，坐标均为原图 [左,上,宽,高]，可另带整页 protect。默认量拟声，加 kind 为 speech 可核对白行列。量方向不写文件、不清底。常规 measure 与 letter 已自动合并测量，清楚的框不用单独调用。
- 嵌字用 letter 和 measure 时，一拍一层，kind 为 sfx，sourceBox 只包这一组原字，box 是译字净空。能确定的假名填 sourceKana。反白识别有误可填 sourcePolarity 为 light 或 dark。相邻两组独立量，不能把四字一并连线。拆不开时在各自层内给 sourceBoxes，按日文读序逐字填小矩形，数量按原字数，不能包含邻组。
- 嵌字用 letter 默认 flow 为 auto。多字沿实测字心线摆放，单字角度比对本地字库，只有可靠结果自动采用。不确定的字身角沿用 angle（默认 0）。原作正字沿斜线时用 upright，字身随线转时用 tangent。折返、混排或组别不明时可用 manual 配合 vertical 和 angle 保留手排，必要时重框或拆拍。点列和爱心用 protect 原位保留。对白填 sourceBox 检查原字行列，指定的 vertical 保持不变。
'''
        return text.encode("utf-8")
    if name=="清底与嵌字.md":
        return content+'''

## 原字走向与单字角度

只处理本书已定稿、已选译的拟声。先分声源，再量字心。每拍限于各自的 sourceBox，涂抹或整框修复范围可以不同。对排法没把握时可用 measure 试排。两组二字挨得近时先按画面、停顿和读序分两个框。有双行或方阵提示时，核对原图再分组，groups 是候选范围。跨线、浊点和字形粘连时用 sourceBoxes 标清各字，爱心原位排除。保留的拟声不清底、不加字。

走向看字心连线，字身看假名自身的顶底。相似度只表示轮廓匹配程度。可靠单字才自动旋转。原假名未知时可省略 sourceKana。不要把单字笔画斜率当成读序。观察实测与实际成图中每个字的落点、笔势及粗细。中文长短不同时按拍排，必要时拆成独立层。警告先由本岗核图和修排，普通几何问题不用请作者确认。
'''.encode("utf-8")
    if name=="独立校对.md":
        return content+'''

版面岗在盲读后按需用 signals 和 spot 对照原图，走向提示仅供参考。遇到近邻拟声先看两组各自在哪起止，再查是否串读、倒序、机械旋转或错把正字排斜。分别对照原字、关字、成图的字心与字身角，注意浊点、爱心和保留线。评分高也要看成图。
'''.encode("utf-8")
    return content
