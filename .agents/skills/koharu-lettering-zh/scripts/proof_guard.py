"""Verification receipts for a typesetter's own font sample, never for a book reader."""
import hashlib, io, json, re
from contextlib import redirect_stdout
from desk_review import ensure, read, save, digest, ReviewError

CAPS = "校对台账/工具版本.json"
def grant_key(ws, key):
    ensure(re.fullmatch(r"[a-f0-9]{32}", ws.session) and re.fullmatch(r"工作台校样/[\w-]{1,60}\.html", key),
           "仅限本次嵌字会话生成的选字页。")
    return "校对台账/选字核验/" + ws.session + "/" + hashlib.sha256(key.encode()).hexdigest() + ".json"

def summary(ws, key):
    grant = grant_key(ws, key)
    ensure(ws.path(grant).is_file(), "本次嵌字只可核验自己生成的选字页。既有校样由主编核对。")
    receipt = read(ws, grant)
    ensure(receipt["path"] == key and receipt["hash"] == digest(ws, key)
           and receipt["spec"] == digest(ws, receipt["config"])
           and all(k in ws.scope for k in receipt["files"]), "选字页版本已改变，请主编核对。")
    return f'已核对本次选字页，{receipt["groups"]} 组，{receipt["samples"]} 个样本。请交主编等待选字回执。'

def specimen(ws, key, body, fonts):
    import specimen as builder
    from desk_access import proof_samples
    ensure(re.fullmatch(r"[\w-]{1,60}\.html", key), "选字页 path 只填新文件名，如 选字01.html，不带目录、空格或点号。")
    target = "工作台校样/" + key
    config = "工程/选字-" + key[:-5] + ".json"
    if ws.path(target).exists():
        if ws.role == "嵌字" and ws.session and ws.path(grant_key(ws, target)).is_file():
            return target + " 已存在，本次未重写。"+summary(ws, target)+" 如需修改，请使用新文件名。"
        raise ReviewError("该选字页已存在。请核对上次结果，修订请改用新文件名。")
    ensure(not ws.path(config).exists(), "此名称已有选字工程。请换用新文件名。")
    cfg = json.loads(body)
    if isinstance(cfg,dict) and "reuse" in cfg:
        old=cfg["reuse"]
        ensure(set(cfg)=={"reuse"} and isinstance(old,str) and
               re.fullmatch(r"(?:工作台校样/)?[\w-]{1,60}\.html",old),
               '请仅填 {"reuse":"选字01.html"}，新校样用另一文件名。')
        old=old.removeprefix("工作台校样/")
        source="工程/选字-"+old[:-5]+".json"
        ensure(ws.path("工作台校样/"+old).is_file() and ws.path(source).is_file(),
               "未找到同名的选字校样及样本记录，请核对文件名。")
        # Pass the original observations through the normal scope/size checks.
        # Never replay executable HTML, old font paths or the previous book key.
        prior=read(ws,source)
        ensure(isinstance(prior,dict),"原选字记录格式不完整。")
        cfg={k:prior.get(k) for k in ("title","groups")}
    def text(v):
        return isinstance(v,str) and bool(v.strip())
    ensure(isinstance(cfg,dict) and text(cfg.get("title")) and isinstance(cfg.get("groups"),list)
           and 1 <= len(cfg["groups"]) <= 7, "请填 title 和 1 至 7 组 groups。")
    inputs=[]
    originals=set(read(ws,"校对台账/页序.json").values())
    for i, group in enumerate(cfg["groups"],1):
        hint=f"第 {i} 组"
        ensure(isinstance(group,dict) and text(group.get("name")) and text(group.get("cue")),hint+"需要 name 和 cue。")
        ensure(isinstance(group.get("samples"),list) and 1<=len(group["samples"])<=3,hint+"的 samples 需要 1 至 3 个样本。")
        flag=group.get("optional",False)
        ensure(type(flag)==bool and not (i==1 and flag),hint+"的 optional 必须为布尔值，首组不能可选。")
        for n,sample in enumerate(group["samples"],1):
            at=f"{hint}第 {n} 处"
            ensure(isinstance(sample,dict) and type(sample.get("page"))==int and sample["page"]>=1,at+"的 page 从 1 开始，填整数。")
            name=sample.get("file")
            ensure(text(name),at+"缺少 file，请用派工单中的原图文件名。")
            name=sample["file"]=name.removeprefix("原稿/")
            path="原稿/"+name
            ensure(path in originals and ws.allowed(path),at+"需要本次获准的正文原图。请查实际文件名和扩展名，缺页请主编补派。")
            inputs.append(path)
            ensure(text(sample.get("caption")),at+"请在 caption 填写原文。")
            if "zh" in sample or "use" in sample or "demo" not in group:
                ensure(text(sample.get("use")) and text(sample.get("zh")) and
                       re.fullmatch(r"[^/\r\n]{1,5}(/[^/\r\n]{1,5})?",sample["zh"].strip()),
                       at+"请填写 use 和 zh，试字每列 1 至 5 字，最多两列，中间用 /，例如 这样/就好。")
            rect=sample.get("box")
            ensure(isinstance(rect,list) and len(rect)==4 and all(type(z)==int for z in rect),
                   at+"的 box 请填四个整数 [左,上,宽,高]。")
            x,y,w,h=rect
            width,height=ws.image(path).size
            ensure(min(x,y)>=0 and 8<=min(w,h) and max(w,h)<=3200 and x+w<=width and y+h<=height,
                   at+f"的原图为 {width}×{height}，收到 {rect}。请按原图像素填写 [左,上,宽,高]，宽高各 8 到 3200。"+
                   (f"保持左上角时，宽最多 {min(3200,width-x)}，高最多 {min(3200,height-y)}。" if 0<=x<=width-8 and 0<=y<=height-8 else "请重新核对左上角。"))
    cfg["fonts"]=list(fonts)
    ensure(cfg["fonts"],"当前工作区找不到可用的试排字体。")
    from tempfile import TemporaryDirectory
    from pathlib import Path
    # Do all validation in an isolated staging directory. A failed preview must not reserve the name.
    with TemporaryDirectory(dir=ws.path("临时",True)) as root:
        temp=Path(root)/"input.json"
        temp.write_text(json.dumps(cfg,ensure_ascii=False),encoding="utf8")
        preview=Path(root)/"sample.html"
        try:
            with redirect_stdout(io.StringIO()):
                builder.build(ws.path("原稿"),temp,preview,
                              renderer=lambda faces,groups:proof_samples(ws,faces,groups,fonts))
        except (ValueError,KeyError,TypeError,AttributeError) as exc:
            raise ReviewError("无法生成选字页。请统一各组格式，样本填写 file、page、box、caption、use 和 zh。") from exc
        ensure(not ws.path(config).exists() and not ws.path(target).exists(),"文件名刚被使用，请换用新名称。")
        ws.out(config,temp.read_bytes())
        ws.out(target,preview.read_bytes())
    if ws.role=="嵌字" and ws.session:
        save(ws,grant_key(ws,target),dict(path=target,hash=digest(ws,target),config=config,spec=digest(ws,config),
             files=sorted(set(inputs)),groups=len(cfg["groups"]),samples=len(inputs)))
    return target
