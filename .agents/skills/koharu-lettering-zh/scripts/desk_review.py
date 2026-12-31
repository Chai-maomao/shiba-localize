"""Versioned proof receipts for ShibaDesk. Accessible only via the trusted adapter."""
from hashlib import sha256
from io import BytesIO
import base64, json, re
from PIL import Image

ROLES=("原文校对","版面校对")
INDEX="校对台账/页序.json"
class ReviewError(Exception):
    def __init__(self,message,*,code="",revision=""):
        super().__init__(message)
        self.code=code
        self.revision=revision

def ensure(condition,hint):
    if not condition:raise ReviewError(hint)

def save(ws,key,value):
    ws.out(key,json.dumps(value,ensure_ascii=False,indent=1).encode("utf8"))

def read(ws,key):
    return json.loads(ws.path(key).read_bytes())

def digest(ws,key):
    return sha256(ws.path(key).read_bytes()).hexdigest()

def proof_summary(ws,key):
    """Check only inert JSON and approved page pairs. Never return markup to a model."""
    from urllib.parse import quote
    ensure(ws.role=="汉化" and re.fullmatch(r"工作台校样/[\w-]{1,60}\.html",key),"请由主编核对工作台生成的 HTML 校样。")
    p=ws.path(key)
    ensure(p.is_file() and p.stat().st_size<=64*1024*1024,"校样不存在或超过了可核验的大小。")
    try:
        html=p.read_text(encoding="utf-8-sig")
        def block(name):
            tag='<script id="book" type="application/json">' if name=="book" else f'<script type="application/json" id="{name}">'
            _,found,tail=html.partition(tag)
            value,closed,_=tail.partition("</script>")
            ensure(found and closed,"校样缺少页序或选字清单，请另取文件名重新生成。")
            return json.loads(value)
        if 'id="kr-config"' not in html:
            grouped='<script type="application/json" id="data">' in html
            data=block("data" if grouped else "proof-data")
            sign=data.pop("key")
            payload=json.dumps(data,ensure_ascii=False,separators=(",",":"),sort_keys=grouped)
            ensure(sign==sha256(payload.encode()).hexdigest()[:20]+("-group1" if grouped else ""),"选字校样数据被修改，请重新生成。")
            groups=data["groups"]
            spec=read(ws,"工程/选字-"+p.stem+".json")
            ensure(data["title"]==spec["title"].strip() and 1<=len(groups)==len(spec["groups"])<=7,"选字校样与本次选字清单不符。")
            total=0
            for group,cfg in zip(groups,spec["groups"]):
                ensure(1<=len(group["samples"])==len(cfg["samples"])<=3,"选字分组样本数量不符。")
                for sample,original in zip(group["samples"],cfg["samples"]):
                    ensure(sample["box"]==original["box"] and sample["page"]==original["page"] and
                           (not grouped or sample["file"]==original["file"]) and sample["url"].startswith("data:image/png;base64,"),"选字样本页码或区域不符。")
                    total+=1
            return f"选字校样已核对，{len(groups)} 组，{total} 个样本。仅核对清单与内嵌数据，选字结果以用户回执为准。"
        import review
        cfg,book=block("kr-config"),block("book")
        pages=read(ws,INDEX)
        ensure(cfg["schema"]==review.SCHEMA and len(cfg["pages"])==len(book)==len(pages)>0,"对照校样缺页或版本不符，请按 pages 重新生成。")
        for (n,src),pair,link in zip(pages.items(),cfg["pages"],book):
            dst=f"交付/zh-cn/{n}.jpg"
            hint=f"校样第{n}页与当前稿件不一致，请用新文件名重建对照校样。"
            ensure(pair["page"]==int(n) and pair["size"]==link["size"],hint)
            hashes=[]
            for side,name in (("source",src),("final",dst)):
                rel=p.stem+"/"+name
                ensure(pair[side]==name.rsplit("/",1)[-1] and link[side]==quote(rel,safe="/.-_"),hint)
                code=digest(ws,name)
                ensure(digest(ws,"工作台校样/"+rel)==code,hint)
                hashes.append(code)
            image_id=sha256("".join(hashes).encode()).hexdigest()
            asset="工程/标记图源/p-"+image_id[:24]+".js"
            ensure(pair["imageId"]==image_id and pair["asset"]==quote(asset,safe="/.-_") and
                   ws.path("工作台校样/"+asset).is_file(),hint)
        return f"对照校样已核对，正文 {len(pages)} 页，页序、原稿与成稿副本一致，批注图源齐全。未检查视觉排版或执行网页脚本。"
    except (OSError,ValueError,KeyError,TypeError,IndexError,AttributeError,RecursionError):
        raise ReviewError("校样清单或本地图片不完整，请核对文件名并用新名重新生成。") from None

def setup(ws):
    """The trusted controller defines the body order, without exposing project state to a worker."""
    s={}
    omit=set()
    count=None
    if getattr(ws,"local_part",False):
        import proof_guard
        if not ws.path(proof_guard.CAPS).exists():
            save(ws,proof_guard.CAPS,{"version":1,"adaptive_erase":True,"ink_flow":1})
        meta=ws.path("附页.txt")
        if meta.is_file():
            omit=set(re.findall(r"(?<!\d)\d{3}\.jpg",meta.read_text(encoding="utf-8-sig")))
        if omit:
            s=dict(mode="full",study_sheets=True,handoff={"inserted":sorted(omit)},
                   insert_hashes=[digest(ws,"原稿/"+n) for n in sorted(omit)])
    elif len(ws.root.parents)>3 and re.fullmatch(r"v\d{3,}",ws.root.parents[2].name):
        from cast_flow import load,jobdir,editor
        job=ws.root.parents[3]
        s=load(job)
        ensure(editor(jobdir(job,s),s)==ws.root and s["phase"]=="LOCALIZE","当前工作区版本已经改变。")
        if s.get("desk_tools") is True:
            import proof_guard
            if not ws.path(proof_guard.CAPS).exists():
                capabilities={"version":1,"adaptive_erase":True}
                if s.get("ink_flow")==1:capabilities["ink_flow"]=1
                save(ws,proof_guard.CAPS,capabilities)
        omit=set(s.get("handoff",{}).get("inserted",[]))
        count=s.get("body_count")
    names=sorted(p.name for p in ws.path("原稿").iterdir() if p.name not in omit and re.fullmatch(r"\d{3}\.[a-zA-Z]+",p.name))
    ensure(0<len(names)<=999 and (count is None or count==len(names)),"正文目录页数异常，请核对原稿。")
    pages={f"{i:03}":"原稿/"+name for i,name in enumerate(names,1)}
    if ws.path(INDEX).exists():
        ensure(read(ws,INDEX)==pages,"页序已经变化，请核对当前稿次。")
    else:save(ws,INDEX,pages)
    if s.get("study_sheets") or (s and getattr(ws,"native",False)):
        # Keep the unfiltered order separate from body-only production numbering.
        if s.get("stripped") or s.get("pruning"):return
        ensure(omit.isdisjoint(names) and all(re.fullmatch(r"[0-9]{3}\.jpg",n) and ws.path("原稿/"+n).is_file() for n in omit),
               "合刊缺少附页，无法完成通读。")
        order=["原稿/"+n for n in sorted(set(names)|omit)]
        if ws.path(READING).exists():
            ensure(read(ws,READING)==order,"合刊读序已变化，请核对当前稿次。")
        else:save(ws,READING,order)
        if s.get("study_sheets"):
            import desk_sheets
            desk_sheets.setup(ws,s)

READING="校对台账/合刊读序.json"
SEEN="校对台账/通读"

def reading(ws):
    body={path:n for n,path in read(ws,INDEX).items()}
    order=read(ws,READING) if ws.path(READING).exists() else list(body)
    seen=seen_pages(ws)
    sheet_labels={}
    if ws.study:
        import desk_sheets
        if ws.path(desk_sheets.RECEIPT+"收尾.json").is_file():order=list(body)
        else:sheet_labels={v["source"]:"资料附页"+k for k,v in read(ws,desk_sheets.INDEX).items()}
    return "\n".join(f'{i:03} {path} '+("正文"+body[path] if path in body else sheet_labels.get(path,"附页（只读）"))+
                     ("" if getattr(ws,"native",False) else " 已预览" if path.split("/")[-1] in seen else " 未读") for i,path in enumerate(order,1))

def seen_pages(ws):
    folder=ws.path(SEEN)
    return {p.stem for p in folder.glob("*.ok")} if folder.is_dir() else set()

def mark_preview(ws,paths):
    if ws.role!="汉化" or not ws.study:return
    for path in paths:
        if re.fullmatch(r"原稿/[0-9]{3}\.[a-zA-Z]+",path):
            ws.out(SEEN+"/"+path.split("/")[-1]+".ok",b"view")

def require_read(ws):
    # Codex may have viewed an original with its native image tool. The proxy
    # cannot infer a missing read from an absent workspace.view event.
    if getattr(ws,"native",False) or getattr(ws,"local_part",False):return
    if not ws.path(READING).is_file():return
    seen=seen_pages(ws)
    remaining=[p for p in read(ws,READING) if p.split("/")[-1] not in seen]
    if remaining:raise ReviewError(f"通读尚缺 {len(remaining)} 页，请按 reading 顺序用 view 查看整页，从 {remaining[0]} 继续。附页也要读。",code="READ_PENDING")

def page_no(n):
    ensure(type(n) in (int,str) and re.fullmatch(r"[0-9]{1,3}",str(n)) and 1<=int(n)<=999,"请填交付页号，如 003。")
    return f"{int(n):03}"

def original(ws,n,key):
    n=page_no(n)
    expected=read(ws,INDEX).get(n)
    ensure(expected is not None and expected==key,f"第{n}页与正文页序不一致。请按 pages 返回的交付序号对应原图。")

def files(ws,n,src):
    out=f"交付/zh-cn/{n}.jpg"
    paths=[src,out]
    if not ws.path(f"保留记录/{n}.json").is_file():
        paths+=[f"工程/{n}-clean.png",f"工程/{n}.json"]
    for key in paths:
        ensure(ws.path(key).is_file(),f"第{n}页缺少 {key}，请先完成该页再派校对。")
    if len(paths)==2:
        record=read(ws,f"保留记录/{n}.json")
        ensure(record["sha256"]==digest(ws,out) and record.get("source",src)==src,f"第{n}页保留图已改变。")
    else:
        plan=read(ws,paths[-1])
        ensure(plan["source"]==src and plan["page"]==int(n),f"第{n}页工程和原稿不对应。")
    return paths

def scope(ws,pages):
    index=read(ws,INDEX)
    ensure(isinstance(pages,list) and 1<=len(pages)<=999,"pages 填正文页号数组。")
    result=[]
    for item in pages:
        n=page_no(item)
        ensure(n in index,"没有第"+n+"页。")
        result.extend(files(ws,n,index[n]))
    return json.dumps(list(dict.fromkeys(result)),ensure_ascii=False)

def stamp(ws,paths):
    """Keep the original byte digests for old receipts and exact image checks."""
    result={}
    for key in paths:
        data=ws.path(key).read_bytes()
        result[key]=sha256(data).hexdigest()
        if key.endswith(".json"):result["@plan"]=_canonical(json.loads(data))
    return result

def _canonical(value):
    buf=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False)
    return sha256(buf.encode("utf8")).hexdigest()

def same_version(previous,current):
    """JSON object order and indentation have no bearing on the artwork."""
    if previous==current:return True
    if not isinstance(previous,dict) or "@plan" not in current:return False
    if "@plan" not in previous:
        return previous=={k:v for k,v in current.items() if k!="@plan"}
    return previous.keys()==current.keys() and all(
        k.endswith(".json") or previous[k]==v for k,v in current.items())

def _render_key(n):
    return f"校对台账/出图/{n}.json"

def note_render(ws,source,page,plan_bytes,jpeg):
    """Bind the trusted renderer's output to its plan. Never bless a later file edit."""
    n=page_no(page)
    src_clean=f"工程/{n}-clean.png"
    proof={source:digest(ws,source),src_clean:digest(ws,src_clean),
           f"交付/zh-cn/{n}.jpg":sha256(jpeg).hexdigest(),f"工程/{n}.json":sha256(plan_bytes).hexdigest(),
           "@plan":_canonical(json.loads(plan_bytes))}
    save(ws,_render_key(n),proof)

def _layout(ws,n,hashes):
    """Only compare ordinary text rendered by this adapter. A missing hint costs a review, never a sign-off."""
    if "@plan" not in hashes or not ws.path(_render_key(n)).is_file():return None
    try:
        if not same_version(read(ws,_render_key(n)),hashes):return None
        cfg=read(ws,f"工程/{n}.json")
        if _canonical(cfg)!=hashes["@plan"]:return None
        evidence=cfg.pop("measurement")
        if not cfg["layers"]:return None
        from plate_guard import speech
        ink=evidence["ink"]
        if len(ink)!=len(cfg["layers"]):return None
        boxes=[]
        for i,(layer,glyph) in enumerate(zip(cfg["layers"],ink),1):
            if glyph["layer"]!=i:return None
            x,y,w,h=glyph["box"]
            if w<=0 or h<=0:return None
            boxes.append([x,y,x+w,y+h])
            if not speech(layer):continue
            # Keep text, line order, direction, source anchors, groups, masks
            # and all unknown fields. Only these explicit style edits qualify.
            for field in ("box","size","font","color","stroke","strokeColor"):
                layer.pop(field,None)
        # A page may contain untouched SFX and measured dialogue together.
        # Include their resolved orientation/trajectory as well as raw controls.
        return {"content":_canonical([cfg,evidence.get("directions",[])]),"boxes":boxes}
    except (ValueError,TypeError,AttributeError,KeyError,OSError):
        return None

def _same_reading(old,new):
    if not (isinstance(old,dict) and new and old.get("content")==new["content"]):return False
    a,b=old.get("boxes",[]),new["boxes"]
    if not isinstance(a,list) or len(a)!=len(b) or any(
        not isinstance(rect,list) or len(rect)!=4 or any(type(x)!=int for x in rect) for rect in a):return False
    # Disjoint moves or a change of neighbours/read order need both reviewers.
    def order(u,v,axis):
        return -1 if u[axis+2]<=v[axis] else 1 if v[axis+2]<=u[axis] else 0
    for i,(u,v) in enumerate(zip(a,b)):
        for axis in (0,1):
            if order(u,v,axis):return False
            for j in range(i):
                left,right=order(u,a[j],axis),order(v,b[j],axis)
                if left!=right:return False
                if not left and not order(u,a[j],1-axis):
                    # Overlapping text blocks are ambiguous, even when still overlapping.
                    if u!=v or a[j]!=b[j]:return False
    return True

def validity(ws,n,role,row,hashes):
    if not isinstance(row,dict) or (row.get("page"),row.get("role"))!=(n,role):return ""
    old=row.get("hashes")
    if same_version(old,hashes):return "same"
    if (role!=ROLES[0] or row.get("issues")!=[] or not isinstance(old,dict)
            or not row.get("layout") or old.keys()!=hashes.keys() or "@plan" not in hashes):return ""
    # No carry-over for a different source, a changed plate or a JPEG-only edit.
    if (old["@plan"]==hashes["@plan"] or any(old[k]!=v for k,v in hashes.items()
            if k.startswith("原稿/") or k.endswith("-clean.png"))):return ""
    return "layout" if _same_reading(row["layout"],_layout(ws,n,hashes)) else ""

def picture(ws,paths):
    # A temporary comparison, never saved as a deliverable.
    views=[]
    for key in paths:
        im=ws.image(key)
        im.thumbnail((1080,1600) if len(paths)==1 else (970,1450),Image.Resampling.LANCZOS)
        views.append(im)
    im=views[0]
    if len(views)>1:
        im=Image.new("RGB",(sum(i.width for i in views)+12,max(i.height for i in views)),"#6b7280")
        im.paste(views[0],(0,0));im.paste(views[1],(views[0].width+12,0))
    buf=BytesIO();im.save(buf,format="JPEG",quality=92)
    return "data:image/jpeg;base64,"+base64.b64encode(buf.getvalue()).decode("ascii")

def meaningful(value):
    """A short concrete observation is useful. A bare verdict is not evidence."""
    if not isinstance(value,str) or len(value)>4096:return False
    words=re.sub(r"[\W_]+","",value)
    return (any(ch.isalpha() for ch in words) and not re.fullmatch(
        r"(?:已检查|已核对|核对|没有问题|无问题|无误|通过|正常|合格|标记|OK|PASS|无|未发现问题|无异常|同上|待定|\d)+",words,re.I))

def flags(cfg):
    """Only localizable suggestions. A human or a reviewing worker judges the actual image."""
    issues=[]
    boxes=[]
    for i,layer in enumerate(cfg["layers"],1):
        x,y,w,h=layer["box"]
        text=layer["text"]
        location=f"框{i}({x},{y})"
        if any(re.fullmatch(r"[，。？！!?、….,…〜～~]+",line.strip()) for line in text.splitlines()):
            issues.append(location+" 标点或符号孤列")
        if re.search(r"[\u3041-\u3096\u30a1-\u30fa]",text):issues.append(location+" 含假名，核是否应保留")
        if "｜" in text or "／" in text:issues.append(location+" 疑似印入断句标记")
        for idx,a,b,c,d in boxes:
            area=max(0,min(x+w,a+c)-max(a,x))*max(0,min(y+h,b+d)-max(b,y))
            if area>0.18*min(w*h,c*d):issues.append(f"框{idx}与{location} 外框相交，放大查墨迹")
        boxes.append((i,x,y,w,h))
    if cfg["erase"] and not boxes:issues.append("清除过原字但没有印字层")
    if boxes and not cfg["erase"]:issues.append("未清底，有新增印字，核对是否叠字")
    return issues[:25]

def receipt(role,n):
    return f"校对台账/{role}/{n}.json"

def _pixels(ws,key):
    # Compare decoded pixels, ignoring EXIF, PNG metadata and container differences.
    with ws.image(key) as im:
        h=sha256(f"{im.width},{im.height}:".encode("ascii"))
        for top in range(0,im.height,192):
            h.update(im.crop((0,top,im.width,min(top+192,im.height))).tobytes())
        return h.hexdigest()

def repair_progress(ws,previous,row,paths):
    """Count consecutive visual versions with open issues, within just this role and source."""
    old=previous.get("repair",{})
    prior=previous.get("hashes",{})
    src=paths[0]
    same=(previous.get("page")==row["page"] and previous.get("role")==row["role"] and previous.get("issues")
          and isinstance(prior,dict) and prior.get(src)==row["hashes"][src] and isinstance(old,dict)
          and type(old.get("versions"))==int and 0<old["versions"]<1000000)
    def image_key(index,field):
        if len(paths)<=index:return None
        name=paths[index]
        if same and prior.get(name)==row["hashes"][name] and isinstance(old.get(field),str):
            return old[field]
        return _pixels(ws,name)
    final=image_key(1,"final")
    clean=image_key(2,"clean")
    state="first"
    versions=1
    if same:
        flags=(old.get("final")!=final,old.get("clean")!=clean)
        state={(True,True):"both",(True,False):"final",(False,True):"clean",(False,False):"same"}[flags]
        versions=old["versions"]+int(any(flags))
    return dict(versions=versions,state=state,final=final,clean=clean)

def repair_note(row,advice=False):
    info=row.get("repair")
    if not row.get("issues") or not isinstance(info,dict):return ""
    versions=info.get("versions")
    status=info.get("state")
    label={"same":"与上次相比，画面未变，未增加版次","clean":"仅清底有变化","final":"仅成图有变化","both":"成图和清底均有变化"}
    if type(versions)!=int or not 1<=versions<=1000000 or not isinstance(status,str) or status not in label:return ""
    summary=(f"连续 {versions} 版待修，" if versions>1 else "")+label[status]+"。"
    if advice:
        if status=="same":
            summary+="请先核对返修是否写到对应页。若怀疑误报，按原位置另派独立复核。"
        elif versions>=2:
            summary+="可并行推进其余定稿页。汇总两岗意见，核对争议位置的原图、清底和成图，只修相关局部，再派复核。"
    return summary

def audit(ws,op,page,body):
    """Keep the single-page protocol. A group is one tool call, never a composite thumbnail."""
    if op not in ("blind","compare","record") or not isinstance(page,str) or "," not in page:
        return _audit_one(ws,op,page,body)
    pages=[page_no(s.strip()) for s in page.split(",")]
    ensure(1<len(pages)<=3 and len(pages)==len(set(pages)),"一次校对 1 至 3 个不同的正文页号，如 1,2,3。")
    entries={}
    if op!="blind":
        try:
            pairs=json.loads(body,object_pairs_hook=_object)
            ensure(isinstance(pairs,dict),"按页号提交 JSON 对象，如 {\"1\":\"初读观察\",\"2\":\"初读观察\"}。")
            entries={page_no(k):v for k,v in pairs.items()}
            ensure(len(entries)==len(pairs) and set(entries)==set(pages),"请逐页提供本批页号对应的内容，勿漏页或重复页号。")
        except ValueError:
            raise ReviewError("多页 "+op+" 的 body 用页号作键的 JSON 对象。") from None
    # Check the whole request before recording any page. Keep the blind side
    # closed on invalid input, including a stale or out-of-scope last page.
    pending=[];out=[]
    for n in pages:
        value=entries.get(n,"")
        if op=="record":value=json.dumps(value,ensure_ascii=False)
        try:out.append(_audit_one(ws,op,n,value,pending))
        except ReviewError as error:raise ReviewError(f"第{n}页　{error}") from None
    for commit in pending:commit()
    return "\n".join(out)

def _object(pairs):
    result=dict(pairs)
    ensure(len(result)==len(pairs),"同一字段重复，请核对页号与记录。")
    return result

def _audit_one(ws,op,page,body,pending=None):
    role=ws.role
    ensure(role in ROLES and re.fullmatch("[0-9a-f]{32}",ws.session),"仅限独立校对会话。")
    n=page_no(page)
    src=read(ws,INDEX).get(n)
    ensure(src and src in ws.scope and f"交付/zh-cn/{n}.jpg" in ws.scope,"未获该页完整授权。请主编按 pages 派校对。")
    paths=files(ws,n,src)
    ensure(set(paths)<=set(ws.scope),"缺少清底或工程授权。请主编按 pages 派校对。")
    raw,printed=paths[:2]
    key=f"校对台账/过程/{ws.session}/{n}.json"
    target=receipt(role,n)
    hashes=stamp(ws,paths)
    if op=="blind":
        image=picture(ws,[raw if role==ROLES[0] else printed])
        def commit():save(ws,key,dict(step="blind",hashes=hashes))
        if pending is None:commit()
        else:pending.append(commit)
        return image
    ensure(ws.path(key).is_file(),"先用 blind 独立读这一页。")
    state=read(ws,key)
    ensure(same_version(state["hashes"],hashes),"审校期间页面有变，请对新图重新 blind。")
    if op=="compare":
        ensure(meaningful(body),"body 直接写盲读时具体看到的页内位置、原字或读序，不能只填通过。")
        image=picture(ws,[printed] if role==ROLES[0] else [raw]+paths[2:3])
        def commit():save(ws,key,dict(state,step="compare",observed=body.strip()))
        if pending is None:commit()
        else:pending.append(commit)
        return image
    ensure(state["step"]=="compare","请用 compare 提交盲读观察并核对另一侧图。")
    cfg=read(ws,paths[-1]) if len(paths)>2 else None
    risks=alerts(ws,n,cfg,peers=op in ("signals","spot")) if cfg and role==ROLES[1] else []
    modern=ws.path("校对台账/工具版本.json").is_file()
    if modern:import review_zoom
    if op=="signals":
        if not cfg:return "保留图，核对原字、范围和完整性。"
        if modern:return review_zoom.report(state,risks,flags(cfg))
        notes=[f"{i}. "+d["what"]+" "+str(d["box"]) for i,d in enumerate(risks,1)]
        return "\n".join(notes+flags(cfg))[:3600] or "无自动提示，仍需看图。"
    if op=="spot":
        ensure(cfg is not None,"完整保留图可用 view 复查。")
        if modern:
            image,seen=review_zoom.spot(ws,paths,body,state,risks)
            save(ws,key,dict(state,zoom=True,seen=seen))
            return image
        if body.strip().isdigit():
            k=int(body.strip())
            ensure(1<=k<=len(risks),"请填 signals 的风险序号。")
            rect=risks[k-1]["box"]
        else:
            rect=json.loads(body)
        image=magnify(ws,paths,rect)
        save(ws,key,dict(state,zoom=True))
        return image
    ensure(op=="record","需要 record 结论。")
    try:d=json.loads(body,object_pairs_hook=_object)
    except ValueError:raise ReviewError("record 的 body 须为 JSON 对象。")
    if isinstance(d,dict) and "ok" in d:
        ensure(set(d)<={"ok","reason"},"有待修项时请用 checked、issues 和可选的 reason。")
        d=dict(checked=d["ok"],issues=[],reason=d.get("reason",""))
    ensure(isinstance(d,dict) and isinstance(d.get("issues"),list) and len(d["issues"])<=50,
           "通过时用 ok 写明核对结果，待修时用 issues 标出问题。")
    issues=[]
    for row in d["issues"]:
        at=row.get("at") if isinstance(row,dict) else None
        if isinstance(at,list) and len(at) in (2,4) and all(type(v) is int and v>=0 for v in at):
            at="["+",".join(map(str,at))+"]"
        located=meaningful(at) or isinstance(at,str) and re.fullmatch(r"\s*[\[(]?\s*\d+(?:\s*[,，]\s*\d+){1,3}\s*[\])]?\s*",at)
        ensure(located and meaningful(row.get("problem")),
               "请指出位置 at 和问题 problem。修法 fix 可省略。")
        fix=row.get("fix") or ""
        ensure(isinstance(fix,str),"fix 可省略，或用文字说明修法。")
        issues.append(dict(at=at.strip(),problem=row["problem"].strip(),fix=fix.strip()))
    if issues and not meaningful(d.get("checked")):
        d["checked"]="，".join(i["at"]+" "+i["problem"] for i in issues)[:4096]
    ensure(meaningful(d.get("checked")),"请写对照后看到的具体位置、文字或现象。")
    previous=read(ws,target) if ws.path(target).is_file() else {}
    same_session_issue=(previous.get("session")==ws.session and same_version(previous.get("hashes"),hashes) and previous.get("issues"))
    if modern and same_session_issue and not issues:
        raise ReviewError(f"第{n}页同版仍有未解决项。原回执已保存。本次校对不能撤销本人标记，重复 record 或补 reason 不会改变结论。继续检查下一页，完成后交主编安排返修或独立复核。")
    # Machine candidates are navigation aids. Only a reviewer's own findings
    # require resolution on this edition, even if the detector labels a spot critical.
    if previous.get("issues") and not issues and same_version(previous["hashes"],hashes):
        ensure(previous.get("session")!=ws.session and meaningful(d.get("reason")),
               "同版仍有未解决项。请先返修，确属误报须独立复查并在 reason 写明保留依据。")
    result=dict(page=n,role=role,session=ws.session,hashes=hashes,observed=state["observed"],
                checked=d["checked"].strip(),issues=issues,alerts=risks,zoom=bool(state.get("zoom")),reason=str(d.get("reason",""))[:4096])
    if modern and role==ROLES[1]:result["seen"]=state.get("seen",[])
    if role==ROLES[0] and not issues:
        layout=_layout(ws,n,hashes)
        if layout:result["layout"]=layout
    if modern and issues:result["repair"]=repair_progress(ws,previous,result,paths)
    def commit():_store_record(ws,n,role,paths,target,result,previous,modern)
    if pending is None:commit()
    else:pending.append(commit)
    advice="已交主编处理。继续下一页，疑似误报也须另派独立复核。" if modern and issues else ""
    return f"{role} 第{n}页已记录，待核 {len(issues)} 项。"+repair_note(result)+advice

def _progress(ws,paths,target,result):
    # Derived metadata for the side panel. Never rewrite evidence or sign on
    # behalf of the original reviewer when carrying a text check forward.
    try:
        def stats(path):
            info=ws.path(path).stat()
            return [info.st_size,info.st_mtime_ns//100]
        n,role=result["page"],result["role"]
        key=f"校对台账/进度/{role}/{n}.json"
        meta=dict(page=n,role=role,raw=paths[0].split("/")[-1],pending=len(result["issues"]),
                  stamps=[stats(k) for k in [target,*paths]])
        if not ws.path(key).is_file() or read(ws,key)!=meta:save(ws,key,meta)
    except (OSError,ValueError):pass

def _store_record(ws,n,role,paths,target,result,previous,modern):
    issues,risks=result["issues"],result["alerts"]
    if previous:
        from uuid import uuid4
        save(ws,"校对台账/旧版/"+uuid4().hex+".json",previous)
    save(ws,target,result)
    if modern:_progress(ws,paths,target,result)
    lines=[f"第 {n} 页 · {role}","初读　"+result["observed"],"对照　"+result["checked"]]
    lines.extend("工具提示（仅供参考）　"+a["what"]+" "+str(a["box"]) for a in risks)
    lines.extend(f'{v["at"]}　{v["problem"]} → {v["fix"]}' for v in issues)
    if result["reason"]:lines.append("复查　"+result["reason"])
    if repair_note(result):lines.append("返修　"+repair_note(result))
    lines.append("本次记录　"+("有待核项" if issues else "未发现待核项")+"。仅对应审校时的版本。")
    ws.out(f"回稿/{role}/{n}-核对记录.txt",("\n".join(lines)+"\n").encode("utf8"))

def plan_review(ws, selected):
    """Resolve both scopes without sending either reviewer's observations to its peer."""
    index=read(ws,INDEX)
    ensure(isinstance(selected,list) and 1<=len(selected)<=999,"pages 填正文页号数组。")
    plan={role:{"pages":[],"files":[]} for role in ROLES}
    for n in dict.fromkeys(page_no(item) for item in selected):
        ensure(n in index,"没有第"+n+"页。")
        paths=files(ws,n,index[n])
        hashes=stamp(ws,paths)
        for role in ROLES:
            key=receipt(role,n)
            try:
                row=read(ws,key) if ws.path(key).is_file() else {}
            except (OSError,ValueError,TypeError):
                row={}
            if validity(ws,n,role,row,hashes) and row.get("issues")==[]:
                continue
            plan[role]["pages"].append(int(n))
            plan[role]["files"].extend(paths)
    return json.dumps(plan,ensure_ascii=False,separators=(",",":"))


def report(ws,selected=None,detail=False,verify=False):
    mapping=read(ws,INDEX)
    if selected is not None:
        ensure(isinstance(selected,list) and len(selected)>0,"按页号数组筛选。")
        selected={page_no(n) for n in selected}
        ensure(selected<=mapping.keys(),"页码超出正文范围。")
    pending={role:[] for role in ROLES}
    missing=[];remarks=[];carried=[];checked={k:0 for k in ROLES}
    # Reuse the hashes already computed for the receipts. A rewritten log or
    # timestamp does not count as a change to the unreviewed pages.
    revision=sha256()
    for n,src in mapping.items():
        if selected and n not in selected:continue
        try:
            paths=files(ws,n,src)
            hashes=stamp(ws,paths)
        except (ReviewError,OSError,KeyError,ValueError,TypeError) as error:
            if verify and isinstance(error,PermissionError):raise
            if verify and isinstance(error,ReviewError):remarks.append(str(error))
            missing.append(n);continue
        if verify:
            revision.update(n.encode())
            for k,h in hashes.items():
                if k=="@plan" or k.endswith((".jpg",".png")):revision.update(h.encode())
        for role in ROLES:
            key=receipt(role,n)
            row=read(ws,key) if ws.path(key).is_file() else {}
            valid=validity(ws,n,role,row,hashes)
            if not valid:
                pending[role].append(n+("已改" if row else ""));continue
            if valid=="layout":carried.append(n)
            if row["hashes"]!=hashes and ws.path("校对台账/工具版本.json").is_file():
                _progress(ws,paths,key,row)
            if row["issues"]:
                pending[role].append(n+"待修")
                if repair_note(row):remarks.append(f"{role} {n}　"+repair_note(row,advice=True))
                for d in row["issues"]:
                    advice=" → "+d["fix"] if d.get("fix") else ""
                    remarks.append(f'{role} {n} {d["at"]} {d["problem"]}'+advice)
            else:
                checked[role]+=1
                if detail:remarks.append(f'{role} {n} {row["observed"]} → {row["checked"]}')
    lines=["正文"+str(len(mapping))+"页"]
    if missing:lines.append("未出图或工程不一致 "+",".join(missing))
    for role in ROLES:
        lines.append(f"{role} 已核 {checked[role]}"+("，待处理 "+",".join(pending[role]) if pending[role] else ""))
    if carried:lines.append("仅版面变动，沿用原文校对 "+",".join(carried))
    done=not missing and not any(pending.values())
    if verify and not done:
        details="\n".join(remarks[:3])[:760]
        raise ReviewError("；".join(lines)+"。用 reviews 查询具体问题，返修后复审改页。"+("\n"+details if details else ""),
                          code="REVIEW_PENDING",revision=revision.hexdigest())
    return ("全部通过\n" if done else "尚未通过\n")+"\n".join(lines+remarks)[:32000]

def finish(ws,archive=False):
    report(ws,verify=True)
    count=len(read(ws,INDEX))
    if archive:
        from package_book import package
        titles=[p.name.removesuffix("[中国翻訳].zip") for p in ws.path("交付").iterdir() if p.name.endswith("[中国翻訳].zip")]
        if len(titles)!=1:raise ReviewError("请先生成本版正文阅读包。" if not titles else "发现多个阅读包，请核对本版归档。",code="BODY_EXPORT")
        try:package(ws.path("交付"),titles[0],count,verify_only=True)
        except PermissionError:raise
        except Exception:raise ReviewError("阅读包与本版正文不符，请重新核对页数、页序和归档版本。",code="BODY_EXPORT") from None
    return count

def after_compare(ws,key):
    ensure(key in ws.scope and re.fullmatch("[0-9a-f]{32}",ws.session),"仅限本次获准的页面。")
    for n,src in read(ws,INDEX).items():
        if key in (src,f"交付/zh-cn/{n}.jpg",f"工程/{n}-clean.png",f"工程/{n}.json"):
            memo=f"校对台账/过程/{ws.session}/{n}.json"
            ensure(ws.path(memo).exists() and read(ws,memo).get("step")=="compare","本页请先 blind、compare，再看局部。")
            return
    raise ReviewError("独审只能查看已对照的本次页面与工程参数。")

def alerts(ws,n,cfg,*,peers=True):
    signals=list(cfg.get("measurement",{}).get("alerts",[]))
    if "measurement" not in cfg and cfg["layers"]:
        signals.append(dict(code="check",box=cfg["layers"][0]["box"],what="旧版工程未保存实测墨迹，请放大核对"))
    from desk_geometry import group_mismatch
    grouped={}
    for a in cfg["layers"]:
        if a.get("group"):grouped.setdefault(a["group"],[]).append(a)
    for peer in ws.scope if peers and grouped else ():
        if not re.fullmatch(r"工程/\d{3}\.json",peer) or peer==f"工程/{n}.json":continue
        for other in read(ws,peer)["layers"]:
            for a in grouped.get(other.get("group"),()):
                if group_mismatch(a,other):
                    signals.append(dict(code="size",box=a["box"],what="跨页同组字号与 "+peer[3:6]+" 页不一致，请核原图"))
    if ws.path("校对台账/工具版本.json").is_file():
        from plate_guard import unique
        return unique(signals)
    return signals

def magnify(ws,paths,rect):
    from desk_geometry import rectangle,pad
    ims=[]
    for path in [paths[0],paths[2],paths[1]]:
        im=ws.image(path)
        window=pad(rectangle(rect,*im.size),im.size,18)
        im=im.crop(window)
        k=min(3,680/im.width,950/im.height)
        im=im.resize((max(1,int(im.width*k)),max(1,int(im.height*k))),Image.Resampling.LANCZOS)
        ims.append(im)
    w,h=ims[0].size
    out=Image.new("RGB",(w*3+16,h),"#67717e")
    for i,im in enumerate(ims):out.paste(im,(i*(w+8),0))
    buf=BytesIO();out.save(buf,format="JPEG",quality=97,subsampling=0)
    return "data:image/jpeg;base64,"+base64.b64encode(buf.getvalue()).decode("ascii")

