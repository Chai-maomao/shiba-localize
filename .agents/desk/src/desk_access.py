"""Read-only, local, user-selected resources. No grant can be created by a model tool."""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import hashlib, json, os, re, stat

EXTENSIONS = {".ttf", ".otf", ".ttc", ".otc"}
def solid(file, directory=False):
    p=Path(file)
    if not p.is_absolute() or not p.drive or p.drive.startswith("\\") or ":" in str(p)[2:]:
        raise ValueError("local path required")
    st=p.lstat()
    if getattr(st,"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("linked resource")
    if directory:
        if not stat.S_ISDIR(st.st_mode):raise ValueError("not directory")
    elif not stat.S_ISREG(st.st_mode) or not 1<=st.st_size<=96*1024*1024:
        raise ValueError("invalid file")
    return p

def library():
    import workspace_fonts
    return workspace_fonts.WORKSPACE / workspace_fonts.FONT.parents[2]

def read_record(path):
    try:
        if not path.is_file() or solid(path).stat().st_size>512*1024:return {}
        value=json.loads(path.read_text(encoding="utf-8-sig"))
        return value if isinstance(value,dict) and value.get("version")==1 else {}
    except (OSError,ValueError,TypeError):return {}

def zone(ws):
    if ws.role not in ("汉化","整理","嵌字") or len(ws.root.parents)<4:return ""
    job=ws.root.parent if ws.role=="整理" else ws.root.parents[3]
    if ws.role!="整理" and ws.root.parents[2].name in ("对象一","对象二"):job=job.parent
    if job.parent.name!=".cast-jobs" or not re.fullmatch(r"[a-f0-9]{32}",job.name):return ""
    return job.name

def approved(ws):
    ident=zone(ws)
    if not ident:return {}
    box=library()/"授权"
    record=read_record(box/(ident+".json"))
    if record.get("job")!=ident:return {}
    return record

def modern(ws):
    return ws.role in ("汉化","嵌字") and ws.path("校对台账/工具版本.json").is_file()

def directories(ws):
    import workspace_fonts
    if not modern(ws):return []
    sources=[]
    if modern(ws):
        root=library()
        if root.is_dir():
            for p in sorted(root.iterdir()):
                if p.name in ("授权",workspace_fonts.FONT.parents[1].name) or p.name.startswith("."):continue
                if p.is_dir():sources.append(dict(path=str(p),target=str(p),local=True))
        for record in (read_record(root/"字体来源.json"),approved(ws)):
            if isinstance(record.get("folders"),list):sources.extend(record["folders"][:64])
    dirs=[]
    for item in sources:
        try:
            folder=Path(item["path"])
            if not folder.is_absolute() or folder.drive.startswith("\\"):continue
            real=solid(folder.resolve(strict=True),True)
            if real!=Path(item["target"]) or ".cast-jobs" in (k.casefold() for k in real.parts):continue
            if all(folder!=x[0] for x in dirs):dirs.append((folder,real,item.get("local",False)))
        except (ValueError,OSError,RuntimeError,TypeError,KeyError):continue
    return dirs

@dataclass(frozen=True)
class Face:
    name:str
    path:Path
    index:int
    weight:int
    digest:str

@dataclass(frozen=True)
class Live:
    name:str
    weight:int=400

def faces_at(file):
    from fontTools.ttLib import TTFont, TTCollection
    from PIL import ImageFont
    p=solid(file)
    if p.suffix.lower() not in EXTENSIONS or p.resolve(strict=True)!=p:return
    code=hashlib.sha256(p.read_bytes()).hexdigest()
    count=1
    if p.suffix.lower() in (".ttc",".otc"):
        with TTCollection(str(p),lazy=True) as collection:count=min(60,len(collection.fonts))
    for index in range(count):
        with TTFont(str(p),fontNumber=index,lazy=True) as font:
            nm=font["name"]
            names=[n.toUnicode().strip() for lang in (0x804,0x404) for n in nm.names if n.langID==lang and n.nameID==4]
            name=(names or [nm.getBestFullName() or p.stem])[0].strip()
            if not name or len(name)>95 or re.search(r'[\x00-\x1f\\/<>|:*?"\x7f]',name):continue
            weight=int(font["OS/2"].usWeightClass) if "OS/2" in font else 400
            style=name.rsplit("-",1)[-1].casefold()
            weight={"extralight":200,"light":300,"regular":400,"medium":500,"semibold":600,"bold":700,"heavy":900}.get(style,weight)
            ImageFont.truetype(str(p),24,index=index)
            yield Face(name,p,index,weight,code)

def safe_files(dir):
    try:
        for p in sorted(dir.iterdir()):
            if p.suffix.lower() in EXTENSIONS and not p.name.startswith(".") and not p.is_symlink():
                yield p
    except OSError:return

def catalog(ws, defaults, system=None):
    import workspace_fonts
    result=dict(defaults)
    if not modern(ws):return result
    internal=ws.path("字体")
    seen={(workspace_fonts.REVISED,0)} if (internal/workspace_fonts.FONT.name).is_file() else set()
    updated=workspace_fonts.additions()
    available=directories(ws)
    if modern(ws) and internal.is_dir():available.append((internal,internal,True))
    # Prefer the exact externally authorized face when present. Deduplicate by content and collection index.
    for _,folder,local in sorted(available,key=lambda item:item[2]):
        for p in safe_files(folder):
            if folder==internal and p.name in defaults.values():continue
            try:
                for face in faces_at(p):
                    fingerprint=face.digest,face.index
                    if fingerprint in seen:continue
                    if face.digest in updated and updated[face.digest][0] != p:continue
                    name=face.name
                    if name in result:name=name[:81]+" ("+face.digest[:8]+"-"+str(face.index)+")"
                    result[name]=face
                    seen.add(fingerprint)
            except Exception:continue
    if system is None:system=read_record(ws.path("校对台账/系统字体.json")).get("names",[])
    if isinstance(system,list):
        for name in system:
            if isinstance(name,str) and 1<=len(name)<=31 and name not in result and not re.search(r'[\x00-\x1f<>:|/\\*?"]',name):
                result[name]=Live(name)
    return result

def directory_query(ws,key,defaults,file=False):
    if ws.role not in ("汉化","嵌字"):return None
    parts=directories(ws)
    if not parts and not modern(ws):return None
    q=key.strip().strip('"').replace("\\","/").rstrip("/").casefold()
    if q in ("字体","./字体") and not file:
        pool=catalog(ws,defaults)
        extras=[(k,f) for k,f in pool.items() if isinstance(f,Face)]
        if not extras and not modern(ws):return None
        names=[f"字体/{v}  →  {k}" for k,v in defaults.items() if ws.path("字体/"+v).is_file()]
        return "\n".join(["measure 和 letter 的 font 填箭头右侧的完整字面名。"]+names+
                         [f"字体/{face.path.name}  →  {name}" for name,face in extras]+
                         (["其他可用系统字体按用户的选字回执指定，直接使用回执的 font 名称。"] if any(isinstance(v,Live) for v in pool.values()) else []))
    for alias,real,local in parts:
        identifiers={str(x).replace("\\","/").casefold().rstrip("/") for x in (alias,real,alias.name)}
        if not file and q in identifiers:
            lines=[]
            for p in safe_files(real):
                try:
                    for face in faces_at(p):lines.append(p.name+"  "+face.name)
                except Exception:continue
            return "\n".join(["用户已授权本目录只读字体。用 specimen 重新生成试字页即可，letter 按字面名使用，不用复制文件。",*lines])
        if file and q.endswith(tuple(EXTENSIONS)) and q.rpartition("/")[0] in identifiers|{"字体"}:
            for p in safe_files(real):
                if p.name.casefold()!=q.rpartition("/")[2]:continue
                try:return "\n".join(f"已授权字体 {f.name}  字重 {f.weight}。specimen 和 letter 可用。" for f in faces_at(p))
                except Exception:return None
    return None

def current_faces(ws,defaults,system=None):
    return {k:v for k,v in catalog(ws,defaults,system).items() if not isinstance(v,str) or ws.path("字体/"+v).is_file()}

def specimen_faces(ws, defaults):
    """Populate the first proof from the same approved directories and live font pool as refresh."""
    if not modern(ws):
        return current_faces(ws, defaults, [])
    try:
        from specimen_fonts import active_fonts
        live = active_fonts()
    except (ImportError, OSError, AttributeError, ValueError):
        live = []
    return current_faces(ws, defaults, live)


def font_origin(face):
    if isinstance(face, Live) or isinstance(face, str) and face.lower() in {
        "simhei.ttf", "simsun.ttc", "msyh.ttc", "simkai.ttf", "simfang.ttf", "deng.ttf"
    }:
        return "Windows"
    return "本地字库"


def proof_samples(ws, requested, groups, pool):
    from local_letter import samples
    from desk_review import ensure, save
    rows = []
    for name in requested:
        face = pool[name]
        try:
            row = samples(ws, [name], groups, pool)[0]
        except Exception:
            # Temporary activation can expire between GDI discovery and rasterisation.
            # A single unavailable font must not erase the other usable choices.
            continue
        row["origin"] = font_origin(face)
        if isinstance(face, Face):
            row.update(sha256=face.digest, index=face.index)
        rows.append(row)
    ensure(rows, "没有可用的试排字体，请检查本机字库。")
    if modern(ws):
        names = [row["name"] for row in rows if isinstance(pool[row["name"]], Live)]
        save(ws, "校对台账/系统字体.json", {"version":1, "names":names})
    from font_usage import ordered
    return ordered(rows)


def refresh(ws, key, defaults):
    """Rescan only after a native click. Keep the signed HTML untouched for feedback validation."""
    from desk_review import ensure, save
    from local_letter import samples
    ensure(ws.role=="汉化" and modern(ws) and re.fullmatch(r"工作台校样/[^/\\]+\.html",key),"请打开本版的选字页。")
    page=ws.path(key)
    ensure(page.is_file() and page.stat().st_size<=64*1024*1024,"选字页不存在或过大。")
    match=re.search(r'<script type="application/json" id="(proof-data|data)">(.*?)</script>',page.read_text(encoding="utf-8-sig"),re.S)
    ensure(match,"不是可更新的选字页。")
    cfg=json.loads(match[2])
    grouped=match[1]=="data"
    ensure(isinstance(cfg.get("key"),str) and 1<=len(cfg["groups"])<=7,"未识别这份校样。")
    if grouped:
        for g in cfg["groups"]:
            ensure(1<=len(g["samples"])<=3 and all(re.fullmatch(r"[^/\r\n]{1,5}(/[^/\r\n]{1,5})?",x["zh"]) for x in g["samples"]),"请核对试字样本。")
    pool=specimen_faces(ws,defaults)
    choices=[]
    skipped=0
    for name,face in pool.items():
        try:
            if grouped:
                row=samples(ws,[name],cfg["groups"],pool)[0]
                row["origin"]=font_origin(face)
                if isinstance(face, Face):row.update(sha256=face.digest, index=face.index)
            else:
                from local_letter import typeset,encode
                from PIL import Image
                import base64
                demos=[]
                for g in cfg["groups"]:
                    probe=str(g.get("demo") or "试字").strip()[:32].replace("/","\n")
                    mask,missing=typeset(ws,pool,name,40,probe)
                    im=Image.new("RGB",(mask.width+10,mask.height+10),"white")
                    im.paste("black",(5,5,mask.width+5,mask.height+5),mask)
                    demos.append(dict(src="data:image/png;base64,"+base64.b64encode(encode(im)).decode("ascii"),missing=missing))
                row=dict(name=name,samples=demos)
            choices.append(row)
        except Exception:skipped+=1
    ensure(choices,"没有字体可供试排，请检查字体来源。")
    save(ws,"校对台账/系统字体.json",{"version":1,"names":[c["name"] for c in choices if isinstance(pool[c["name"]],Live)]})
    from font_usage import ordered
    return json.dumps({"key":cfg["key"],"faces":ordered(choices),"grouped":grouped,"skipped":skipped},ensure_ascii=False,separators=(",",":"))
