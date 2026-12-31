"""Read-only comparison of lossless full-page plates, masks and marked proof areas."""
import argparse
from collections import defaultdict
from functools import reduce
import json
from pathlib import Path
import sys

from PIL import Image, ImageChops


BINARY = [0] + [255] * 255


def require(ok, message):
    if not ok:
        raise ValueError(message)


def load(path):
    return Path(path).read_text(encoding="utf-8-sig")


def document(path):
    data = json.loads(load(path))
    rows = data["pages"] if isinstance(data, dict) else data
    require(isinstance(rows, list) and rows, f"缺少有序页面 {path}")
    return rows


def local(parent, name):
    require(isinstance(name, str) and name.strip(), "缺少图像路径")
    path = parent / name
    require(not path.drive.startswith("\\\\") and "://" not in name, "只接受本地图像")
    return path.resolve(strict=True)


def manifest(path, mask_dir=None):
    rows = document(path)
    result, ids = [], set()
    for n, page in enumerate(rows, 1):
        uid = page["pageId"]
        require(isinstance(uid, str) and uid.strip() and uid not in ids, f"第 {n} 页 ID 为空或重复")
        ids.add(uid)
        base = path.parent
        src, clean = (local(base, page[key]) for key in ("source", "final"))
        mask = None
        if mask_dir is not None:
            mask = local(base, page["mask"]) if "mask" in page else local(mask_dir, f"{n:03}.png")
        result.append((uid, src, clean, mask))
    return result


def image(path, kind):
    with Image.open(path) as im:
        require(getattr(im, "n_frames", 1) == 1, f"不支持多帧 {path}")
        if kind != "原稿":
            require(im.format == "PNG", f"{kind}须为无损 PNG，不能用印字 JPEG 或压缩预览 {path}")
        require(im.mode in ("RGB","RGBA","L","LA","1","P"), f"请先核对位深与色彩模式 {path}")
        if kind == "写回选区":
            require(im.mode in ("1", "L") and "transparency" not in im.info, f"写回选区须为灰度图 {path}")
            return im.convert("L").point(BINARY)
        return im.convert("RGBA")


def different(a, b):
    require(a.size == b.size, "原稿与清底或两版图像的尺寸不同")
    # Do not rely on RGBA.getbbox(), which may only check alpha.
    channels = ImageChops.difference(a, b).split()
    return reduce(ImageChops.lighter, channels).point(BINARY)


def count(mask):
    return mask.histogram()[255]


def diagnostic(n, title, mask):
    box = mask.getbbox()
    if box is None:
        return None
    x1, y1, x2, y2 = box
    first = mask.crop((0, y1, mask.width, y1+1)).getbbox()[0]
    return (f"第 {n} 页 {title} {count(mask)} 像素，首处 ({first},{y1})，"
            f"范围 [{x1},{y1},{x2-x1},{y2-y1}]")


def rect(page, box, length):
    require(type(page) is int and 1 <= page <= length, f"阅读页越界 {page}")
    require(isinstance(box, list) and len(box)==4 and all(type(i) is int for i in box),
            f"第 {page} 页应提供四个整数 [x,y,宽,高]")
    x, y, w, h = box
    require(x >= 0 and y >= 0 and w > 0 and h > 0, f"第 {page} 页选框为空或越界 {box}")
    return x, y, x+w, y+h


def area(size, boxes, n):
    covered = Image.new("L", size, 0)
    for r in boxes:
        require(r[2] <= size[0] and r[3] <= size[1], f"第 {n} 页选框越过右边或下边 {r}")
        covered.paste(255, r)
    return covered


def samples(paths, current, old):
    areas, seen = defaultdict(list), set()
    for path in paths:
        rows = json.loads(load(path))["items"]
        require(isinstance(rows, list) and rows, f"没有局部校样 {path}")
        for row in rows:
            n, name = row["page"], row["id"]
            r = rect(n, row["box"], len(current))
            require(isinstance(name, str) and name.strip() and (path, name) not in seen,
                    f"校样 ID 为空或重复 {name}")
            seen.add((path, name))
            for k, expected in (("source", current[n-1][1]), ("clean", current[n-1][2]),
                                ("beforeClean", old[n-1][2])):
                actual = local(path.parent, row[k])
                require(actual == expected or actual.read_bytes() == expected.read_bytes(),
                        f"第 {n} 页校样 {name} 的 {k} 并非指定版本")
            areas[n].append(r)
    return areas


def letter_state(page, uid, size):
    require(page["id"] == uid and (page["size"]["width"], page["size"]["height"]) == size,
            "印字快照与清底的页 ID 或尺寸不符")
    result, seen = [], set()

    def walk(nodes, parents=()):
        require(isinstance(nodes, list), "图层列表无效")
        order = tuple((node["id"], node["kind"]) for node in nodes)
        for node in nodes:
            key = node["id"]
            require(key and key not in seen, f"印字快照图层 ID 重复 {key}")
            seen.add(key)
            if node["kind"] == "text":
                result.append((parents, order, node))
            sub = node.get("children") or []
            if sub:
                attr = {k:v for k,v in node.items() if k!="children"}
                walk(sub, parents + ((order, attr),))

    walk(page["layers"])
    return result


def inspect(path, *, mask_dir=None, before=None, proofs=(), protect=(), text=None):
    current = manifest(path, mask_dir or path.parent / "选区")
    old = manifest(before) if before else []
    require(not (proofs or text) or old, "核对校样覆盖或锁定文字时须提供 --before")
    if old:
        require([p[0] for p in current] == [p[0] for p in old], "前后两版页数、页序或 ID 不同")
    if text:
        prev, after = map(document, text)
        require(len(prev)==len(after)==len(current), "印字快照页数不同")
    covered = samples(proofs, current, old)
    guards = defaultdict(list)
    for arg in protect:
        values = [int(v) for v in arg.split(",")]
        require(len(values)==5, "保护区域应写成 页,x,y,宽,高")
        n = values[0]
        guards[n].append(rect(n, values[1:], len(current)))
    errors, changed = [], {}
    outside = protected = missing = letters = 0
    for n,(uid,src,plate,mask) in enumerate(current,1):
        original, clean, write = image(src,"原稿"), image(plate,"清底"), image(mask,"写回选区")
        require(original.size == clean.size == write.size, f"第 {n} 页原稿、清底或选区大小不同")
        diff = different(original,clean)
        edge = ImageChops.subtract(diff,write)
        outside += count(edge)
        errors.append(diagnostic(n,"写回选区外有变化",edge))
        if write.getextrema()[0] == 255:
            errors.append(f"第 {n} 页选区覆盖全页，无法核对边界")
        if guards[n]:
            damaged = ImageChops.multiply(diff,area(clean.size,guards[n],n))
            protected += count(damaged)
            errors.append(diagnostic(n,"保护区与原稿不同",damaged))
        if old:
            _, previous_src, previous_plate, _ = old[n-1]
            if src != previous_src and src.read_bytes() != previous_src.read_bytes():
                other = image(previous_src,"原稿")
                require(not different(original,other).getbbox(), f"第 {n} 页前后原稿不同")
            delta = different(clean,image(previous_plate,"旧清底"))
            if delta.getbbox():
                changed[n] = count(delta)
            if proofs:
                gap = ImageChops.subtract(delta,area(clean.size,covered[n],n))
                missing += count(gap)
                errors.append(diagnostic(n,"清底变化未进校样",gap))
        if text:
            letters_before = letter_state(prev[n-1],uid,clean.size)
            letters_after = letter_state(after[n-1],uid,clean.size)
            letters += len(letters_after)
            if letters_before != letters_after:
                errors.append(f"第 {n} 页文字、蒙版、父组或层次有变化")
    return dict(pages=len(current), changed=changed, outside=outside, protected=protected,
                missing=missing, letters=letters, boxes=sum(map(len,covered.values())),
                errors=[s for s in errors if s])

def main(argv=None):
    parser = argparse.ArgumentParser(description="只读核对无损清底，不修改原稿、选区、工程或校样")
    parser.add_argument("manifest", type=Path, help="关字清底的清单，含 pageId、source、final")
    parser.add_argument("--mask-dir", type=Path, help="最终写回灰度图目录，默认清单同级选区")
    parser.add_argument("--before", type=Path, help="上一版无损清底清单")
    parser.add_argument("--samples", type=Path, action="append", default=[],
                        help="要求两版全部清底变化落在指定局部图例中，可重复")
    parser.add_argument("--protect", action="append", default=[], metavar="N,X,Y,W,H",
                        help="指定必须与原稿逐像素一致的区域，可重复")
    parser.add_argument("--text", type=Path, nargs=2, metavar=("OLD","NEW"),
                        help="只改清底时提供前后两份印字回读，锁定文字、子蒙版与父组")
    a = parser.parse_args(argv)
    try:
        report = inspect(a.manifest, mask_dir=a.mask_dir, before=a.before, proofs=a.samples,
                         protect=a.protect, text=a.text)
    except (KeyError, OSError, TypeError, ValueError, AttributeError, IndexError) as exc:
        print(f"无法完成清底核对。{exc}", file=sys.stderr)
        return 2
    print(f"{report['pages']} 页，选区外变化 {report['outside']} 像素")
    if a.before:
        changes = report["changed"]
        pages = "、".join(map(str,changes)) or "无"
        print(f"两版清底变化 {len(changes)} 页，共 {sum(changes.values())} 像素。页码 {pages}")
    if a.samples:
        print(f"{report['boxes']} 处图例，未覆盖 {report['missing']} 个变化像素")
    if a.protect:
        print(f"{len(a.protect)} 个保护区，变化 {report['protected']} 像素")
    if a.text:
        print(f"已比对 {report['letters']} 个新版文字层及其附属蒙版、层次和父组")
    for line in report["errors"]:
        print(line, file=sys.stderr)
    print("仍须关字看原画是否错接、断线或残字，开字看实际遮挡。")
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
