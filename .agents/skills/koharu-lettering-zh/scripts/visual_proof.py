"""Local, same-scale views for C. All input images remain untouched."""
from pathlib import Path
import json

import numpy as np
from PIL import Image, ImageChops, ImageOps


def differences(a, b, mode):
    """Compute in signed RGB strips, not uint8. Neutral in the inverse blend is 128."""
    if a.size != b.size:
        raise ValueError("需要同尺寸的原稿和清底。")
    out = Image.new("RGB", a.size)
    for top in range(0, a.height, 256):
        part = (0, top, a.width, min(top + 256, a.height))
        d = np.asarray(b.crop(part), dtype=np.int16) - np.asarray(a.crop(part), dtype=np.int16)
        if mode == "blend":
            # 50% inverted original + 50% clean, rounded half up
            view = (256 + d) // 2
        elif mode == "abs":
            view = np.minimum(np.abs(d) * 4, 255)
        elif mode == "sign":
            lum = d.astype(np.int32) @ np.array([299, 587, 114], dtype=np.int32)
            amount = np.minimum((np.abs(lum) * 4 + 500) // 1000, 255)
            view = np.zeros_like(d)
            view[..., 0] = np.where(lum > 0, amount, 0)
            view[..., 2] = np.where(lum < 0, amount, 0)
        else:
            raise ValueError("未知的对照方式。")
        out.paste(Image.fromarray(view.astype("uint8")), part[:2])
    return out


def selection_overlay(original, mask, locked):
    base = original
    for region, color in ((mask, "#009a78"), (locked, "#fb7835")):
        if region is not None:
            alpha = region.point(lambda v: (v * 130 + 127) // 255)
            base = Image.composite(Image.new("RGB", original.size, color), base, alpha)
    return base


def stats(a, b, mask, locked):
    diff = ImageChops.difference(a, b)
    r, g, blue = diff.split()
    changed = ImageChops.lighter(ImageChops.lighter(r, g), blue)
    count = lambda channel: a.width * a.height - channel.histogram()[0]
    data = {"changed": count(changed)}
    for name, region in (("outside", mask), ("protected", locked)):
        if region is None:
            continue
        alpha = region.point(lambda v: 0 if v else 255) if name == "outside" else region
        diff_region = ImageChops.multiply(changed, alpha)
        data[name] = count(diff_region)
        if data[name]:
            data[name + "Rect"] = diff_region.getbbox()
    return data


def preview(images):
    # This contact sheet is for a quick view_image call. The HTML keeps every pixel.
    frames = []
    for img in images:
        sample = img.copy()
        sample.thumbnail((780, 1160), Image.Resampling.LANCZOS)
        frames.append(sample)
    w, h = frames[0].size
    out = Image.new("RGB", (len(frames) * (w + 5) - 5, h), "#344453")
    for index, frame in enumerate(frames):
        out.paste(frame, (index * (w + 5), 0))
    return out


def export(folder, report, rect, original, clean, final, mask, locked):
    def cut(im):
        if im is None or rect == (0, 0, *im.size):
            return im
        return im.crop(rect)

    a, b, f, mask, locked = map(cut, (original, clean, final, mask, locked))
    views = []
    def save(key, label, img):
        img.save(folder / (key + ".png"))
        views.append(dict(key=key, label=label))

    save("original", "原稿", a)
    if b is not None:
        save("clean", "关字清底", b)
    if f is not None:
        save("final", "实际印字", f)
    report["previewOrder"] = [v["label"] for v in views]
    preview([im for im in (a, b, f) if im is not None]).save(folder / "preview.png")
    if b is not None:
        report["change"] = stats(a, b, mask if report["mask"] else None, locked)
        for code, label in (("outside", "实际写回区" if report["mask"] == "actual" else "计划选区"),
                            ("protected", "保护区")):
            rectangle = report["change"].get(code + "Rect")
            if rectangle:
                x, y, r, bottom = rectangle
                at = "外" if code == "outside" else "内"
                report["hints"].append(dict(code=code, box=[rect[0]+x, rect[1]+y, r-x, bottom-y],
                    what=f"{label}{at}存在清底差异，核对底图、导出格式和局部改动"))
        save("blend", "反色叠加", differences(a, b, "blend"))
        save("abs", "绝对差 ×4", differences(a, b, "abs"))
        save("sign", "亮暗变化", differences(a, b, "sign"))
        gray = ImageOps.grayscale(b)
        save("paper", "浅底增强", gray.point(lambda x: max(0, 255 - (255 - x) * 5)))
        save("dark", "深底增强", gray.point(lambda x: min(255, x * 5)))
    if (mask is not None and (report["mask"] == "actual" or mask.getbbox())) or (locked is not None and locked.getbbox()):
        label = "实际写回" if report["mask"] == "actual" else "计划选区"
        save("mask", label, selection_overlay(a, mask, locked))
    report.update(views=views, viewer=str(folder / "复看.html"),
                  preview=str(folder / "preview.png"), report=str(folder / "结果.json"))
    payload = json.dumps(report, ensure_ascii=False, indent=1, allow_nan=False)
    (folder / "结果.json").write_text(payload, encoding="utf-8")
    # JSON is data only. Escape '<' so that a path or note cannot close the data script.
    template = Path(__file__).with_name("visual_proof.html").read_text(encoding="utf-8")
    (folder / "复看.html").write_text(template.replace("__REPORT__", payload.replace("<", "\\u003c")), encoding="utf-8")
