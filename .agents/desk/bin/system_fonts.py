"""Render public Windows font faces in memory with GDI. No font extraction or installation."""
from ctypes import (WinDLL, WINFUNCTYPE, Structure, POINTER, c_wchar, c_wchar_p, c_void_p,
                    c_byte, c_ubyte, c_long, c_int, c_uint, c_uint16, byref, create_unicode_buffer,
                    string_at, c_ssize_t)
from functools import lru_cache
from contextlib import contextmanager
from PIL import Image
import re, struct
gdi=WinDLL("gdi32")
H=c_void_p
def win(name,ret,*args):
    cb=getattr(gdi,name)
    cb.argtypes=args;cb.restype=ret
    return cb
class LogFont(Structure):
    _fields_=[("height",c_long),("width",c_long),("escape",c_long),("orientation",c_long),("weight",c_long),
              ("italic",c_ubyte),("underline",c_ubyte),("strike",c_ubyte),("charset",c_ubyte),("out",c_ubyte),
              ("clip",c_ubyte),("quality",c_ubyte),("pitch",c_ubyte),("family",c_wchar*32)]
create=win("CreateCompatibleDC",H,H)
drop=win("DeleteDC",c_int,H)
createfont=win("CreateFontIndirectW",H,POINTER(LogFont))
select=win("SelectObject",H,H,H)
delete=win("DeleteObject",c_int,H)
fontname=win("GetTextFaceW",c_int,H,c_int,c_wchar_p)
indices=win("GetGlyphIndicesW",c_uint,H,c_wchar_p,c_int,POINTER(c_uint16),c_uint)
bitmap=win("CreateDIBSection",H,H,H,c_uint,POINTER(H),H,c_uint)
transparent=win("SetBkMode",c_int,H,c_int)
color=win("SetTextColor",c_uint,H,c_uint)
draw=win("TextOutW",c_int,H,c_int,c_int,c_wchar_p,c_int)
flush=win("GdiFlush",c_int)
ENUM=WINFUNCTYPE(c_int,POINTER(LogFont),H,c_uint,c_ssize_t)
enumerate_fonts=win("EnumFontFamiliesExW",c_int,H,POINTER(LogFont),ENUM,c_ssize_t,c_uint)

@contextmanager
def using_face(name,size):
    if len(name)>31:raise ValueError("font name")
    dc=create(None)
    font=old=None
    try:
        req=LogFont(height=-size,weight=400,charset=1,quality=4,clip=16,family=name)
        font=createfont(byref(req))
        old=select(dc,font) if font and dc else None
        actual=create_unicode_buffer(64)
        if not old or not fontname(dc,len(actual),actual) or actual.value.casefold()!=name.casefold():
            raise ValueError("font not available")
        yield dc
    finally:
        if old:select(dc,old)
        if font:delete(font)
        if dc:drop(dc)

def supported(dc,txt):
    chars="".join(sorted({c for c in txt if ord(c)<65536}))
    if not chars:return set()
    data=(c_uint16*len(chars))()
    if indices(dc,chars,len(chars),data,1)!=len(chars):return set()
    return {char for char,ix in zip(chars,data) if ix not in (0,0xffff)}

def enumerate_names():
    names=set()
    @ENUM
    def collect(logfont,metrics,kind,param):
        name=logfont.contents.family.strip()
        if name and not name.startswith("@") and not re.search(r'[\x00-\x1f<>:|/\\*?"]',name):names.add(name)
        return 1
    dc=create(None)
    try:
        request=LogFont(charset=1)
        enumerate_fonts(dc,byref(request),collect,0,0)
    finally:drop(dc)
    found=[]
    for name in sorted(names):
        try:
            with using_face(name,32) as handle:
                if supported(handle,"字体漢語中你好畫漫画"):found.append(name)
        except (ValueError,OSError):continue
    return found

def raster(name,size,text,vertical=True,angle=0):
    from desk_review import ReviewError
    lines=text.split("\n")
    glyphs={}
    side=3*size+8
    try:
        with using_face(name,size) as dc:
            vertical_forms=dict(zip("，。！？（）「」『』：；…—","︐︒︕︖︵︶﹁﹂﹃﹄︓︔︙︱"))
            available=supported(dc,text+"".join(vertical_forms.values()))
            miss="".join(sorted({ch for ch in text if not ch.isspace() and ch not in available}))
            buf=H()
            header=struct.pack("<IiiHHIIiiII",40,side,-side,1,32,0,0,0,0,0,0)
            dib=bitmap(dc,header,0,byref(buf),None,0)
            if not dib:raise ValueError()
            old=select(dc,dib)
            try:
                from ctypes import memset
                transparent(dc,1);color(dc,0xFFFFFF)
                for value in set(text):
                    if value.isspace() or value not in available:continue
                    ch=vertical_forms.get(value,value) if vertical else value
                    if ch not in available:ch=value
                    memset(buf,0,side*side*4)
                    if not draw(dc,size,size,ch,1):raise ValueError()
                    flush()
                    tile=Image.frombytes("RGB",(side,side),string_at(buf,side*side*4),"raw","BGRX").getchannel("B")
                    if tile.getbbox():glyphs[value]=tile.crop(tile.getbbox())
            finally:
                select(dc,old);delete(dib)
    except (ValueError,OSError):
        raise ReviewError("Windows 未提供所选字面，请重新激活字体并刷新。") from None
    gap=round(size*1.18)
    w,h=gap*len(lines),size*max(map(len,lines))
    if not vertical:w,h=h,w
    if w*h>16_000_000:raise ReviewError("当前字层过大，请分段。")
    result=Image.new("L",(w+2*size,h+2*size))
    for i,line in enumerate(lines):
        for j,c in enumerate(line):
            x,y=(w-(i+.5)*gap,(j+.5)*size) if vertical else ((j+.5)*size,(i+.5)*gap)
            glyph=glyphs.get(c)
            if glyph is None:continue
            xy=(round(x+size-glyph.width/2),round(y+size-glyph.height/2))
            result.paste(255,(*xy,xy[0]+glyph.width,xy[1]+glyph.height),glyph)
    if angle:result=result.rotate(angle,expand=True,resample=Image.Resampling.BICUBIC)
    return (result.crop(result.getbbox()) if result.getbbox() else Image.new("L",(size,size))),miss
