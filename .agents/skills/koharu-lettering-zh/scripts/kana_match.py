"""Estimate one isolated kana's rotation locally, in Pillow's CCW convention.

Only the in-process caches below persist between calls. No text recognition
service, font discovery, task files or writable cache directory are needed.
"""

from functools import lru_cache
from itertools import islice
from pathlib import Path
import os
import unicodedata

import numpy as np
from PIL import Image, ImageFilter, ImageFont
from fontTools.ttLib import TTFont


_KANA = "".join(map(chr, range(0x3041, 0x3097))) + "".join(map(chr, range(0x30A1, 0x30FB)))
_WINDOWS_FONTS = (
    "meiryob.ttc", "YuGothB.ttc", "msgothic.ttc", "yumin.ttf", "msmincho.ttc",
)
_EXTRA_LIMIT = 4
_SIZE = 96
_RMS = 18
_ANGLES = 120
_STEP = 360 / _ANGLES
_RADII = np.arange(0.75, 45, 1.5, dtype=np.float32)[:, None]
_THETA = np.arange(_ANGLES, dtype=np.float32) * (2 * np.pi / _ANGLES)
_X = (_SIZE / 2 + _RADII * np.cos(_THETA)).astype(np.intp)
_Y = (_SIZE / 2 - _RADII * np.sin(_THETA)).astype(np.intp)
_WEIGHT = np.sqrt(_RADII)


def _failure(reason):
    return dict(kana="", angle=0.0, score=0.0, margin=0.0, reliable=False,
                font="", reason=reason)


@lru_cache(maxsize=16)
def _face(path, index, mtime, size):
    # The file identity is part of the cache key so replacing an extra font
    # invalidates its templates. Only glyph IDs matter, not PostScript names.
    try:
        # Own the stream even if a bad TTC index raises inside TTFont.__init__.
        with open(path, "rb") as stream, TTFont(stream, fontNumber=index, lazy=True) as face:
            face.setGlyphOrder([".notdef"] + list(map(str, range(1, face["maxp"].numGlyphs))))
            cmap = face.getBestCmap() or {}
            supported = frozenset(c for c in _KANA if cmap.get(ord(c), ".notdef") != ".notdef")
        if not supported:
            return None
        # FreeTypeFont takes this file literally. truetype() can otherwise
        # search the machine for another copy if opening the path fails.
        font = ImageFont.FreeTypeFont(path, 112, index, layout_engine=ImageFont.Layout.BASIC)
        family = font.getname()[0].strip()
        if not family or any(c in family for c in "/\\:"):
            family = "本地字体"
        return font, family, supported
    except Exception:
        # Broken font collections and unsupported tables must not prevent
        # the remaining approved faces from being used.
        return None


def _faces(extra):
    folder = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    candidates = [(str(folder / f), 0) for f in _WINDOWS_FONTS]
    if extra is not None:
        candidates.extend(islice(extra, _EXTRA_LIMIT))
    seen = set()
    for entry in candidates:
        try:
            path, index = entry
            if (not isinstance(path, str) or not Path(path).is_absolute()
                    or type(index) is not int or index < 0):
                continue
            key = os.path.normcase(path), index
            if key in seen:
                continue
            seen.add(key)
            stat = os.stat(path)
            face = _face(path, index, stat.st_mtime_ns, stat.st_size)
            if face:
                yield face
        except (TypeError, ValueError, OSError):
            continue


def _center(image):
    """Center on ink mass and scale by RMS radius, both rotation equivariant."""
    pixels = np.asarray(image)
    cols = pixels.sum(axis=0, dtype=np.float64)
    rows = pixels.sum(axis=1, dtype=np.float64)
    mass = cols.sum()
    if mass <= 0:
        return None
    x = np.arange(len(cols)) + .5
    y = np.arange(len(rows)) + .5
    cx, cy = (x @ cols) / mass, (y @ rows) / mass
    variance = (((x - cx) ** 2 @ cols) + ((y - cy) ** 2 @ rows)) / mass
    if variance <= 0:
        return None
    scale = np.sqrt(variance) / _RMS
    matrix = (scale, 0, cx - scale * _SIZE / 2, 0, scale, cy - scale * _SIZE / 2)
    centered = image.transform((_SIZE, _SIZE), Image.Transform.AFFINE, matrix,
                               Image.Resampling.BILINEAR)
    return np.asarray(centered.filter(ImageFilter.GaussianBlur(1.55)))


def _profile(centered):
    if centered is None:
        return None
    # sqrt(r) in each profile restores the polar area element in a dot product.
    polar = centered[_Y, _X] * _WEIGHT
    energy = np.sqrt(np.sum(polar * polar))
    if not energy:
        return None
    return np.fft.rfft(polar / energy, axis=1).astype(np.complex64, copy=False)


@lru_cache(maxsize=2048)
def _template(font, char):
    try:
        mask = font.getmask(char, mode="L")
        return _profile(_center(Image.frombytes("L", mask.size, bytes(mask))))
    except Exception:
        return None


def _bank(faces, hint):
    labels, patterns = [], []
    for font, family, supported in faces:
        for char in hint or _KANA:
            if char in supported:
                pattern = _template(font, char)
                if pattern is not None:
                    patterns.append(pattern)
                    labels.append((char, family))
    if not patterns:
        return (), None
    return labels, np.stack(patterns)


@lru_cache(maxsize=2)
def _all_kana(faces):
    return _bank(faces, "")


def _query(ink):
    mask = np.asarray(ink, dtype=bool)
    if mask.ndim != 2 or not mask.size:
        return None
    rows = np.flatnonzero(mask.any(axis=1))
    if not len(rows):
        return None
    cols = np.flatnonzero(mask.any(axis=0))
    mask = mask[rows[0]:rows[-1]+1, cols[0]:cols[-1]+1]
    if max(mask.shape) < 10 or mask.sum() < 20:
        return None
    image = Image.fromarray(mask.astype(np.uint8) * 255)
    if max(image.size) > 224:
        image.thumbnail((224, 224), Image.Resampling.BOX)
    return _center(image)


def _orthogonal_edges(centered):
    # Shapes made almost entirely of straight right-angled strokes, such as
    # a Latin L or a frame corner, can fit a simple kana after rotation.
    # The fourth circular moment maps parallel and perpendicular gradients
    # onto the same direction, independently of the input rotation.
    p = centered.astype(np.float32)
    gx = p[1:-1, 2:] - p[1:-1, :-2]
    gy = p[:-2, 1:-1] - p[2:, 1:-1]
    power = gx * gx + gy * gy
    fourth = np.sum((gx + 1j * gy) ** 4 / (power + .1))
    return abs(fourth) > .78 * power.sum()


def _estimate(curves, labels, best, peak):
    # Combine only nearby peaks for the winning character. The tolerance
    # shrinks towards zero for an exact font match, so very close matches
    # stay precise but a held-out font can benefit from multiple families.
    rows = [i for i, label in enumerate(labels) if label[0] == labels[best][0]]
    selected = curves[rows]
    bins = selected.argmax(axis=1)
    index = np.arange(len(rows))
    peaks = selected[index, bins]
    left = selected[index, bins-1]
    right = selected[index, (bins+1) % _ANGLES]
    offset = .5 * (right - left) / np.maximum(1e-8, 2 * peaks - left - right)
    # Correlating the query against the template makes the sign opposite to PIL.
    angles = -(bins + offset) * _STEP
    base = angles[rows.index(best)]
    delta = (angles - base + 180) % 360 - 180
    tolerance = max(.001, min(.035, (1 - peak) * .45))
    weights = np.exp((peaks - peak) / tolerance) * (np.abs(delta) <= 16)
    estimate = base + np.average(delta, weights=weights)
    # Normalize after quantization, including values rounding to +180.
    return ((round(float(estimate) * 1000) + 180000) % 360000 - 180000) / 1000


def _score(profile, labels, patterns, hinted, centered):
    # The spectrum product sums over radii. One inverse FFT per template
    # evaluates every circular shift (rotation), without rotating any image.
    normal = np.einsum("irk,rk->ik", patterns, profile.conj())
    curves = np.fft.irfft(normal, n=_ANGLES, axis=1)
    i, j = np.unravel_index(curves.argmax(), curves.shape)
    char, family = labels[i]
    peak = float(curves[i, j])
    angle = _estimate(curves, labels, i, peak)
    distance = np.abs(np.arange(_ANGLES) - j)
    separate = np.minimum(distance, _ANGLES - distance) * _STEP >= 24
    rival = float(curves[:, separate].max())
    margin = max(0.0, peak - rival)
    # A mirror about the vertical axis maps theta to pi - theta. Its
    # potential physical rotation is therefore k * step - 180. Reject e.g.
    # a mirrored コ indistinguishable from a 180-degree rotation, while a
    # vertical symmetry axis (ハ) alone need not make the angle ambiguous.
    reflected = np.einsum("irk,rk->ik", patterns, profile)
    mirrored = np.fft.irfft(reflected, n=_ANGLES, axis=1).max(axis=0)
    mirror_distance = np.abs(((np.arange(_ANGLES) + j) * _STEP) % 360 - 180)
    other_mirror = float(mirrored[mirror_distance >= 24].max())
    mirror_gap = .025 if hinted else (.04 if peak >= .98 else .065)
    near_gap = .001 if peak >= .98 else .01
    closer_mirror = mirrored.max() > peak + .015 or (
        mirror_distance[mirrored.argmax()] >= 9 and mirrored.max() >= peak - near_gap)
    # Check the query itself too. Serif details in a template can make one
    # orientation win slightly even when the ink has no discernible top.
    autocorr = np.fft.irfft(np.sum(profile * profile.conj(), axis=0), n=_ANGLES)
    symmetric = autocorr[_ANGLES//6:-_ANGLES//6].max() > .91
    reason = ""
    if peak < (.835 if hinted else .865):
        reason = "字形相似度不足"
    elif symmetric or margin < (.055 if hinted else .06):
        reason = "字形近似对称或角度有歧义"
    elif closer_mirror or other_mirror >= peak - mirror_gap:
        reason = "存在镜像歧义"
    elif peak < .975 and _orthogonal_edges(centered):
        reason = "直角笔画过多，方向难以确认"
    return dict(kana=char, angle=angle,
                score=round(min(1.0, max(0.0, peak)), 5), margin=round(margin, 5),
                reliable=not reason, font=family, reason=reason)


class References:
    """Keep a consistent face set for one page, without stat calls per character."""
    def __init__(self,extra=()):
        self.faces=tuple(_faces(extra))


def match(ink, kana="", *, extra=()):
    """Match a 2-D positive-ink mask. Scores are similarities, not probabilities.

    A normalized one-character hint restricts the search. With no hint, all
    supported hiragana and katakana compete. Extra (absolute path, face index)
    entries must have already been authorized by the caller. Margin compares
    the best score with directions at least 24 degrees away. Reliability
    applies to the angle only. Scale-normalized small and full-size kana can
    look identical, so the best character is a candidate, not a transcription.
    """
    if not isinstance(kana, str):
        return _failure("提示应为单个假名")
    hint = unicodedata.normalize("NFKC", kana.strip())
    if hint and (len(hint) != 1 or hint not in _KANA):
        return _failure("提示应为单个假名")
    try:
        centered = _query(ink)
        profile = _profile(centered)
        if profile is None:
            return _failure("有效笔画不足")
        faces = extra.faces if isinstance(extra,References) else tuple(_faces(extra))
        labels, patterns = _bank(faces, hint) if hint else _all_kana(faces)
        if not labels:
            return _failure("本机缺少可用的假名字形")
        return _score(profile, labels, patterns, bool(hint), centered)
    except (TypeError, ValueError, OSError, OverflowError):
        return _failure("无法测量该字形")
