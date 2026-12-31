"""Read-only proof navigation for versioned workspaces. Keep blind reads on one side."""
from io import BytesIO
import base64,json,re
from PIL import Image,ImageDraw,ImageFont
import desk_review as r

def resolve(ws,key,op):
    r.ensure(re.fullmatch(r"[0-9a-f]{32}",ws.session),"仅限独立校对会话。")
    index=r.read(ws,r.INDEX)
    side=0 if ws.role==r.ROLES[0] else 1
    short=re.fullmatch(r"([0-9]{1,3})(?:/(原稿|成图|清底))?",key) if op in ("view","size") else None
    if short:
        n=r.page_no(short[1])
        src=index.get(n)
        r.ensure(src and src in ws.scope and f"交付/zh-cn/{n}.jpg" in ws.scope,"页号不在本批授权内。")
        which={"原稿":0,"成图":1,"清底":2}.get(short[2],side)
        key=[src,f"交付/zh-cn/{n}.jpg",f"工程/{n}-clean.png"][which]
    r.ensure(key in ws.scope,"仅限本次获准的页面。也可直接填交付页号，如 003。")
    for n,src in index.items():
        paths=[src,f"交付/zh-cn/{n}.jpg",f"工程/{n}-clean.png",f"工程/{n}.json"]
        if key not in paths:continue
        r.ensure(paths[0] in ws.scope and paths[1] in ws.scope,"本页缺少完整授权。")
        if op=="size":return key
        memo=f"校对台账/过程/{ws.session}/{n}.json"
        r.ensure(ws.path(memo).is_file(),f"请先用 blind 读交付第 {n} 页。")
        state=r.read(ws,memo)
        allowed=state.get("step")=="compare" or (state.get("step")=="blind" and op=="view" and key==paths[side])
        r.ensure(allowed,"盲读期间只能放大本岗刚看到的页面。先用 compare 交回观察，再核对另一侧。")
        actual=r.files(ws,n,src)
        r.ensure(key in actual and set(actual)<=set(ws.scope) and r.same_version(state.get("hashes"),r.stamp(ws,actual)),
                 "审校期间页面有变，请对新图重新 blind。")
        return key
    raise r.ReviewError("请按交付页号和派工列表核对图片路径。")

_REGIONS=("左上","中上","右上","左中","居中","右中","左下","中下","右下")

def region_box(region,size):
    """A half-width, half-height view. Adjacent presets overlap by half a window."""
    r.ensure(isinstance(region,str) and region in _REGIONS,"region 选一个位置："+"/".join(_REGIONS)+"。")
    row,col=divmod(_REGIONS.index(region),3)
    width,height=size
    w,h=(width+1)//2,(height+1)//2
    return [(width-w)*col//2,(height-h)*row//2,w,h]

def crop_hint(box,size):
    x,y,w,h=box
    a,b=size
    extra=""
    if 0<=x<a and 0<=y<b and w>0 and h>0:
        extra=f"。保持左上角时，最大宽高为 {a-x}×{b-y}"
    return f"裁框超出 {a}×{b} 原图。box 填 [左,上,宽,高]，右、下两项要先减去左、上"+extra+"。"

def _ids(view,risks):
    x,y,w,h=view
    # One close-up may cover several defects. A tiny fragment or a full-page overview does not count.
    for i,risk in enumerate(risks,1):
        l,t,a,b=risk["box"]
        iw=min(l+a,x+w)-max(l,x)
        ih=min(t+b,y+h)-max(t,y)
        if iw>=a*.95 and ih>=b*.95 and w<=max(680,a*1.2) and h<=max(950,b*1.2):yield i

def remaining(state,risks):
    seen=set(state.get("seen",[]))
    return [i for i in range(1,len(risks)+1) if i not in seen]

def spot(ws,paths,body,state,risks):
    # Preview at most three regions in one tool call. Each strip keeps original, clean and final at identical scale.
    from desk_geometry import rectangle
    with Image.open(ws.path(paths[0])) as im:size=im.size
    todo=remaining(state,risks)
    raw=body.strip()
    if not raw or raw=="next":
        r.ensure(todo,"没有待看的提示。可用 [左,上,宽,高] 放大任意区域。")
        chosen=todo[:3]
    elif raw.isdigit() and len(raw)<=6:chosen=[int(raw)]
    else:
        try:value=json.loads(raw)
        except (ValueError,TypeError):raise r.ReviewError("spot 填提示序号、next 或 [左,上,宽,高]。") from None
        if type(value)==dict and set(value)=={"ids"}:
            chosen=value["ids"]
        else:
            r.ensure(type(value)==list and len(value)==4 and all(type(v)==int for v in value),"裁框要用 [左,上,宽,高] 四个整数。")
            try:rectangle(value,*size)
            except ValueError:raise r.ReviewError(crop_hint(value,size)) from None
            image=r.magnify(ws,paths,value)
            return image,sorted(set(state.get("seen",[]))|set(_ids(value,risks)))
    r.ensure(type(chosen)==list and 1<=len(chosen)<=3 and all(type(i)==int and 1<=i<=len(risks) for i in chosen),
             f"请填 signals 的风险序号（1 至 {len(risks)}），可填 next 顺序查看。")
    chosen=list(dict.fromkeys(chosen))
    seen=set(state.get("seen",[]))
    rows=[]
    for i in chosen:
        rect=risks[i-1]["box"]
        image=r.magnify(ws,paths,rect)
        seen.update(_ids(rect,risks))
        if len(chosen)==1:return image,sorted(seen)
        row=Image.open(BytesIO(base64.b64decode(image.split(",",1)[1])))
        row.load()
        rows.append((i,row))
    width=max(190,max(row.width for _,row in rows))
    out=Image.new("RGB",(width,sum(row.height+27 for _,row in rows)),"#293039")
    draw=ImageDraw.Draw(out);y=0
    for i,row in rows:
        draw.text((8,y+4),f"#{i}   JP / CLEAN / ZH",font=ImageFont.load_default(size=16),fill="white")
        out.paste(row,((width-row.width)//2,y+27))
        y+=row.height+27
    b=BytesIO();out.save(b,format="JPEG",quality=96,subsampling=0)
    return "data:image/jpeg;base64,"+base64.b64encode(b.getvalue()).decode("ascii"),sorted(seen)

def report(state,risks,flags):
    todo=remaining(state,risks)
    rows=[f'{i}. '+("重点 " if d.get("critical") else "")+d["what"]+" "+str(d["box"]) for i,d in enumerate(risks,1)]
    if risks:
        note="可选放大 "+",".join(map(str,todo[:18]))+"。spot 填 next 每次至多 3 处。" if todo else "本页提示位置已全部展示。"
        rows=rows[:1]+[note+"依据原图和实际成图判断，工具提示不计入待修项。"]+rows[1:]
    return "\n".join(rows+flags)[:3600] or "无自动提示，仍需看图。"
