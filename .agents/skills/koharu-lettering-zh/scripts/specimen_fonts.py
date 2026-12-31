"""Discover installed and approved fonts for Codex. Never install, extract or embed any font."""
from dataclasses import dataclass
from pathlib import Path
import os
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
# Same pure Python font adapters as the desktop client. No window, server or task session.
BIN = ROOT / ".agents/desk/bin" if HERE.parents[2].name == ".agents" else ROOT
if str(BIN) not in sys.path:
    sys.path.append(str(BIN))
import workspace_fonts


@dataclass(frozen=True)
class Trial:
    name: str
    face: object
    family: str
    local: str
    kind: str
    aliases: tuple = ()


def paths(book):
    """Read only the workflow library, explicitly registered folders, and the book's own font folder."""
    import desk_access as access
    root = access.library()
    seen = set()
    # User-selected folders can be local junctions. Check the recorded final destination on each refresh.
    registries = [root / "字体来源.json"]
    if len(book.parents) >= 5 and book.parents[4].name == ".cast-jobs":
        job = book.parents[3].name
        if re.fullmatch("[0-9a-f]{32}", job):
            registries.append(root / "授权" / (job + ".json"))
    candidates = [(book / "字体", None, "本书")]
    if root.is_dir():
        candidates.append((root, None, "共享字库"))
        for folder in sorted(root.iterdir()):
            if folder.name not in {workspace_fonts.FONT.parents[1].name, "授权"} and not folder.name.startswith(".") and folder.is_dir():
                candidates.append((folder, None, "共享字库"))
    for index, path in enumerate(registries):
        config = access.read_record(path)
        if config.get("job", "") != (path.stem if index else ""):
            continue
        rows = config.get("folders")
        if isinstance(rows, list):
            for item in rows[:64]:
                if isinstance(item, dict) and isinstance(item.get("path"), str) and isinstance(item.get("target"), str):
                    candidates.append((Path(item["path"]),Path(item["target"]),"指定目录"))
    for path, target, origin in candidates:
        if not path.is_absolute() or path.drive.startswith("\\") or path.parent == path:
            continue
        try:
            real = access.solid(path.resolve(strict=True),True)
            if real in seen or real != (target or path):
                continue
            if origin != "本书" and ".cast-jobs" in (part.casefold() for part in real.parts):
                continue
            seen.add(real)
            yield from ((f,origin) for f in access.safe_files(real))
        except (OSError,ValueError,RuntimeError):
            continue


def _label(face):
    from fontTools.ttLib import TTFont
    with TTFont(str(face.path),fontNumber=face.index,lazy=True) as font:
        names=font["name"]
        aliases=tuple(dict.fromkeys(n.toUnicode().strip() for n in names.names if n.nameID in (1,4,6,16) and n.langID in (0x409,0x804,0x404)))
        family=names.getBestFamilyName() or face.name
        local=names.getDebugName(6) or face.name
        display=face.name
        # Display the localised family name when the full name is only available in Latin.
        cn=next((s for s in aliases if re.search(r"[\u3400-\u9fff]",s)),None)
        if cn and not re.search(r"[\u3400-\u9fff]",display):
            style=names.getBestSubFamilyName() or ""
            display=cn if not style or cn.casefold().endswith(style.casefold()) else cn+" "+style
        if len(display)>95 or re.search(r'[\x00-\x1f\\/<>|:*?"\x7f]',display):
            display=face.name
        return display,family,local,tuple(dict.fromkeys((*aliases,face.path.stem)))


def active_fonts():
    """Offer one regular face per basic Simplified Chinese family, never the full Windows list."""
    if os.name != "nt":
        return []
    import system_fonts
    live = []
    for localized, fall_back in (("宋体", "SimSun"), ("黑体", "SimHei"), ("楷体", "KaiTi"),
                                 ("仿宋", "FangSong"), ("微软雅黑", "Microsoft YaHei"), ("等线", "DengXian")):
        for name in (localized, fall_back):
            try:
                with system_fonts.using_face(name, 48):
                    live.append(name)
                    break
            except (ValueError, OSError):
                continue
    return live


def _id(value):
    return re.sub(r"[\s._-]+","",value).casefold()


def catalog(book):
    import desk_access as access
    seen, aliases, labels = set(), set(), set()
    pool, skipped = [], []
    revised=workspace_fonts.WORKSPACE / workspace_fonts.FONT
    updated=workspace_fonts.additions()
    listed = ([(revised,"共享字库")] if revised.is_file() else []) + list(paths(book))
    for path, kind in listed:
        try:
            for face in access.faces_at(path):
                key=(face.digest,face.index)
                if key in seen: continue
                revision=updated.get(face.digest)
                if revision and revision[0] != path: continue
                seen.add(key)
                if path==revised and (revision[2] if revision else face.digest)!=workspace_fonts.REVISED:
                    raise ValueError("wrong revision")
                name,family,local,other=_label(face)
                if path==revised or face.digest==workspace_fonts.REVISED: name=workspace_fonts.NAME
                if face.digest==workspace_fonts.ORIGINAL: name="沐瑶软笔手写体 原版"
                if name in labels:
                    name=name[:84]+" ("+path.suffix[1:].upper()+")"
                if name in labels:
                    name=name[:79]+" ("+face.digest[:7]+"-"+str(face.index)+")"
                labels.add(name)
                aliases.update(_id(s) for s in (name,*other))
                pool.append(Trial(name,face,family,local,kind,other))
        except Exception:
            skipped.append(path.name)
    try:
        live=active_fonts()
    except (ImportError,OSError,AttributeError):
        live=[]
        skipped.append("Windows")
    for name in live:
        if name in labels or _id(name) in aliases: continue
        pool.append(Trial(name,access.Live(name),name,name,"Windows"))
    return pool,skipped


def render(groups,book,requested=()):
    """One reusable sample matrix for interactive HTML. Only the approved strings are rasterized."""
    from local_letter import samples
    choices, skipped = catalog(book)
    rendered=[]
    requested_names={_id(f if isinstance(f,str) else f.get("name","")) for f in requested}
    # Explicit preferences come first, but never narrow the set to an ad-hoc list.
    choices.sort(key=lambda t: not any(_id(n) in requested_names for n in (t.name,t.local,*t.aliases)))
    for t in choices:
        try:
            row=samples(None,[t.name],groups,{t.name:t.face})[0]
        except Exception:
            skipped.append(t.name)
            continue
        row.update(family=t.family,local=t.local,origin=t.kind,aliases=list(t.aliases))
        if hasattr(t.face,"digest"):
            row.update(sha256=t.face.digest,index=t.face.index)
        rendered.append(row)
    if skipped:
        print("未能试排　"+"、".join(skipped[:12]),file=sys.stderr)
    if not rendered:
        raise ValueError("找不到可渲染的字体，请检查共享字库或字体来源。")
    print(f"试字共 {len(rendered)} 款，文件字面 {sum('sha256' in row for row in rendered)} 款，Windows 基础字面 {sum('sha256' not in row for row in rendered)} 款。")
    from font_usage import ordered
    return ordered(rendered)
