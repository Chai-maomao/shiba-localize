"""Local book assembly. A designer supplies only a fixed, validated placement plan."""
from io import BytesIO
import json
import hashlib
import os
import time
from pathlib import Path
import re

from tempfile import TemporaryDirectory
from zipfile import ZipFile

from PIL import Image

from cast_flow import acceptance, check_path, require, Fault, clone, digest, save

IMAGE = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
LIMIT = 256 * 1024 * 1024


def natural(name):
    return [(1, int(x)) if x.isdecimal() else (0, x.casefold()) for x in re.split(r"(\d+)", name)]


def visible(name):
    return all(part and not part.startswith(".") and part != "__MACOSX"
               for part in name.replace("\\", "/").split("/"))


def image_names(folder):
    """An Explorer thumbnail cache or desktop.ini is not a numbered page."""
    return sorted(p.name for p in check_path(folder, True).iterdir() if p.suffix.lower() in IMAGE)


def pages_in(folder):
    for entry in sorted(folder.iterdir(), key=lambda p: (natural(p.name), p.name)):
        if not visible(entry.name):
            continue
        if entry.is_dir():
            yield from pages_in(check_path(entry, True))
        elif entry.suffix.lower() in IMAGE:
            yield check_path(entry)


def originals(path, width):
    """Yield one local page at a time. Never extract archive filenames."""
    if path.is_dir():
        for file in pages_in(check_path(path, True)):
            yield file
        return
    check_path(path)
    ext = path.suffix.lower()
    if ext in IMAGE:
        yield path
    elif ext in (".zip", ".cbz"):
        with ZipFile(path) as book:
            files = [f for f in book.infolist() if not f.is_dir() and visible(f.filename)
                     and Path(f.filename).suffix.lower() in IMAGE]
            for f in sorted(files, key=lambda f: (natural(f.filename), f.filename)):
                require(f.file_size <= LIMIT and not f.flag_bits & 1, "BOOK_FORMAT")
                yield book.read(f)
    elif ext == ".pdf":
        import pymupdf
        with pymupdf.open(path) as book:
            require(not book.needs_pass, "BOOK_FORMAT")
            for page in book:
                scale = min(width / page.rect.width, 10000 / page.rect.height)
                yield page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False).tobytes("png")
    else:
        raise Fault("BOOK_FORMAT")


def image_copy(item, dest, number):
    if isinstance(item, Path):
        require(check_path(item).stat().st_size <= LIMIT, "BOOK_FORMAT")
        item = item.read_bytes()
    with Image.open(BytesIO(item)) as image:
        ext = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp", "TIFF": "tif", "BMP": "bmp"}.get(image.format)
        require(ext and getattr(image, "n_frames", 1) == 1, "BOOK_FORMAT")
        image.load()
    (dest / f"{number:03}.{ext}").write_bytes(item)


def schedule(placement, count):
    slots={}
    for kind in ("notice","people","relations"):
        if kind=="notice" and not placement.get(kind):
            continue
        anchor=placement["anchors"][kind]
        index=count if anchor=="end" else anchor
        require(0<=index<=count,"INSERT_PLAN")
        slots.setdefault(index,[]).extend(placement[kind])
    for index in range(count+1):
        if index:
            yield None
        yield from slots.get(index,[])


def assemble(dest, original, work, placement):
    dest.mkdir()
    # The only input is the immutable normalized folder. Never pass it to the designer.
    source=list(original)
    extra=sum(len(placement.get(kind,())) for kind in ("notice","people","relations"))
    require(source and len(source)+extra<=999,"BOOK_LENGTH")
    pages=iter(source)
    for n,name in enumerate(schedule(placement,len(source)),1):
        image_copy(check_path(work/"pages"/name) if name else next(pages),dest,n)
    return len(source),n


def read_order(work, data, lang):
    from cast_pages import plan, order
    manifest = json.loads(check_path(work / "pages/manifest.json").read_text(encoding="utf8"))
    _, sheets = plan(work, data, lang,manifest.get("limits"))
    result = manifest["placement"]
    require(result == order(sheets,data["anchors"]), "INSERT_PLAN")
    return result


def publish(tmp, target):
    for delay in (0, .15, .4, .9):
        if delay:
            time.sleep(delay)
        require(not target.exists() and not target.is_symlink(), "BOOK_EXISTS")
        try:
            tmp.rename(target)
            return
        except OSError as error:
            if getattr(error, "winerror", None) not in (5, 32, 33):
                raise
    raise Fault("BOOK_BUSY")


def japanese(job, root, work, data):
    placement = read_order(work, data, "ja")
    src = check_path(check_path(job / "A",True) / "原稿", True)
    with TemporaryDirectory(dir=root) as tmp:
        out = Path(tmp) / "ja"
        try:
            count, _ = assemble(out, originals(src, data["size"][0]), work, placement)
        except Fault:
            raise
        except Exception:
            raise Fault("BOOK_FORMAT") from None
        album = root / "日文合刊"
        if album.exists():
            # A previous attempt can have published JA before the C copy was interrupted.
            # Reuse that publication in place, never overwrite a different edition.
            names = sorted(p.name for p in out.iterdir())
            require(sorted(p.name for p in check_path(album, True).iterdir()) == names and
                    digest(album, names) == digest(out, names), "BOOK_EXISTS")
        else:
            publish(out, album)
        return count


def handoff(job, root, designer, editor, data, state):
    """Only a sequence of verified page images crosses into C."""
    order = read_order(designer, data, "ja")
    count = japanese(job, root, designer, data)
    album = check_path(root / "日文合刊", True)
    names = sorted(p.name for p in album.iterdir())
    sequence=list(schedule(order,count))
    require(len(names) == len(sequence), "INSERT_CHANGED")
    require(all(Path(n).stem == f"{i:03}" and Path(n).suffix in IMAGE
                for i, n in enumerate(names,1)), "INSERT_CHANGED")
    dest = editor / "原稿"
    clone(album, dest, names)
    fingerprint = digest(album, names)
    require(digest(dest, names) == fingerprint, "INSERT_CHANGED")
    inserted = [n for n, original in zip(names, sequence) if original]
    hashes = [hashlib.sha256(check_path(designer / "pages" / n).read_bytes()).hexdigest()
              for n in sequence if n]
    require([hashlib.sha256((dest / n).read_bytes()).hexdigest() for n in inserted] == hashes, "INSERT_CHANGED")
    state.update(body_count=count, insert_hashes=hashes,
                 handoff=dict(album=fingerprint, inserted=inserted))


def verify_clean(folder, state):
    if state.get("study_sheets"):
        temp = check_path(folder.parent / "临时", True)
        require(not os.path.lexists(temp / "资料附页"), "INSERT_REMAINS")
    names = sorted(p.name for p in check_path(folder, True).iterdir())
    require(len(names) == state["body_count"] and digest(folder, names) == state["body_digest"], "INSERT_REMAINS")


def remove_sheets(job, editor, state):
    folder = check_path(editor / "原稿", True)
    if state.get("stripped"):
        verify_clean(folder,state)
        return
    sheet = state["handoff"]
    if state.get("study_sheets"):
        from desk_sheets import cleanup_manifest, prune_private
        acceptance(editor)
        if not state.get("pruning"):
            state["study_files"] = cleanup_manifest(editor, state)
        verify_body(editor, state)
    if not state.get("pruning"):
        names = sorted(p.name for p in folder.iterdir())
        require(digest(folder, names) == sheet["album"], "INSERT_CHANGED")
        body = [n for n in names if n not in sheet["inserted"]]
        require(len(body) == state["body_count"], "INSERT_CHANGED")
        state.update(pruning=True, body_digest=digest(folder,body))
        save(job,state)
    if state.get("study_sheets"):
        prune_private(editor, state)
    # Use the stored positions only after verifying the exact contents. Never renumber
    # an in-use C project here. Delivery numbering is verified separately on zh-cn.
    for name, expected in zip(sheet["inserted"],state["insert_hashes"],strict=True):
        require(re.fullmatch(r"[0-9]{3}\.jpg", name), "INSERT_CHANGED")
        p=folder/name
        if p.exists() or p.is_symlink():
            require(hashlib.sha256(check_path(p).read_bytes()).hexdigest()==expected, "INSERT_CHANGED")
            p.unlink()
    verify_clean(folder,state)
    state.update(stripped=True)
    save(job,state)


def verify_body(work, state, *, approved_title=None):
    """Check the approved pages. Only an explicit title can fill in a missing ZIP."""
    from package_book import inventory, package, package_name
    entry = check_path(work / "交付", True)
    require(not (work / "pages").exists(), "INSERT_REMAINS")
    expected = state["body_count"]
    titles = [p for p in entry.iterdir() if p.name.endswith("[中国翻訳].zip")]
    try:
        files = inventory(entry, expected)
        excluded = set(state.get("insert_hashes", [])) | set(state.get("study_files", {}).values())
        for f in files:
            raw = hashlib.sha256(check_path(f).read_bytes()).digest()
            require(raw.hex() not in excluded, "INSERT_REMAINS")
        if not titles and approved_title is not None:
            package(entry, approved_title, expected)
            return
        if not titles:
            raise ValueError("缺少阅读包。原题已核定时在 finish 后加 --title '日文原题' 即可补建。")
        if len(titles) != 1:
            raise ValueError("交付目录有多个阅读包，请将非本版文件另行归档。")
        name = check_path(titles[0]).name
        if approved_title is not None and package_name(approved_title) != name:
            raise ValueError("已有阅读包与指定书名不同，请先核对版本。")
        package(entry, name.removesuffix("[中国翻訳].zip"), expected, verify_only=True)
    except Fault:
        raise
    except Exception as exc:
        # cast_flow only reports the status code. The native editor can show a
        # local, actionable diagnostic without relaying book details to dispatch.
        raise Fault("BODY_EXPORT") from exc
