"""Read-only measurements on source ink. Nothing measured here is an erase mask."""
from __future__ import annotations
import math

import numpy as np
from PIL import Image, ImageFilter
from desk_geometry import rectangle
from desk_review import ensure


def checked_box(value, size, what):
    try:
        return rectangle(value, *size)
    except ValueError:
        ensure(False, what + " 请用原图范围内的 [左,上,宽,高] 整数。")


def overlap(a, b):
    return max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))


def trim(m):
    yy = np.flatnonzero(m.any(axis=1))
    xx = np.flatnonzero(m.any(axis=0))
    if not len(xx):
        return m[:0, :0]
    return m[yy[0]:yy[-1]+1, xx[0]:xx[-1]+1]


def _otsu(levels):
    # Between-class variance. Choose the middle of a plateau for unaliased scans.
    hist = np.bincount(levels, minlength=256).astype('float64')
    mass = hist.cumsum()
    acc = (hist * np.arange(256)).cumsum()
    variance = (acc[-1] * mass - mass[-1] * acc)**2 / np.maximum(mass * (mass[-1] - mass), 1)
    good = np.flatnonzero(variance >= .997 * variance.max())
    return float((good[0] + good[-1]) * .5)


def _infer_occluded(m, hidden, radius):
    """Estimate short gaps in a measurement. This mask never reaches the clean plate."""
    known=~hidden
    def smooth(src):
        pic=Image.fromarray(src.astype("uint8")*255)
        return np.asarray(pic.filter(ImageFilter.BoxBlur(radius)),dtype=np.float32)
    sample=smooth(known)
    filling=(smooth(m & known)>.47*sample) & (sample>20)
    return np.where(hidden,filling,m)


def _period(m):
    # Inspect just the outer two scanlines on either side. A strong period
    # *inside* the lettering also occurs in repeated sound effects.
    edges=np.vstack((m[:2],m[-2:]))
    transitions=np.mean(edges[:,1:]!=edges[:,:-1])
    if transitions<.055:
        return 0
    for p in range(2,min(21,m.shape[1]//3+1)):
        if np.mean(edges[:,p:]!=edges[:,:-p]) <= .30*transitions:
            return p
    return 0


def _tone(m):
    """Drop a repeated screen only if the pattern is also present across the interior."""
    px=_period(m)
    if not px:return m
    py=_period(m.T)
    if not py:return m
    h,w=m.shape
    phases=(np.arange(h,dtype="int32")[:,None]%py)*px + np.arange(w,dtype="int32")%px
    hits=np.bincount(phases[m],minlength=px*py)
    repeated=hits>=.90*np.bincount(phases.ravel(),minlength=px*py)
    if not .045<=repeated.mean()<.55:return m
    pattern=repeated[phases]
    if np.mean(m & ~pattern)<.018:return m
    return _infer_occluded(m,pattern,2)


def _lines(m):
    """Suppress thin drawing lines that cross two sides of the measurement window."""
    h,w=m.shape
    if min(h,w)<18:return m
    ends=[]
    width=min(6,max(2,round(min(h,w)*.08)))
    for side,edge in enumerate((m[0],m[-1],m[:,0],m[:,-1])):
        if not edge.any():continue
        for a,b in _runs(edge):
            if b-a>width:continue
            pos=(int(a)+int(b)-1)*.5
            x,y=(pos,side*(h-1)) if side<2 else ((side-2)*(w-1),pos)
            ends.append((side,x,y,int(b-a)))
    if not 2<=len(ends)<=10:return m
    hidden=None
    for i,(s,x,y,a) in enumerate(ends):
        for t,x2,y2,b in ends[:i]:
            if s==t:continue
            dx,dy=x2-x,y2-y
            length=math.hypot(dx,dy)
            if length<.72*min(h,w):continue
            u,v=dx/length,dy/length
            thick=(a*abs(v if s<2 else u)+b*abs(v if t<2 else u))*.5
            if thick<.55:continue
            z=np.linspace(0.,1.,max(12,round(length)))
            xs,ys=x+z*dx,y+z*dy
            if m[np.rint(ys).astype(int),np.rint(xs).astype(int)].mean()<.945:continue
            # Require the detected line to be substantially darker than both sides.
            def flank(d):
                xx=np.clip(np.rint(xs-v*d).astype(int),0,w-1)
                yy=np.clip(np.rint(ys+u*d).astype(int),0,h-1)
                return m[yy,xx].mean()
            step=2.5+thick*.5
            if max(flank(-step),flank(step))>.64:continue
            band=np.abs((np.arange(w)-x)*v-(np.arange(h)[:,None]-y)*u)<=thick*.5+.45
            if (m&band).sum()>.38*m.sum():continue
            hidden=band if hidden is None else hidden|band
    return m if hidden is None else _infer_occluded(m,hidden,2)


def _mask(px, blocked, polarity):
    keep = ~blocked
    if keep.sum() < 20:
        return np.zeros_like(blocked), 'none'
    h, w = px.shape
    rim = np.zeros_like(keep)
    rim[1:-1, 1:-1] = True
    samples = px[keep]
    edge = px[keep & ~rim]
    paper = float(np.median(edge if edge.size >= 8 else samples))
    # For tightly cropped heavy symbols the dark part can cover more than half the interior.
    upper, lower = np.percentile(samples, [99, 1])
    reverse = polarity == 'light' or (polarity == 'auto' and paper < (upper+lower)/2)
    mode = 'light' if reverse else 'dark'
    if reverse:
        px = 255 - px
        samples = 255 - samples
        paper = 255 - paper
    dark, light = np.percentile(samples, [.35, 95])
    if light - dark < 42 or (light - dark) / max(1., light) < .22:
        return np.zeros_like(blocked), mode
    limit = _otsu(samples)
    if edge.size > 12 and np.ptp(np.percentile(edge, [10, 90])) > 65:
        # Strong screen patterns give Otsu an intermediate class. Only exclude it when
        # enough darker strokes remain and the edge is not a solid part of the glyph.
        candidate = dark + .37 * (light-dark)
        dark_count = int((samples <= candidate).sum())
        if dark_count >= max(20, .014 * samples.size) and paper >= light * .72:
            limit = min(limit, candidate)
    limit = np.clip(limit, dark + .23*(light-dark), dark + .68*(light-dark))
    m = (px <= limit) & keep
    if min(h,w) > 9:
        if np.count_nonzero(m & ~rim)>=2:
            m=_lines(_tone(m)) & keep
        # Remove isolated pepper noise and thin ruling at the crop boundary.
        pad = np.pad(m.astype('uint8'), 1)
        neighbours = sum(pad[dy:dy+h, dx:dx+w] for dy in range(3) for dx in range(3))
        m &= neighbours >= 2
        for plane in (m, m.T):
            n = max(1, min(5, round(len(plane)*.035)))
            for edge_plane in (plane[:n], plane[-n:]):
                edge_plane[edge_plane.mean(axis=1) >= .95] = False
    return m, mode


def ink_crop(image, locked, ref, polarity='auto', *, members=()):
    """Sample at most 768 px on the long side, retaining page-space scale and protection."""
    x, y, r, b = ref
    w, h = r-x, b-y
    ratio = min(1.0, 768/max(w, h))
    dim = max(1, round(w*ratio)), max(1, round(h*ratio))
    # PIL's box parameter samples only this region and avoids full-page copies.
    gray = image.resize(dim, Image.Resampling.BOX, box=ref).convert('L')
    blocked = np.asarray(locked.resize(dim, Image.Resampling.BOX, box=ref)) != 0
    if members:
        owned = np.zeros_like(blocked)
        for l, t, a, d in members:
            owned[math.floor((t-y)*dim[1]/h):math.ceil((d-y)*dim[1]/h),
                  math.floor((l-x)*dim[0]/w):math.ceil((a-x)*dim[0]/w)] = True
        blocked |= ~owned
    ink, mode = _mask(np.asarray(gray), blocked, polarity)
    return ink, (w/dim[0], h/dim[1]), mode


def _runs(active):
    edges = np.flatnonzero(np.diff(np.r_[False, active, False].astype('int8')))
    return edges.reshape(-1, 2).astype('int32')


def _lanes(ink):
    # For vertical typesetting the gutters run along y. Require a regular series of
    # actual text strips; a wide box or a single white slit in a radical is insufficient.
    h, w = ink.shape
    proj = ink.sum(axis=0)
    runs = _runs(proj >= max(1, round(.012*h)))
    if len(runs) < 2:
        return None
    gaps = runs[1:,0] - runs[:-1,1]
    candidates = []
    for cut in sorted(np.unique(gaps), reverse=True)[:10]:
        if cut < 2:
            continue
        breaks = np.flatnonzero(gaps >= cut)
        if len(breaks) > 12:
            continue
        starts = runs[np.r_[0, breaks+1],0]
        ends = runs[np.r_[breaks, len(runs)-1],1]
        widths = ends-starts
        typical = np.median(widths)
        if typical < 6 or np.min(widths)<.50*typical or np.max(widths)>1.64*typical or np.min(widths)<.58*np.max(widths):
            continue
        intervals = gaps[breaks]
        space = float(np.median(intervals)/typical)
        if not .135 <= space <= 1.15 or np.min(intervals)<.11*typical:
            continue
        pitches = np.diff((starts+ends)*.5)
        if np.ptp(pitches) > .52*np.median(pitches):
            continue
        extents = []
        for l, r in zip(starts, ends):
            yy = np.flatnonzero(ink[:,l:r].any(axis=1))
            extents.append(yy[-1]-yy[0]+1)
        if np.median(extents)<1.55*typical or max(extents)<1.70*typical:
            continue
        # Repeated wide gutters outrank tightly spaced inter-character gaps.
        good = space + .045*min(3,len(breaks)-1) - .16*float(np.std(widths)/typical)
        candidates.append((good, len(widths), float(np.median(pitches))))
    return max(candidates, default=None)


def speech_layout(ink):
    """Distinguish several short columns from horizontal rows. Abstain for a square grid."""
    src = trim(ink)
    h,w = src.shape
    if min(w,h)<7 or np.mean(src)>.59 or np.mean(src)<.025:
        return None
    axes = [_lanes(src), _lanes(src.T)]
    v,hz = [v or (0,1,0.) for v in axes]
    if max(v[0],hz[0]) >= .21:
        if v[2] and hz[2]:
            # A grid of very narrow kana can have larger *internal* gaps than
            # the gutters. Compare repeated centre-to-centre pitch on both axes.
            ratio = max(v[2],hz[2])/min(v[2],hz[2])
            if not 1.085 <= ratio <= 1.61:
                return None
            direction = v[2] > hz[2]
            winner = v if direction else hz
            if winner[0]<.17 or (winner[0]<.26 and max(v[0],hz[0])>2*winner[0]):
                return None
            return dict(vertical=direction, lanes=winner[1], score=round(min(.98, .68+(ratio-1)*.91),3))
        if abs(v[0]-hz[0])<.10:
            return None
        direction = v[0] > hz[0]
        winner = v if direction else hz
        across = w if direction else h
        along = h if direction else w
        if across>2.9*along and winner[1]<3:
            return None
        return dict(vertical=direction, lanes=winner[1], score=round(min(.98, .70+abs(v[0]-hz[0])*.62),3))
    if max(w,h) < 1.85*min(w,h) or max(v[0],hz[0])>.15:
        return None
    direction = h>w
    along = src if direction else src.T
    separate = _runs(along.any(axis=1))
    if len(separate)<2 or np.max(np.diff(separate,axis=1))<.38*along.shape[1]:
        return None
    if np.max(separate[1:,0]-separate[:-1,1])>1.25*along.shape[1]:
        return None
    return dict(vertical=direction, lanes=1, score=.9)


def slices_on_track(ink, points, count):
    """Return each isolated ink mask and centre. Never use these as an erase mask."""
    if count < 2 or count > 12 or len(points)<2:
        return []
    yy,xx = np.nonzero(ink)
    if len(xx)<24*count:
        return []
    start, end = np.asarray(points[0]), np.asarray(points[-1])
    vec = end-start
    length = float(np.hypot(*vec))
    if length < 7*count:
        return []
    if len(points)>2:
        along = np.linalg.norm(np.diff(np.asarray(points),axis=0),axis=1).sum()
        if along>1.12*length:
            return []
    axis = (xx*vec[0]+yy*vec[1])/length
    offsets = np.rint(axis-axis.min()).astype('int32')
    density = np.bincount(offsets)
    pitch = len(density)/count
    cuts = [0]
    for i in range(1,count):
        loc = np.arange(round((i-.28)*pitch), round((i+.28)*pitch))
        if not len(loc):
            return []
        costs = density[loc] + abs(loc-i*pitch)*.16
        sep = loc[costs.argmin()]
        if density[sep] > max(1, np.percentile(density, 80)*.17):
            return []
        cuts.append(sep)
    cuts.append(len(density))
    parts = []
    for a,b in zip(cuts,cuts[1:]):
        take = (offsets>=a)&(offsets<b)
        if take.sum()<16:
            return []
        xp,yp = xx[take],yy[take]
        part = np.zeros((np.ptp(yp)+1, np.ptp(xp)+1), dtype=bool)
        part[yp-yp.min(), xp-xp.min()] = True
        parts.append((part, (float(xp.min()+xp.max())*.5, float(yp.min()+yp.max())*.5)))
    return parts
