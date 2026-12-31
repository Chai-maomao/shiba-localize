"""Measure one ink mask in local pixel coordinates, without OCR or image I/O.

trace() is deliberately conservative. The caller must check reliable before
using points. When there are two distinct tracks, groups contains proposals
only. The angle is the PIL rotation from horizontal or vertical, in degrees.
"""

from math import atan2, ceil, cos, degrees, pi, sin

import numpy as np
from PIL import Image, ImageFilter


def _result(reason, *, vertical=False, angle=0., points=(), score=0., groups=(),
            split=False, reliable=False):
    return dict(reliable=bool(reliable), vertical=bool(vertical),
                angle=round(float(angle), 3), points=list(points),
                score=round(float(np.clip(score, 0., 1.)), 3),
                reason=reason, groups=list(groups), split=bool(split or groups))


def _pixels(mask):
    """Remove isolated specks. Keep detached marks, including voicing marks."""
    ys, xs = np.nonzero(mask)
    if not len(xs):
        return xs, ys, np.empty(0, dtype=int)
    x0, y0 = xs.min(), ys.min()
    region = mask[y0:ys.max()+1, x0:xs.max()+1]
    # A tiny box filter is cheaper than tracing thousands of noise components.
    if len(xs) >= 80:
        grey = Image.fromarray(region.astype(np.uint8) * 255)
        neighbours = np.asarray(grey.filter(ImageFilter.BoxBlur(1)))
        # In a random rectangle, an ink pixel's eight neighbours are no
        # likelier to be ink than a random pixel. Do not mistake the crop
        # outline for an extremely well-fitted text axis.
        density = len(xs) / region.size
        adjacent = (9 * neighbours[region].mean() / 255 - 1) / 8
        if adjacent <= density + .12 * (1 - density):
            return np.empty(0), np.empty(0), np.empty(0, dtype=int)
        region = region & (neighbours >= 70)
    labels, lengths = _runs(region, diagonal=True)
    sizes = np.bincount(labels, weights=lengths)
    keep = sizes[labels] >= max(3, lengths.sum() * .0012)
    ys, xs = np.nonzero(region)
    ok = np.repeat(keep, lengths)
    return xs[ok] + x0, ys[ok] + y0, np.repeat(labels[keep], lengths[keep])


def _runs(region, diagonal):
    # Connected runs avoid any dependency on OpenCV/SciPy. For white
    # interiors do not leak diagonally between two touching dark pixels.
    steps = np.diff(np.pad(region.view(np.int8), ((0, 0), (1, 1))), axis=1)
    rows, edges = np.nonzero(steps)
    rows = rows[::2].tolist()
    left, right = edges[::2].tolist(), edges[1::2].tolist()
    roots = list(range(len(rows)))

    def root(k):
        while roots[k] != k:
            roots[k] = roots[roots[k]]
            k = roots[k]
        return k

    j = 0
    gap = 0 if diagonal else 1
    for i, y in enumerate(rows):
        while j < i and (rows[j] < y - 1 or
                         (rows[j] == y - 1 and right[j] < left[i]+gap)):
            j += 1
        k = j
        while k < i and rows[k] < y and left[k]+gap <= right[i]:
            roots[root(k)] = root(i)
            k += 1
    labels = np.asarray([root(i) for i in range(len(rows))], dtype=np.intp)
    return labels, np.subtract(right, left, dtype=np.intp) if rows else labels


def inside_outline(mask):
    """White regions enclosed by black strokes, for shape comparison only."""
    paper = np.pad(~mask, 1, constant_values=True)
    labels, lengths = _runs(paper, diagonal=False)
    inner = np.zeros_like(paper)
    inner[paper] = np.repeat(labels != labels[0], lengths)
    return inner[1:-1, 1:-1]


def _span(values, fraction=.015):
    n = int(fraction * len(values))
    end = len(values) - 1 - n
    a = np.partition(values, [n, end])
    return a[n], a[end]


def _direction(theta):
    dx, dy = cos(theta), sin(theta)
    vertical = abs(dy) > abs(dx)
    if (dy if vertical else dx) < 0:
        dx, dy = -dx, -dy
    return dx, dy, vertical, degrees(atan2(dx, dy) if vertical else atan2(-dy, dx))


def _sections(t, r, lo, hi, count):
    """Estimate a centre from both ink envelopes in overlapping axial slices."""
    length = hi - lo
    u = np.linspace(lo, hi, 15)
    half = length / min(12, max(5, (count or 4) * 2))
    widths = []
    for s in u[1:-1]:
        local = r[np.abs(t - s) <= half]
        if len(local) > 5:
            a, b = _span(local, .025)
            widths.append(b - a + 1)
    if not widths:
        return None
    width = max(2., np.percentile(widths, 70))
    # ~20 px between stations on a 300 x 70 strip. Limit JSON and solve size.
    n = int(np.clip(ceil(length / max(5., width * .31)), 7, 36))
    u = np.linspace(lo, hi, n + 1)
    step = length / n
    half = max(step * .87, min(width * .36, length * .22))
    mid = np.zeros(n + 1)
    mass = np.zeros(n + 1)
    spans = np.zeros(n + 1)
    for i, s in enumerate(u):
        local = r[np.abs(t - s) <= half]
        if len(local) < 4:
            continue
        a, b = _span(local, .022)
        mass[i] = len(local)
        spans[i] = b - a + 1
        # Even a heavy brush on one side should not move the axis far.
        mid[i] = .42 * (a + b) + .16 * local.mean()
    width = max(2., np.percentile(spans, 70))
    support = np.clip(mass / max(1., np.median(mass)), 0., 1.)
    weights = support * np.clip(spans / width, 0., 1.) ** 1.6
    weights /= 1 + 5 * np.maximum(0., spans / width - 1.12)
    weights[[0, -1]] *= .45
    # Penalise changes of slope, not slope. A missing or narrow cross-section
    # should carry the centre through a space rather than follow one stroke.
    D = np.diff(np.eye(n + 1), n=2, axis=0)
    smoothing = np.clip((.37 * width / step)**4, .8, 26.) * (D.T @ D)
    influence = weights.copy()
    for _ in range(3):
        fit = np.linalg.solve(smoothing + np.diag(influence + 1.e-7),
                              influence * mid)
        errors = np.abs(mid - fit) / width
        influence = weights / (1. + (errors / .17)**2)
    residual = np.average(errors, weights=weights + 1.e-7)
    return u, fit, width, residual, support.mean()


def _box(x, y):
    return [int(x.min()), int(y.min()),
            int(x.max() - x.min() + 1), int(y.max() - y.min() + 1)]


def _components(t, r, labels, u, fit, width):
    """Measure whether connected ink spans a letter or only half a letter.

    A faint overlap can erase the white space between two lines. Most of
    their disconnected glyphs are still small in *both* dimensions. A row
    of repeated horizontal kana strokes is long in at least one dimension.
    """
    distance = r - np.interp(t, u, fit)
    mass = np.bincount(labels)
    spans = np.zeros(len(mass))
    for values in (distance, t):
        low = np.full(len(mass), np.inf)
        high = -low
        np.minimum.at(low, labels, values)
        np.maximum.at(high, labels, values)
        spans = np.maximum(spans, high - low + 1)
    large = mass[spans >= .65 * width].sum() / mass.sum()
    substantial = np.count_nonzero(mass >= min(.038 * mass.sum(), .024 * width**2))
    if large > .40 or substantial < 4:
        return large, substantial, None
    centres = np.bincount(labels, weights=distance) / np.maximum(mass, 1)
    side = centres[labels] < 0
    if not .20 <= side.mean() <= .80:
        return large, substantial, None
    separation = distance[~side].mean() - distance[side].mean()
    a1, b1 = _span(t[side], .025)
    a2, b2 = _span(t[~side], .025)
    overlap = (min(b1, b2) - max(a1, a2)) / max(1., b1-a1, b2-a2)
    if separation < .36 * width or overlap < .60:
        return large, substantial, None
    return large, substantial, centres


def _seam(t, r):
    """Score a persistent central trough with two independently long sides."""
    a, b = _span(r, .01)
    width = b - a + 1
    if width < 9:
        return None
    # Work in normalised bins so that scale, rotation and mild anti-aliasing
    # have similar costs. Require sustained low ink, not a single empty pixel.
    n = int(np.clip(width, 15, 88))
    v = np.clip(((r - a) * (n / width)).astype(int), 0, n - 1)
    hist = np.bincount(v, minlength=n)
    window = max(2, round(.055 * n))
    sums = np.cumsum(np.r_[0, hist])
    start = np.arange(round(.31 * n), round(.69 * n) - window + 1)
    lows = (sums[start + window] - sums[start]) / window
    mean = len(r) / n
    cost = lows / mean + .20 * np.abs((start + window * .5) / n - .5)
    k = int(cost.argmin())
    if cost[k] > .35:
        return None
    cut = a + (start[k] + window * .5) * width / n
    side = r < cut
    ratio = side.mean()
    if not .205 < ratio < .795:
        return None
    start1, end1 = _span(t[side], .025)
    start2, end2 = _span(t[~side], .025)
    l1, l2 = end1 - start1 + 1, end2 - start2 + 1
    overlap = (min(end1, end2) - max(start1, start2) + 1) / max(l1, l2)
    if overlap < .60:
        return None
    a1, b1 = _span(r[side], .025)
    a2, b2 = _span(r[~side], .025)
    w1, w2 = b1 - a1 + 1, b2 - a2 + 1
    if min(w1, w2) < .18 * width or min(l1 / w1, l2 / w2) < 1.25:
        return None
    # Count ink-free space around the cut. This helps distinguish the gap
    # between rows from the interior of repeated open or hollow glyphs.
    gap = max(0., (a2 - b1 - 1) / width)
    quality = 1. - cost[k] + .35 * (overlap - 1.) + min(.22, 1.4 * gap)
    return quality, cut, gap


def _tracks(x, y, theta, aspect, u, fit, large, substantial, count, ratio):
    """Check both directions on square arrangements and also a curved seam."""
    # Estimate cuts cheaply on a deterministic sub-sample. Reassign every
    # pixel at full resolution only after choosing a direction.
    # A near-square shape alone is not evidence of multiple groups.
    if aspect < 1.62 and (not count or count < 4) and substantial < 4:
        return None
    stride = max(1, len(x) // 3900)
    xs, ys = x[::stride], y[::stride]
    if aspect < 1.62:
        angles = np.r_[theta, np.arange(0, pi, pi / 45)]
    else:
        angles = theta + np.deg2rad([0, -2, 2, -5, 5, -9, 9])
    candidates = []
    for i, direction in enumerate(angles):
        dx, dy, vert, angle = _direction(direction)
        t = xs * dx + ys * dy
        r = ys * dx - xs * dy
        for curved in ([False, True] if i == 0 else [False]):
            proj = r - np.interp(t, u, fit) if curved else r
            seam = _seam(t, proj)
            if seam is not None:
                quality, cut, gap = seam
                candidates.append((quality, dx, dy, vert, angle, cut, curved, gap))
    if not candidates:
        return None
    best = max(candidates, key=lambda c: c[0])
    quality, dx, dy, vert, angle, cut, curved, gap = best
    if quality < .88:
        return None
    if large > .55:
        if (count and ratio >= .85 * count) or (quality < 1.08 and gap < .16):
            return None
        if not count and aspect < 1.62 and substantial < 5:
            return None
    ambiguous = any(q >= quality - .26 and abs(dx * a + dy * b) < .40
                    and other_gap >= gap - .10
                    for q, a, b, _, _, _, _, other_gap in candidates)
    # When four letters are almost square, the larger gap may actually be
    # *between* successive letters. Do not choose a reading direction on
    # the basis of that small spacing difference alone.
    ambiguous |= (aspect < 1.32 and gap < .235) or (aspect < 1.62 and gap < .145)
    if ambiguous:
        return _result("近似方阵，分组方向不明", vertical=vert, angle=angle, split=True)
    if not count and large > .80 and substantial > 5:
        return _result("多条平行笔画，分组不明", vertical=vert, angle=angle, split=True)
    r = y * dx - x * dy
    if curved:
        r -= np.interp(x * dx + y * dy, u, fit)
    side = r < cut
    if side.all() or not side.any():
        return None
    groups = [_box(x[side], y[side]), _box(x[~side], y[~side])]
    return _result("疑似双列，请先分组" if vert else "疑似双行，请先分组",
                   vertical=vert, angle=angle, groups=groups)


def _space(x, y, t, width):
    """Propose a longitudinal split only for a conspicuously large gap."""
    bins = np.bincount((t - t.min()).astype(int))
    used = np.flatnonzero(bins)
    gaps = np.diff(used)
    if not len(gaps):
        return []
    k = gaps.argmax()
    gap = gaps[k] - 1
    if gap < .72 * width or (len(gaps) > 1 and
                             gap < 1.85 * (np.partition(gaps, -2)[-2] - 1)):
        return []
    if min(used[k], used[-1] - used[k+1]) < 1.35 * width:
        return []
    side = t < t.min() + used[k] + 1
    return [_box(x[side], y[side]), _box(x[~side], y[~side])]


def _offset_tracks(x, y, labels, aspect):
    """Look for two staggered pairs when the combined axis runs diagonally.

    Four successive glyphs have almost collinear centres. Two offset pairs
    have two diagonals sharing a midpoint, with non-collinear sides. Require
    the cells to be individually large and well separated so disconnected
    strokes within two glyphs cannot by themselves force a split.
    """
    if not 1.18 < aspect < 3.7:
        return None
    mass = np.bincount(labels)
    active = np.flatnonzero(mass > .013 * len(x))
    if not 4 <= len(active) <= 24 or mass.max() > .41 * len(x):
        return None
    # Merge nearby detached marks, retaining box centres regardless of ink
    # weight. A tiny dakuten must not count as a separate full-sized cell.
    lower = np.full((len(mass), 2), np.inf)
    upper = -lower
    for axis, coord in enumerate((x, y)):
        np.minimum.at(lower[:, axis], labels, coord)
        np.maximum.at(upper[:, axis], labels, coord)
    lower, upper = lower[active], upper[active]
    weights = mass[active]
    while len(weights) > 4:
        points = (lower + upper) * .5
        dist = ((points[:, None] - points)**2).sum(axis=2)
        np.fill_diagonal(dist, np.inf)
        i, j = divmod(int(dist.argmin()), len(weights))
        lower[i] = np.minimum(lower[i], lower[j])
        upper[i] = np.maximum(upper[i], upper[j])
        weights[i] += weights[j]
        keep = np.arange(len(weights)) != j
        lower, upper, weights = lower[keep], upper[keep], weights[keep]
    if weights.min() < .095 * len(x) or weights.max() > .41 * len(x):
        return None
    points = (lower + upper) * .5
    middle = points.mean(axis=0)
    mismatch = np.linalg.norm(points + points[0] - 2 * middle, axis=1)
    diagonal = 1 + int(mismatch[1:].argmin())
    i, j = [k for k in range(1, 4) if k != diagonal]
    a, b = points[diagonal] - points[0], points[i] - points[j]
    u, v = (a + b) * .5, (a - b) * .5
    if u @ u > v @ v:
        u, v = v, u
    short, long = np.linalg.norm(u), np.linalg.norm(v)
    size = (upper - lower + 1).max(axis=1)
    area = abs(u[0]*v[1] - u[1]*v[0])
    if (short < .90 * size.max() or short > 2.25 * np.median(size)
            or short < .50 * long or mismatch[diagonal] > .19 * short
            or not .45 * short * long <= area <= .97 * short * long):
        return None
    # When the two spacings are similar the grouping direction is ambiguous.
    # Only propose boxes if there is a clear preference and an ink-free seam.
    dx, dy, vert, angle = _direction(atan2(u[1], u[0]))
    cross = (y - middle[1]) * dx - (x - middle[0]) * dy
    if short >= .80 * long or np.min(np.abs(cross)) < .02 * short:
        return _result("四字分布成两组，方向待核对", split=True)
    side = cross < 0
    groups = [_box(x[side], y[side]), _box(x[~side], y[~side])]
    return _result("疑似错位双组，请先分组", vertical=vert, angle=angle, groups=groups)


def _pair_fit(x, y, t, r, dx, dy, u, fit, aspect):
    """Use the centres of two separated glyphs to limit asymmetric-stroke bias."""
    length = u[-1] - u[0]
    side = t < (u[0] + u[-1]) / 2
    # For compact arrangements a small gap could equally be a seam between
    # two words. Require stronger separation before trusting the hint.
    minimum_gap = .16 if aspect < 1.62 else .055
    if (not .19 < side.mean() < .81 or
            t[~side].min() - t[side].max() < minimum_gap * length):
        return None
    centres = []
    ratios = []
    for keep in (side, ~side):
        a, b = _span(t[keep], .005)
        c, d = _span(r[keep], .005)
        ratios.append((d - c + 1) / (b - a + 1))
        px = sum(_span(x[keep], .005)) * .5
        py = sum(_span(y[keep], .005)) * .5
        centres.append((px * dx + py * dy, py * dx - px * dy))
    # Two elongated halves across the proposed axis are themselves tracks.
    if min(ratios) > 1.43:
        return None
    (s0, r0), (s1, r1) = centres
    if s1 - s0 < .28 * length or abs(r1 - r0) > .20 * length:
        return None
    guide = r0 + (u - s0) * (r1 - r0) / (s1 - s0)
    return .46 * fit + .54 * guide


def trace(ink, *, count=None):
    """Return a JSON-safe axis estimate. Only True pixels are ink.

    Points and proposal boxes use the original input's local pixel coordinates.
    count is an optional original character count, never the translation length.
    split marks multi-track evidence, including unresolved four-cell layouts.
    A group proposal always requires review, even when a direction seems clear.
    """
    mask = np.asarray(ink, dtype=bool)
    if mask.ndim != 2 or not mask.size:
        return _result("需要二维墨迹")
    if count is not None and count <= 1:
        return _result("单字无法确定读序")
    if mask.all():
        return _result("缺少可分辨的字形")
    x, y, labels = _pixels(mask)
    if len(x) < 20:
        return _result("有效墨迹过少")
    # The covariance axis is just a starting frame. Correct its tilt using
    # the fitted centres below, independent of ink mass at the two extremes.
    stride = max(1, len(x) // 16000)
    xs, ys = x[::stride], y[::stride]
    xx, yy = xs - xs.mean(), ys - ys.mean()
    theta = .5 * atan2(2 * (xx * yy).mean(), (xx * xx - yy * yy).mean())
    dx, dy, vertical, angle = _direction(theta)
    t = xs * dx + ys * dy
    r = ys * dx - xs * dy
    lo, hi = _span(t, .001)
    a, b = _span(r, .012)
    length = hi - lo
    if length < 7 or b - a < 2:
        return _result("墨迹过短或过细", vertical=vertical, angle=angle)
    sections = _sections(t, r, lo, hi, count)
    if sections is None:
        return _result("横截面不足", vertical=vertical, angle=angle)
    u, fit, width, residual, support = sections
    aspect = length / (b - a + 1)
    ratio = length / width
    # A sparse glyph can have very narrow local strokes. Judge inter-word
    # space against the full short axis to avoid splitting ordinary tracking.
    groups = _space(x, y, x * dx + y * dy, max(width, b-a+1))
    if groups:
        return _result("两段墨迹间距过大，请先分组", vertical=vertical,
                       angle=angle, groups=groups)
    # Check a strongly staggered lattice before looking along the global
    # axis, which can cut obliquely through the two separate rows.
    offset = _offset_tracks(x, y, labels, aspect)
    if offset:
        return offset
    large, substantial, centres = _components(t, r, labels[::stride], u, fit, width)
    # A two-letter hint is useful only with physical evidence: sizeable
    # components and clear space separating the two glyph centres.
    pair = None
    if count == 2 and large > .30 and aspect >= 1.40:
        pair = _pair_fit(xs, ys, t, r, dx, dy, u, fit, aspect)
    if pair is not None:
        fit = pair
    else:
        tracks = _tracks(x, y, theta, aspect, u, fit, large, substantial, count, ratio)
        if tracks:
            return tracks
    if pair is None and centres is not None:
        groups = []
        if aspect >= 1.62 and large < .15 and len(centres) > labels.max():
            side = centres[labels] < 0
            groups = [_box(x[side], y[side]), _box(x[~side], y[~side])]
        return _result("字形疑似分成两组，请核对", vertical=vertical, angle=angle,
                       split=True, groups=groups)
    slope = np.sum((u - u.mean()) * fit) / np.sum((u - u.mean())**2)
    vx, vy, vertical, angle = _direction(theta + atan2(slope, 1.))
    # Stay in local pixel bounds even if a slanted glyph's leading corner
    # projects beyond the centreline. Use ink extrema so padding is inert.
    px = np.clip(dx * u - dy * fit, x.min(), x.max())
    py = np.clip(dy * u + dx * fit, y.min(), y.max())
    if dx * vx + dy * vy < 0:
        px, py = px[::-1], py[::-1]
    points = [[round(float(p), 2), round(float(q), 2)] for p, q in zip(px, py)]
    score = (.38 * np.clip((ratio - 1.10) / 1.35, 0., 1.) +
             .26 * np.clip(1. - residual / .20, 0., 1.) +
             .21 * support +
             .15 * np.clip((aspect - 1.) / .85, 0., 1.))
    reason = ""
    if ratio < 1.43 or (pair is None and (aspect < 1.62 or ratio < 1.80)):
        reason = "墨迹接近方阵，读序不明"
    elif count and ratio < .58 * count:
        reason = "字数与单行长度不符"
    elif width < 3 or len(x) / (length * width) > .91:
        reason = "缺少可分辨的字形"
    elif support < .54 or residual > .14 or score < .54:
        reason = "横截面走向不稳定"
    if reason:
        return _result(reason, vertical=vertical, angle=angle,
                       score=min(.49, score))
    return _result("单列中线稳定" if vertical else "单行中线稳定",
                   vertical=vertical, angle=angle, points=points, score=score,
                   reliable=True)
