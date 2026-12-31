"""Lay out a single translated sound along its measured spine, keeping glyph pose independent."""
from __future__ import annotations
import math

import numpy as np
from PIL import Image, ImageChops, ImageOps
from desk_review import ensure, ReviewError


class NoFit(ReviewError):
    """An inferred path cannot accommodate these glyphs without collisions."""


def _sample(points, count, anchored):
    line = np.asarray(points, dtype=float)
    lengths = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(line, axis=0), axis=1))]
    if lengths[-1]<=1 or not np.isfinite(lengths).all():
        raise NoFit("实测字心过近")
    length = lengths[-1]
    if anchored and len(line)==count:
        locations = lengths
    elif anchored and count>1:
        locations = np.linspace(0, length, count)
    else:
        locations = (np.arange(count)+.5)*length/count
    def at(dist):
        return np.column_stack([np.interp(dist,lengths,axis) for axis in line.T])
    offset = .44*length/max(1,count-int(anchored))
    pts = at(locations)
    tangents = at(locations+offset)-at(locations-offset)
    return pts,tangents


def _angle(vector,vertical):
    x,y = vector
    theta = math.degrees(math.atan2(x,y) if vertical else math.atan2(-y,x))
    # Reversed reading order alone never turns a glyph upside down.
    return (theta+90)%180-90


def _poses(row, result, tangents):
    n = len(tangents)
    style = row.get("flow","auto")
    if style=="upright":
        return [0.0]*n
    if style=="tangent":
        return [_angle(v,result["vertical"]) for v in tangents]
    fallback = float(row.get("angle",0))
    poses = result.get("glyphs",[])
    valid = [(i,m["angle"]) for i,m in enumerate(poses) if m.get("reliable")]
    if not valid:
        return [fallback]*n
    if len(poses)==n:
        return [m["angle"] if m.get("reliable") else fallback for m in poses]
    if len(valid)<2:
        return [fallback]*n
    # Letter counts sometimes differ. Never average +179 and -179 to a flat zero.
    at, degrees = zip(*valid)
    unwrapped = np.degrees(np.unwrap(np.radians(degrees)))
    if np.ptp(unwrapped)>90:
        return [fallback]*n
    locations = (np.arange(n)+.5)*len(poses)/n-.5
    return list((np.interp(locations,at,unwrapped)+180)%360-180)


def _scale(row,n,vertical):
    boxes = row.get("sourceBoxes",[])
    if len(boxes)!=n or n<2:
        return np.ones(n)
    # Retain a modest change in cross-section when the artist narrows or widens a beat.
    spans = np.array([p[2 if vertical else 3] for p in boxes],dtype=float)
    return np.clip(spans/np.median(spans),.88,1.12)


def _mark(tile,angle,scale,vertical):
    if abs(scale-1)>.015:
        w,h=tile.size
        dim=(max(1,round(w*scale)),h) if vertical else (w,max(1,round(h*scale)))
        tile=tile.resize(dim,Image.Resampling.LANCZOS)
    if angle:
        tile=ImageOps.expand(tile,3).rotate(angle,expand=True,resample=Image.Resampling.BICUBIC)
    return tile.crop(tile.getbbox())


def _arrange(marks, positions):
    corners = [(round(x-(p.width-1)/2), round(y-(p.height-1)/2)) for p,(x,y) in zip(marks,positions)]
    left,top = map(min,zip(*corners))
    boxes = [(x-left,y-top,x-left+tile.width,y-top+tile.height) for tile,(x,y) in zip(marks,corners)]
    w,h = max(r for x,y,r,b in boxes),max(b for x,y,r,b in boxes)
    ensure(w*h<=16_000_000, "沿线字面过大，请按声音节拍分开排。")
    mask = Image.new("L",(w,h))
    collision = False
    for mark,box in zip(marks,boxes):
        region = mask.crop(box)
        if region.getbbox() and ImageChops.darker(region,mark).getextrema()[1]>72:
            collision = True
        mask.paste(ImageChops.lighter(region,mark),box[:2])
    return mask,boxes,collision


def tile(typeset, ws, fonts, row, result):
    """Return the exact combined alpha consumed by bounds, protection, cleanup and proofing."""
    text = row["text"]
    n = len(text)
    vertical = result["vertical"]
    same=len(result.get("centres",()))==n
    anchors=same or result.get("anchored",False)
    centres,tangents = _sample(result["centres"] if same else result["points"],n,anchors)
    angles = [round(float(a),2) if abs(a)>=1.2 else 0 for a in _poses(row,result,tangents)]
    scale = _scale(row,n,vertical)
    marks=[]
    raw={}
    for c,a,s in zip(text,angles,scale):
        if c not in raw:
            mark,missing = typeset(ws,fonts,row["font"],row["size"],c,vertical,0)
            if missing:
                return mark, missing
            raw[c]=mark
        marks.append(_mark(raw[c],a,float(s),vertical))
    # Keep the source spacing when readable. Try tighter and looser tracking before
    # asking for a larger area. Never silently shrink the selected font.
    centres -= centres.mean(axis=0)
    step = max(1.,float(np.linalg.norm(np.diff(centres,axis=0),axis=1).mean()))
    em = row["size"]
    ratio = step/em
    preferred = float(np.clip(ratio,.84,2.0)) if anchors else float(np.clip(ratio,.90,1.36))
    stroke = row.get("stroke",0)
    w,h = row["box"][2:]
    attempts = sorted({preferred,.88,.94,1.,1.06,1.13,1.21,1.30,1.39,1.47,1.55,1.65,1.78,1.89},
                      key=lambda p:(abs(p-preferred),-p))
    answer=None
    for tracking in attempts:
        mask,boxes,collision = _arrange(marks,centres*(tracking/ratio))
        if collision:
            continue
        excess = max(0, mask.width+2*stroke-w)+max(0, mask.height+2*stroke-h)
        if not answer or excess < answer[0]:
            answer=excess,mask,boxes,tracking
        if not excess:
            break
    if answer is None:
        raise NoFit("沿线排字会叠笔")
    _,mask,boxes,tracking=answer
    result["spacing"]=round(float(tracking/ratio),4)
    result["placed"] = [dict(box=[x,y,r-x,b-y],angle=a,cross=round(float(s),3))
                        for (x,y,r,b),a,s in zip(boxes,angles,scale)]
    return mask,""
