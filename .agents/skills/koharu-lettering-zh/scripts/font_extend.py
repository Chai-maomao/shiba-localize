"""Model-directed additions to local lettering fonts. No automatic font substitution."""
import argparse
import hashlib
import io
import json
import math
import os
from pathlib import Path
import sys
import unicodedata
from contextlib import contextmanager
from uuid import uuid4

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def archive(path):
    return path.parent / ".补字" / path.name


def lineage(path, current):
    """Current first. Follow only committed, same-file additions, never an arbitrary same-name font."""
    history = []
    while current and current not in history:
        history.append(current)
        try:
            row = json.loads((archive(path) / (current + ".json")).read_text("utf8"))
            if row["file"] != path.name or row["after"] != current:
                break
            current = row["before"]
            if not isinstance(current, str) or len(current) != 64 or not all(c in "0123456789abcdef" for c in current):
                break
        except (OSError, ValueError, KeyError, TypeError):
            break
    return history


def managed(path, root):
    root = Path(root).resolve(strict=True)
    path = Path(path).absolute()
    real = path.resolve(strict=True)
    if (not real.is_relative_to(root) or path != real or not real.is_file()
            or real.suffix.lower() not in {".ttf", ".otf"} or
            any(p.startswith(".") or p in {"原版", "授权", "维护"} for p in real.relative_to(root).parts)
            or archive(real).resolve() != archive(real)):
        raise ValueError("请使用工作流本地字体目录中的工作字面，保留原版、系统字体和外部来源。")
    return real


@contextmanager
def writer(path):
    """Serialize two lettering workers extending the same face. The OS releases a crashed writer."""
    folder = archive(path)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "写入.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        yield folder


def replace(path, data):
    tmp = path.with_name("." + uuid4().hex + ".tmp")
    try:
        with tmp.open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def relevant(ch):
    code = ord(ch)
    return (not ch.isspace() and unicodedata.category(ch) not in ("Cc", "Cf", "Cs")
            and not (0xfe00 <= code <= 0xfe0f or 0xe0100 <= code <= 0xe01ef))


def bounds(commands):
    from fontTools.pens.boundsPen import ControlBoundsPen
    from fontTools.pens.recordingPen import replayRecording
    pen = ControlBoundsPen(None)
    replayRecording(commands, pen)
    return pen.bounds


def contours(font, ch):
    from fontTools.pens.recordingPen import DecomposingRecordingPen
    name = font.getBestCmap().get(ord(ch))
    if name is None or font.getGlyphID(name) == 0:
        return []
    glyphs = font.getGlyphSet()
    pen = DecomposingRecordingPen(glyphs)
    glyphs[name].draw(pen)
    parts, start = [], 0
    for i, (op, _) in enumerate(pen.value):
        if op in ("closePath", "endPath"):
            parts.append(pen.value[start:i+1])
            start = i + 1
    return parts


def describe(font, text, inspect):
    if not isinstance(text, str) or not isinstance(inspect, str) or len(inspect) > 24:
        raise ValueError("text 为待查文字，inspect 一次最多查看 24 个部件来源字。")
    cmap = font.getBestCmap()
    report = {"unitsPerEm": font["head"].unitsPerEm, "ascent": font["hhea"].ascent,
              "descent": font["hhea"].descent, "missing": "", "outlines": {}}
    for ch in dict.fromkeys(text + inspect):
        if not relevant(ch):
            continue
        name = cmap.get(ord(ch))
        if not name or not font.getGlyphID(name) or not contours(font, ch):
            report["missing"] += ch
        elif ch in inspect:
            report["outlines"][ch] = {"width": font["hmtx"][name][0],
                                      "boxes": [bounds(part) for part in contours(font, ch)]}
    return report


def draw(font, spec):
    from fontTools.pens.recordingPen import RecordingPen, replayRecording
    from fontTools.pens.transformPen import TransformPen
    from fontTools.svgLib.path import parse_path
    cmd = RecordingPen()
    if not isinstance(spec, dict) or set(spec) - {"parts", "path", "width"}:
        raise ValueError("每个补字填写 parts 或 path，可另填 width。")
    if "path" in spec:
        if isinstance(spec["path"], RecordingPen):
            spec["path"].replay(cmd)  # In-process copy of a previously prepared outline.
        elif isinstance(spec["path"], str) and len(spec["path"]) <= 60000:
            parse_path(spec["path"], cmd)
        else:
            raise ValueError("path 填本字面的矢量轮廓指令。")
    if not isinstance(spec.get("parts", []), list) or len(spec.get("parts", [])) > 64:
        raise ValueError("parts 填部件数组。")
    for part in spec.get("parts", []):
        ch = part["from"]
        src = contours(font, ch)
        indices = part.get("contours", list(range(len(src))))
        matrix = part.get("matrix", [1, 0, 0, 1, 0, 0])
        if (not src or not isinstance(indices, list) or not indices or len(indices) > len(src)
                or not all(type(i) is int and 0 <= i < len(src) for i in indices)):
            raise ValueError(f"请用 inspect 核对「{ch}」的轮廓编号。")
        if len(matrix) != 6 or not all(type(n) in (int, float) and math.isfinite(n) for n in matrix):
            raise ValueError("matrix 应为六个有限数值。")
        pen = TransformPen(cmd, matrix)
        for i in indices:
            replayRecording(src[i], pen)
    box = bounds(cmd.value)
    em = font["head"].unitsPerEm
    if (not box or box[0] >= box[2] or box[1] >= box[3] or
            any(not math.isfinite(n) or abs(n) > min(4*em, 32767) for n in box)):
        raise ValueError("新字轮廓为空或坐标异常，请调整部件。")
    return cmd, round(box[0]), round(box[3])


def add_mapping(font, code, name):
    from fontTools.ttLib.tables._c_m_a_p import CmapSubtable
    tables = font["cmap"].tables
    if code > 0xffff and not any(t.format == 12 and (t.platformID, t.platEncID) == (3, 10) for t in tables):
        table = CmapSubtable.newSubtable(12)
        table.platformID, table.platEncID, table.language = 3, 10, 0
        table.cmap = dict(font.getBestCmap())
        tables.append(table)
    for table in tables:
        if table.isUnicode() and (table.format == 12 or (table.format == 4 and code < 0xffff)):
            existing = table.cmap.get(code)
            if existing and font.getGlyphID(existing) and existing != font.getBestCmap().get(code):
                raise ValueError("这个字在其他字符映射表中已有字形，请先核对。")
            table.cmap[code] = name


def append_glyph(font, ch, spec):
    cmd, x, top_y = draw(font, spec)
    cmap = font.getBestCmap()
    ref = next((cmap[ord(k)] for k in "国口中一的" if ord(k) in cmap), None)
    em = font["head"].unitsPerEm
    width = spec.get("width", font["hmtx"][ref][0] if ref else em)
    if type(width) is not int or not 0 < width <= min(em * 4, 65535):
        raise ValueError("请核对字宽。")
    order = list(font.getGlyphOrder())
    name = ("uni%04X" if ord(ch) <= 65535 else "u%X") % ord(ch)
    if name in order:
        name += ".add" + str(len(order))
    if "glyf" in font:
        from fontTools.pens.ttGlyphPen import TTGlyphPen
        from fontTools.pens.cu2quPen import Cu2QuPen
        pen = TTGlyphPen(None)
        cmd.replay(Cu2QuPen(pen, max_err=em / 2000))
        glyph = pen.glyph()
        glyph.recalcBounds(font["glyf"])
        font["glyf"][name] = glyph
        x, top_y = glyph.xMin, glyph.yMax
        stats, head = font["maxp"], font["head"]
        stats.maxPoints = max(stats.maxPoints, len(glyph.coordinates))
        stats.maxContours = max(stats.maxContours, glyph.numberOfContours)
        head.xMin, head.xMax = min(head.xMin, x), max(head.xMax, glyph.xMax)
        head.yMin, head.yMax = min(head.yMin, glyph.yMin), max(head.yMax, top_y)
    elif "CFF " in font:
        from fontTools.pens.t2CharStringPen import T2CharStringPen
        cff = font["CFF "].cff
        top = cff.topDictIndex[0]
        if hasattr(top, "ROS"):
            cid = max(int(n[3:]) for n in order if n.startswith("cid")) + 1
            name = f"cid{cid:05d}"
            top.CIDCount = max(top.CIDCount, cid + 1)
            fd = top.FDSelect[font.getGlyphID(ref) if ref else 0]
            priv = top.FDArray[fd].Private
            top.FDSelect.append(fd)
        else:
            priv = top.Private
        pen = T2CharStringPen(width - priv.nominalWidthX, None)
        cmd.replay(pen)
        strings = top.CharStrings
        strings.charStrings[name] = len(order)
        strings.charStringsIndex.append(pen.getCharString(priv, cff.GlobalSubrs))
        top.charset = order + [name]
    else:
        raise ValueError("此字面没有可增补的静态轮廓。")
    font.setGlyphOrder(order + [name])
    font["hmtx"][name] = (width, x)
    font["hhea"].advanceWidthMax = max(font["hhea"].advanceWidthMax, width)
    if "vmtx" in font:
        advance = font["vmtx"][ref][0] if ref else em
        default_y = font["VORG"].defaultVertOriginY if "VORG" in font else font["hhea"].ascent
        font["vmtx"][name] = advance, default_y - top_y
    add_mapping(font, ord(ch), name)


def verify(source, updated, added):
    from fontTools.ttLib import TTFont
    from PIL import ImageFont
    with TTFont(io.BytesIO(source)) as old, TTFont(io.BytesIO(updated)) as new:
        n = len(old.getGlyphOrder())
        if (len(new.getGlyphOrder()) != n + len(added) or new.getGlyphOrder()[:n] != old.getGlyphOrder()
                or old.reader["name"] != new.reader["name"]):
            raise ValueError("原字族或字形顺序有变化。")
        for code, name in old.getBestCmap().items():
            if chr(code) not in added and new.getBestCmap().get(code) != name:
                raise ValueError("原字符映射有变化。")
        for t in ("hmtx", "vmtx"):
            if t in old and any(new[t][name] != old[t][name] for name in old.getGlyphOrder()):
                raise ValueError("原字宽或字距有变化。")
        if "glyf" in old:
            def shapes(f):
                raw, offsets = f.reader["glyf"], f["loca"].locations
                for i in range(n):
                    yield raw[offsets[i]:offsets[i+1]].rstrip(b"\0")
        else:
            def shapes(f):
                cs = f["CFF "].cff.topDictIndex[0].CharStrings
                for name in old.getGlyphOrder():
                    yield cs[name].bytecode
        if any(a != b for a, b in zip(shapes(old), shapes(new))):
            raise ValueError("原字形轮廓有变化。")
        face = ImageFont.truetype(io.BytesIO(updated), 80)
        for ch in added:
            if (not new.getBestCmap().get(ord(ch)) or new.getGlyphID(new.getBestCmap()[ord(ch)]) < n
                    or not face.getmask(ch).getbbox()):
                raise ValueError(f"新字「{ch}」未正确显示。")


def build(data, glyphs):
    from fontTools.ttLib import TTFont
    if not isinstance(glyphs, dict) or not 1 <= len(glyphs) <= 64:
        raise ValueError("glyphs 每次填 1 至 64 个要补的字。")
    with TTFont(io.BytesIO(data), recalcBBoxes=False, recalcTimestamp=False) as font:
        if "fvar" in font or font.flavor:
            raise ValueError("请使用静态 TTF 或 OTF 工作字面。")
        added = ""
        for ch, spec in glyphs.items():
            if not isinstance(ch, str) or len(ch) != 1 or not relevant(ch):
                raise ValueError("每个键填一个可见字符。")
            if contours(font, ch):
                continue
            append_glyph(font, ch, spec)
            added += ch
        if not added:
            return data, ""
        if "glyf" in font:
            # A source radical may have been unpacked during drawing. Retain the
            # exact original outlines, instructions and padding of all old glyphs.
            from fontTools.ttLib.tables._g_l_y_f import Glyph
            glyf, offsets = font["glyf"], font["loca"].locations
            raw = font.reader["glyf"]
            for i, name in enumerate(font.getGlyphOrder()[:-len(added)]):
                if not hasattr(glyf.glyphs[name], "data"):
                    glyf.glyphs[name] = Glyph(raw[offsets[i]:offsets[i + 1]])
        font["maxp"].numGlyphs = len(font.getGlyphOrder())
        buf = io.BytesIO()
        font.save(buf)
    updated = buf.getvalue()
    verify(data, updated, added)
    return updated, added


def operate(path, root, request, *, apply=False):
    from fontTools.ttLib import TTFont
    path = managed(path, root)
    if not apply:
        data = path.read_bytes()
        added = ""
        if request.get("glyphs"):
            data, added = build(data, request["glyphs"])
        with TTFont(io.BytesIO(data)) as font:
            info = describe(font, request.get("text", ""), request.get("inspect", ""))
            info.update(file=path.name, preview=added)
            return info
    with writer(path) as folder:
        data = path.read_bytes()
        updated, added = build(data, request.get("glyphs"))
        record = dict(file=path.name, before=digest(data), after=digest(updated), added=added)
        if not added:
            return record
        backup = folder / (record["before"] + ".bak")
        if not backup.exists():
            replace(backup, data)
        if digest(backup.read_bytes()) != record["before"] or path.read_bytes() != data:
            raise ValueError("字库内容已变，重新读取当前字面后再增补。")
        replace(folder / (record["after"] + ".json"),
                json.dumps(record, ensure_ascii=False, indent=2).encode("utf8"))
        replace(path, updated)
        return record


def workspace_call(ws, defaults, body, *, apply):
    """The agent supplies a face name and outlines, never a writable file path."""
    import desk_access as access
    import workspace_fonts
    from desk_review import ReviewError
    try:
        request = json.loads(body)
        name = request["font"]
        face = access.current_faces(ws, defaults).get(name)
        library = access.library()
        book = None
        if isinstance(face, str) and face == workspace_fonts.FONT.name:
            target = workspace_fonts.WORKSPACE / workspace_fonts.FONT
            book = ws.path("字体/" + face)
            if not workspace_fonts.verified(target, workspace_fonts.REVISED):
                raise ValueError("请核对沐瑶工作字面。")
        elif isinstance(face, access.Face) and face.index == 0:
            target = face.path
            if not target.is_relative_to(library):
                # A read-only directory can contain a duplicate of the managed font.
                # Only the identical registered copy is eligible for a local write.
                target = next((p for p in library.glob("*/*") if p.name == face.path.name
                               and p.is_file() and digest(access.solid(p).read_bytes()) == face.digest), None)
                if not target:
                    raise ValueError("当前来源只读，未匹配到本地工作副本。")
        else:
            raise ValueError("请选用本地字库中的静态工作字面，系统字体保持原样。")
        result = operate(target, library, request, apply=apply)
        if apply and book is not None:
            # Refresh only this book, and only when it used a known predecessor.
            with writer(target):
                raw = target.read_bytes()
                prior = digest(book.read_bytes())
                if prior != digest(raw) and prior in lineage(target, digest(raw)):
                    replace(book, raw)
                elif prior != digest(raw):
                    raise ValueError("共享字库已补好，本书另有手调字面，请主编核对后同步。")
        return json.dumps(result, ensure_ascii=False)
    except (KeyError, TypeError, ValueError, OSError, AttributeError, IndexError) as exc:
        raise ReviewError("请主编核对补字方案。" + str(exc)) from None


def main():
    import workspace_fonts
    parser = argparse.ArgumentParser(description="查缺字、看部件或增补工作字面。默认只试排。")
    parser.add_argument("font", type=Path, help="工作字库中的原文件，亦可用相对字库根目录的路径")
    parser.add_argument("--text", default="", help="检查待印文字")
    parser.add_argument("--inspect", default="", help="查看来源字的轮廓序号与边界")
    parser.add_argument("--plan", type=Path, help="模型制作的 JSON，顶层包含 glyphs")
    parser.add_argument("--apply", action="store_true", help="备份并原位覆盖该字面")
    opts = parser.parse_args()
    root = workspace_fonts.WORKSPACE / workspace_fonts.FONT.parents[2]
    try:
        req = json.loads(opts.plan.read_text("utf-8-sig")) if opts.plan else {}
        req.update(text=opts.text, inspect=opts.inspect)
        print(json.dumps(operate(root / opts.font, root, req, apply=opts.apply), ensure_ascii=False))
    except (ValueError, TypeError, KeyError, OSError, IndexError, AttributeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
