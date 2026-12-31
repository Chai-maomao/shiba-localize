"""File tools for API-only sessions without a shell. Nothing here runs in Codex CLI."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import re
import shutil

from cast_flow import check_path, jobdir, require
from cast_insert import image_names, schedule
from cast_relay import NAMES

WORK = Path("C/临时/汉化工作区")


def folder(parent, relative, create=False):
    for name in Path(relative).parts:
        parent = parent / name
        if create:
            parent.mkdir(exist_ok=True)
        check_path(parent, True)
    return parent


def prepare(job, state):
    root = jobdir(job, state)
    stage = folder(root, "S", True)
    src = folder(job, "A/原稿")
    pages = folder(root, "B/pages")
    for base, target in ((src, "原稿"), (pages, "附页")):
        out = folder(stage, target, True)
        for name in image_names(base):
            if not (out / name).exists():
                shutil.copyfile(check_path(base / name), out / name)
    manifest = json.loads(check_path(pages / "manifest.json").read_text(encoding="utf-8-sig"))
    (stage/"附页位置.txt").write_text(json.dumps(manifest["placement"],ensure_ascii=False),encoding="utf8")


def arrange(ws, data):
    """A model supplies both ordered lists, including every insert at its chosen position."""
    root = ws.root.parent
    records = []
    groups = [part for part in NAMES if data.get(part)]
    require(groups, "EMPTY_BOOK")
    with TemporaryDirectory(dir=root) as tmp:
        stage = Path(tmp)
        for part in groups:
            work = folder(stage, part/WORK, True)
            originals = folder(work,"原稿",True)
            body, sheets = 0, []
            for n, name in enumerate(data[part],1):
                require(isinstance(name,str) and re.fullmatch(r"(原稿|附页)/[0-9]{3}\.(jpg|png|webp|bmp|tif)",name), "BOOK_FORMAT")
                path = ws.path(name)
                dest = f"{n:03}{path.suffix}"
                shutil.copyfile(check_path(path), originals/dest)
                if name.startswith("附页/"):
                    sheets.append(dest)
                else:
                    body += 1
                    records.append((path.name,part,f"{body:03}.jpg",dest))
            if sheets:
                (work/"附页.txt").write_text("\n".join(sheets),encoding="utf8")
        if ws.path("附页位置.txt").exists() and not (root/"日文合刊").exists():
            plan=json.loads(ws.path("附页位置.txt").read_text(encoding="utf8"))
            pages=image_names(ws.path("原稿"))
            files=iter(pages)
            out=folder(stage,"日文合刊",True)
            for i,ins in enumerate(schedule(plan,len(pages)),1):
                src=ws.path("附页/"+ins if ins else "原稿/"+next(files))
                shutil.copyfile(check_path(src),out/f"{i:03}{src.suffix}")
            out.rename(root/"日文合刊")
        binder=folder(root,"收尾",True)
        index="原页\t组名\t正文成图\t含附页文件名\n"+"\n".join("\t".join(r) for r in sorted(records))
        (stage/"合稿清单.txt").write_text(index,encoding="utf8")
        for part in groups:
            dest=root/part
            if dest.exists():  # Replanning is confined to this API split stage.
                archive=folder(root,"S/旧稿",True)
                from uuid import uuid4
                check_path(dest,True).rename(archive/(part+"-"+uuid4().hex))
            (stage/part).rename(dest)
        (stage/"合稿清单.txt").replace(binder/"合稿清单.txt")
        ws.out("对象.txt","\n".join(groups).encode("utf8"))
    return "已按给出的顺序整理 "+"、".join(groups)


def material(ws,key):
    """The binder has read access to the individual exports, never the reverse."""
    part, _, file = key.partition("/")
    require(part in NAMES and (not file or re.fullmatch(r"[0-9]{3}\.jpg",file)), "BOOK_FORMAT")
    src=folder(ws.root.parent, part/WORK/"交付/zh-cn")
    return check_path(src/file) if file else src


def bind(ws,data):
    """M chooses the final order, title and time of publication."""
    from package_book import package
    root=ws.root.parent
    names=data["pages"]
    dest=folder(root,WORK/"交付",True)
    with TemporaryDirectory(dir=dest) as tmp:
        stage=Path(tmp)
        out=folder(stage,"zh-cn",True)
        for i,key in enumerate(names):
            shutil.copyfile(material(ws,key),out/f"{i:03}.jpg")
        book,_=package(stage,data["title"],len(names),first=0)
        if (dest/"zh-cn").exists() or (dest/book.name).exists():
            from uuid import uuid4
            old=folder(ws.root,"旧稿/"+uuid4().hex,True)
            for p in (dest/"zh-cn",dest/book.name):
                if p.exists():check_path(p,p.is_dir()).rename(old/p.name)
        out.rename(dest/"zh-cn")
        book.rename(dest/book.name)
    for part in NAMES:
        if not (root/part).is_dir():continue
        work=folder(root,part/WORK)
        meta=work/"附页.txt"
        if not meta.exists():continue
        archive=folder(ws.root,"归档/"+part,True)
        for name in check_path(meta).read_text(encoding="utf-8-sig").splitlines():
            if not re.fullmatch(r"\d{3}\.jpg",name):continue
            src=folder(work,"原稿")/name
            if src.exists():check_path(src).rename(archive/name)
        if (work/"临时/资料附页").is_dir():
            folder(work,"临时/资料附页").rename(archive/"资料附页")
    return f"已按指定顺序合稿，共 {len(names)} 页。交付/{book.name}"
