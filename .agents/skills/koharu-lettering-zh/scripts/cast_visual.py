"""Optional, read-only proof of a Codex C page. No session, ledger or model calls."""
from pathlib import Path
import argparse
import json
import os
import re
import sys

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(HERE))

from PIL import Image
from cast_chat import workspace
from cast_flow import Fault, check_path, load, require
from cast_insert import IMAGE, image_names
from output_stage import output_directory


def local(work, value, *, optional=False):
    """Allow only ordinary files under this workspace. Never follow a project link."""
    path = work / value
    require(path.is_relative_to(work) and path != work, "请指定本书目录内的文件。")
    parts = path.relative_to(work).parts
    require(all(p not in (".", "..") and ":" not in p for p in parts), "文件路径越出本书目录。")
    current = work
    for part in parts:
        current = current / part
        if optional and not os.path.lexists(current):
            return None
        check_path(current, current != path)
    return path


def body_page(work, page):
    require(len(work.parents) >= 4 and work.name == "汉化工作区", "请在派工票中的汉化工作区执行。")
    job = work.parents[3]
    if work.parents[2].name in ("对象一", "对象二"):
        # Local numbering only. Neither editor needs the binding index.
        meta = work / "附页.txt"
        sheets = set(re.findall(r"(?<!\d)\d{3}\.jpg", check_path(meta).read_text(encoding="utf-8-sig"))) if meta.is_file() else set()
        original = work / "原稿"
        names = [n for n in image_names(original) if n not in sheets]
        require(1 <= page <= len(names), "请使用本稿正文编号。")
        return check_path(original / names[page-1])
    state = load(job)
    require(workspace(job, state) == work, "WORKSPACE")
    original = work / "原稿"
    sheets = set(state.get("handoff", {}).get("inserted", []))
    names = [n for n in image_names(original) if n not in sheets]
    # A stripped album keeps its original numbers. A gap at an insert is intentional.
    count = state.get("body_count", len(names))
    require(len(names) == count and 1 <= page <= count, "请核对正文页号和原稿页数。")
    for n, name in enumerate(sorted(names + list(sheets)), 1):
        require(Path(name).stem == f"{n:03}", "原稿编号不连续，请核对本书页序。")
    return check_path(original / names[page - 1])


def open_image(path, size=None, *, mask=False):
    require(path.suffix.lower() in IMAGE and path.stat().st_size <= 256 * 1024**2, "请使用单页图片。")
    with Image.open(path) as image:
        require(image.width * image.height <= 85_000_000 and getattr(image, "n_frames", 1) == 1, "需要单页图。")
        require(size is None or image.size == size, f"{path.name} 尺寸与原稿不同，不能直接做逐像素对照。")
        if mask:
            require(image.mode in ("L", "1") and image.format == "PNG", "实际写回蒙版用同尺寸的灰度 PNG，白色代表写回。")
        return image.convert("L" if mask else "RGB")


class Page:
    """The native renderer only needs an image, never the desktop writer."""
    def __init__(self, work, source, original):
        self.root = work
        self.key = source.relative_to(work).as_posix()
        self.original = original

    def image(self, key):
        require(key == self.key, "测量页与原稿不一致。")
        return self.original


def read_plan(path, page, key):
    require(path.suffix.lower() == ".json" and path.stat().st_size <= 16 * 1024**2, "请用 JSON 排版方案。")
    data = json.loads(path.read_text("utf-8-sig"))
    require(isinstance(data, dict) and {"layers", "erase", "protect", "directions"} & data.keys(),
            "此工程格式未接入测量，可只对照图片。")
    number = data.get("page", page)
    require(type(number) is int and number == page, "排版方案标注的正文页号不符。")
    source = data.get("source", key)
    require(isinstance(source, str) and Path(source) == Path(key), "方案中的 source 与本页原稿不符。")
    return dict(page=page, erase=data.get("erase", []), layers=data.get("layers", []),
                protect=data.get("protect", []), directions=data.get("directions", []))


def plate_record(work, name, page, original):
    """Read just one check_plates entry. Never load other pages or guess the insert order."""
    from check_plates import document
    from PIL import ImageChops
    path = local(work, name)
    require(path.stat().st_size <= 16 * 1024**2, "清底清单过大。")
    rows = document(path)
    require(page <= len(rows), "清底清单缺少该页。")
    record = rows[page - 1]
    require(isinstance(record, dict) and {"source","final"} <= record.keys(), "请核对清底清单的 source 和 final。")
    def field(key, default=None):
        value = record.get(key, default)
        require(isinstance(value, str) and value.strip(), "缺少本地清底文件名。")
        target = Path(os.path.normpath(path.parent / value))
        return local(work, target, optional=key not in record)
    before = open_image(field("source"), original.size)
    require(not ImageChops.difference(before, original).getbbox(), "清底清单的原稿与本页不同，请核对页序或版本。")
    return field("final"), field("mask", f"选区/{page:03}.png")


def edge_hints(original, clean, mask, report):
    if clean is None or mask is None or not mask.getbbox():
        report["notes"].append("边缘筛查需要清底和有效选区，已跳过。")
        return
    try:
        from check_edges import candidates
        rows = candidates(original.convert("RGBA"), clean.convert("RGBA"), mask)
        for row in sorted(rows, key=lambda r: -r["score"])[:24]:
            report["hints"].append(dict(code="fragment", box=row["box"],
                                        what=f"选区边缘有{row['color']}色小片，核对残字或保留线条"))
    except ImportError:
        report["notes"].append("本机缺少边缘筛查组件，仍可看差分和清底。")


def analyse(book, cfg, clean, final, actual, report):
    # Lazy load only the existing local typesetting code, not the workspace harness.
    import specimen_fonts
    import local_letter
    import desk_geometry
    import fit_hint
    import ink_flow
    import plate_guard

    fonts = {}
    if cfg["layers"] or cfg["directions"]:
        faces, _ = specimen_fonts.catalog(book.root)
        fonts = {trial.name: trial.face for trial in faces}
        for trial in faces:
            for alias in trial.aliases:
                fonts.setdefault(alias, trial.face)
    if cfg["directions"]:
        opts = {k: cfg[k] for k in ("page", "protect", "directions")}
        report["axes"] = json.loads(ink_flow.preview(book, book.key, opts, fonts))["directions"]
    result = local_letter.render(book, book.key, cfg, fonts, probe=True)
    plan, tiles, layers = result["plan"], result["tiles"], result["cfg"]
    mask = actual if actual is not None else result["mask"]
    orig = book.original
    report["metrics"] = result["metrics"]
    report["directions"] = list(result["directions"].values())
    report["measurements"] = [ink_flow.line(obs) for obs in report.get("axes", [])] + result["flow"]
    report["selection"] = plan.stats if plan else []
    evidence = desk_geometry.inspect(orig, clean, final, layers, tiles, selection=mask,
                                     directions=result["directions"])
    report["ink"] = evidence["ink"]
    extra = list(result["alerts"])
    if clean is not None:
        more, _ = plate_guard.check_plate(orig, clean, layers, tiles, mask, result["locked"])
        extra.extend(more)
        if plan and actual is None:
            extra.extend(plan.visible_alerts(orig, clean))
    else:
        report["measurements"].extend(fit_hint.preflight(orig, mask, layers, tiles))
    report["hints"] = plate_guard.combine(extra, evidence["alerts"], orig.size)
    return mask, result["locked"]


def inspect(work, args):
    import desk_geometry
    import visual_proof
    from desk_review import ReviewError
    page = args.page
    source = body_page(work, page)
    original = open_image(source)
    book = Page(work, source, original)
    tag = f"{page:03}"
    crop = desk_geometry.rectangle(args.box, *original.size) if args.box else (0, 0, *original.size)
    report = dict(page=page, source=book.key, size=list(original.size), box=desk_geometry.bounds(crop),
                  hints=[], errors=[], notes=[], metrics=[], ink=[], measurements=[])
    def optional(value, default):
        if not value and not default:
            return None
        return local(work, value or default, optional=not value)

    if args.plates:
        require(not (args.clean or args.mask), "清底清单已含路径，无需另填 --clean 或 --mask。")
        clean_path, mask_path = plate_record(work, args.plates, page, original)
    else:
        clean_path = optional(args.clean, f"工程/{tag}-clean.png")
        mask_path = optional(args.mask, None)
    final_path = optional(args.final, f"交付/zh-cn/{tag}.jpg")
    plan_path = None if args.images_only else optional(args.plan, f"工程/{tag}.json")
    clean = open_image(clean_path, original.size) if clean_path else None
    final = open_image(final_path, original.size) if final_path else None
    actual = open_image(mask_path, original.size, mask=True) if mask_path else None
    mask, locked = actual, None
    report["inputs"] = {name: path.relative_to(work).as_posix()
                        for name, path in (("clean", clean_path), ("final", final_path),
                                           ("mask", mask_path), ("plan", plan_path)) if path}
    if clean is None:
        report["notes"].append("未提供关字清底，跳过清底差分。")
    elif clean_path.suffix.lower() not in {".png", ".bmp", ".tif", ".tiff"}:
        report["notes"].append("清底可能有压缩噪点，请用无损清底核对像素变化。")
    if final is None:
        report["notes"].append("未提供实际成图，未检查印字后的遮挡。")
    if plan_path:
        try:
            cfg = read_plan(plan_path, page, book.key)
            mask, locked = analyse(book, cfg, clean, final, actual, report)
        except (Fault, ReviewError, OSError, ValueError, TypeError, ImportError, KeyError, IndexError) as e:
            # An unrelated project format must not prevent image-only proofing.
            target = report["errors"] if args.plan or isinstance(e, ReviewError) else report["notes"]
            target.append("排版方案未完成测量。" + str(e))
    else:
        report["notes"].append("仅看图片，未按图层测量。")
    report["mask"] = "actual" if actual is not None else "planned" if mask is not None and mask.getbbox() else None
    if args.edges:
        edge_hints(original, clean, mask, report)
    if args.box:
        x, y, r, b = crop
        def inside(item):
            left, top, width, height = item["box"]
            return left < r and top < b and left + width > x and top + height > y
        report["hints"] = [item for item in report["hints"] if inside(item)]
    if args.measure:
        return report
    temp = work / "临时"
    temp.mkdir(exist_ok=True)
    check_path(temp, True)
    out = output_directory(temp, f"复看-{tag}-")
    visual_proof.export(out, report, crop, original, clean, final, mask, locked)
    return report


def cli(argv=None):
    parser = argparse.ArgumentParser(description="在本书目录按正文页号复看。只在临时目录生成独立报告，不清底、不改工程、不提交。")
    parser.add_argument("page", metavar="页号", type=int, help="正文交付页号，从 1 开始，自动跳过资料附页")
    parser.add_argument("--box", nargs=4, type=int, metavar=("X", "Y", "W", "H"), help="只导出局部，坐标仍用原图像素")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--plan", help="排版方案 JSON，默认尝试 工程/001.json")
    group.add_argument("--images-only", action="store_true", help="跳过排版方案，适合自定义工程")
    parser.add_argument("--clean", help="关字清底，默认 工程/001-clean.png")
    parser.add_argument("--final", help="实际印字，默认 交付/zh-cn/001.jpg")
    parser.add_argument("--mask", help="实际写回蒙版，灰度 PNG，白色代表写回")
    parser.add_argument("--plates", help="从 check_plates 清单读取本页清底和写回蒙版")
    parser.add_argument("--edges", action="store_true", help="按需查选区边缘的可疑残笔")
    parser.add_argument("--measure", action="store_true", help="只测量和列出版面提示，不生成图或报告文件")
    parser.add_argument("--json", action="store_true", help="输出结构化结果，hints 仅供参考")
    args = parser.parse_args(argv)
    from desk_review import ReviewError
    try:
        report = inspect(Path.cwd(), args)
    except (Fault, ReviewError, OSError, ValueError, TypeError, KeyError, ImportError, Image.DecompressionBombError) as e:
        report = dict(page=args.page, errors=[str(e) or "请核对页号和输入文件。"], hints=[])
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        for message in report["errors"]:
            print("请主编核对", message)
        if "source" in report:
            print(f"正文 {args.page:03}  ·  {report['source']}  ·  原图区域 {report['box']}")
            for item in (report["notes"] + report["metrics"] + report["measurements"])[:12]:
                print(item)
            print(f"可选复看 {len(report['hints'])} 处，请以画面为准。")
            for item in report["hints"][:8]:
                print(item["box"], item["what"])
        if "viewer" in report:
            print("对照", report["viewer"])
            print("局部图", " / ".join(report["previewOrder"]), report["preview"])
            print("数据", report["report"])
    return 2 if report["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(cli())
