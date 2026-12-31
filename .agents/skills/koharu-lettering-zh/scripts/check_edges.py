"""Rank small unchanged fragments just beyond a lettering write mask. Advisory only."""
import argparse
import base64
import io
import json
from pathlib import Path
import sys

from PIL import ImageChops
from check_plates import different, image, manifest, require


def candidates(original, plate, mask):
    """Yield plausible fragments, never a mask for inpainting."""
    import cv2
    import numpy as np

    if not mask.getbbox():
        return
    source = np.asarray(original)
    clean = np.asarray(plate)
    write = np.asarray(mask) != 0
    rgb = clean[:, :, :3]
    outer = (cv2.dilate(write.astype('uint8'), np.ones((7, 7), 'uint8')) > 0) & ~write
    red, green, blue = [c.astype('int16') for c in cv2.split(rgb)]
    groups = [('白', rgb.min(2) > 221), ('黑', rgb.max(2) < 53),
              ('粉', (red - green > 55) & (blue - green > 23))]
    for color, pixels in groups:
        pixels &= clean[:, :, 3] > 0
        if not np.any(pixels & outer):
            continue
        n, labels, stats, _ = cv2.connectedComponentsWithStats(pixels.astype('uint8'), connectivity=8)
        near = np.bincount(labels[pixels & outer], minlength=n)
        kept = np.bincount(labels[pixels & ~write], minlength=n)
        sizes = stats[:, 4]
        hits = ((near >= 3) & (near >= sizes * .19) & (kept >= sizes * .52) &
                (sizes <= 525) & (stats[:, 2:4].max(1) <= 56))
        for k in np.flatnonzero(hits):
            if k == 0:
                continue
            x, y, w, h, area = map(int, stats[k])
            r = np.s_[max(0, y-5):y+h+5, max(0, x-5):x+w+5]
            core = labels[r] == k
            shell = (cv2.dilate(core.astype('uint8'), np.ones((9, 9), 'uint8')) > 0) & ~core
            shell &= clean[r][:, :, 3] > 0
            if shell.sum() < 10:
                continue
            # Require similar ink in the original, actually removed on the other side.
            band = (cv2.dilate(core.astype('uint8'), np.ones((5, 5), 'uint8')) > 0) & shell
            contact = band & write[r] & (source[r][:, :, 3] > 0)
            if not contact.any():
                continue
            before = source[r][:, :, :3][contact].astype('int16')
            after = rgb[r][contact].astype('int16')
            fg = rgb[r][core].mean(0)
            same = np.abs(before - fg).mean(1) < 54
            changed = np.abs(before - after).mean(1) > 41
            connected = int((same & changed).sum())
            if not connected:
                continue
            ring = rgb[r][shell]
            contrast = np.abs(fg - ring.mean(0)).mean()
            if contrast < 32:
                continue
            similar = (np.abs(ring - fg).mean(1) < 55).mean()
            score = ((contrast / 170)**1.3 * (.12 + connected / band.sum()) *
                     min(area, 50)**.34 * (1 - .66 * similar) * (near[k] / area)**.4)
            yield dict(color=color, box=[x, y, w, h], area=area, contact=connected,
                       score=round(float(score), 4))


def scan(pages):
    rows = []
    for n, (uid, src, clean, selection) in enumerate(pages, 1):
        a, b, m = image(src, "原稿"), image(clean, "清底"), image(selection, "写回选区")
        require(a.size == b.size == m.size, f"第 {n} 页图像或选区尺寸不一")
        require(m.getextrema()[0] == 0, f"第 {n} 页选区覆盖全页")
        outside = ImageChops.subtract(different(a, b), m)
        require(not outside.getbbox(), f"第 {n} 页选区外有变化，先用 check_plates.py 核对")
        rows.extend(dict(page=n, pageId=uid, **item) for item in candidates(a, b, m))
    return sorted(rows, key=lambda it: (-it['score'], it['page'], it['box'], it['color']))


def sheet(pages, rows, output, top):
    require(output.suffix.lower() == '.html', '预览用新的 HTML 文件名')
    shown = rows[:top]
    # Cache only a page pair at a time. Embed small windows, not the book or its paths.
    tiles = [''] * len(shown)
    last = None
    for i, row in sorted(enumerate(shown), key=lambda t: t[1]['page']):
        n = row['page']
        if n != last:
            _, src, clean, _ = pages[n-1]
            pair = (image(src, "原稿"), image(clean, "清底"))
            last = n
        x, y, w, h = row['box']
        cx, cy = x+w//2, y+h//2
        u, v = pair[0].size
        left, upper = max(0, min(cx-48, u-96)), max(0, min(cy-48, v-96))
        cw, ch = min(u, 96), min(v, 96)
        outline = (f'left:{100*(x-left)/cw:.4f}%;top:{100*(y-upper)/ch:.4f}%;'
                   f'width:{100*w/cw:.4f}%;height:{100*h/ch:.4f}%')
        block = f'<article><b>#{i+1}　{n:03} 页　{row["color"]}</b>　{x},{y}　{w}×{h}<div>'
        for pic, label in zip(pair, ('原稿', '清底')):
            data = io.BytesIO()
            pic.crop((left, upper, left+cw, upper+ch)).save(data, 'PNG')
            url = base64.b64encode(data.getvalue()).decode('ascii')
            block += (f'<figure><img alt="{label}" width="{cw}" height="{ch}" '
                      f'src="data:image/png;base64,{url}"><i style="{outline}"></i></figure>')
        tiles[i] = block + '</div></article>'
    head = """<!doctype html><html lang=zh-CN><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<meta http-equiv=Content-Security-Policy content="default-src 'none';img-src data:;style-src 'unsafe-inline'">
<title>写回边缘复看</title><style>
body{margin:auto;padding:16px;max-width:1536px;color:#24272b;background:#faf8f4;font:15px/1.6 sans-serif}
p{margin:.4em 0}main{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,350px),1fr));gap:16px;margin-top:16px}
article{font-variant-numeric:tabular-nums}div{display:flex;gap:4px}figure{margin:0;flex:1;position:relative}
img{display:block;width:100%;height:auto;image-rendering:pixelated}i{position:absolute;outline:1px solid #ff8b20;box-shadow:0 0 0 2px #16161f}
input:not(:checked)~main i,article:hover i{display:none}b{color:#175452}
</style><h1>写回边缘复看</h1><p>左原稿，右清底。按局部反差和笔画连接排序。原有的高光和点列也可能入选，保留与否须对原图判断。</p>"""
    info = (f'<p>共 {len(rows)} 处候选，当前展示 {len(tiles)} 处。无候选也要查原画。</p>'
            '<input type=checkbox checked id=box><label for=box>显示范围，指向单组可暂时隐藏</label>')
    with output.open('x', encoding='utf-8') as stream:
        stream.write(head + info + '<main>' + ''.join(tiles) + '</main></html>')


def main(argv=None):
    parser = argparse.ArgumentParser(description="预查无损清底的选区外沿，只列复看线索。依赖 Pillow、NumPy、OpenCV。")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--mask-dir", type=Path)
    parser.add_argument("--html", type=Path, help="另存本地双图预览")
    parser.add_argument("--top", type=int, default=48, help="预览数量，默认 48")
    parser.add_argument("--json", action="store_true", help="标准输出列出全部候选")
    a = parser.parse_args(argv)
    try:
        require(a.top > 0, "预览数量须为正数")
        pages = manifest(a.manifest, a.mask_dir or a.manifest.parent / "选区")
        rows = scan(pages)
        if a.html:
            sheet(pages, rows, a.html, a.top)
    except (OSError, TypeError, ValueError, KeyError, ImportError) as exc:
        print(f"未完成边缘复看。{exc}", file=sys.stderr)
        return 2
    if a.json:
        print(json.dumps(dict(pages=len(pages), candidates=rows), ensure_ascii=False, indent=2))
    else:
        print(f"{len(pages)} 页，共 {len(rows)} 处候选，显示前 {min(len(rows),a.top)} 处。只供看图，不自动判错。")
        for i, row in enumerate(rows[:a.top], 1):
            print(i, row["page"], row["color"], row["box"], row["score"])
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
