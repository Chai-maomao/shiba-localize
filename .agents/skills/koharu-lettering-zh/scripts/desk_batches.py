"""Prepare independent groups of assigned body pages. No book data outside each grant."""
from pathlib import PurePosixPath
from PIL import Image
import json,re
import desk_review as review
from desk_review import ensure

def groups(ws,body):
    ensure(ws.role=="汉化","派工仅限主编。")
    try:parts=json.loads(body)
    except ValueError:raise review.ReviewError("并行嵌字请按 batches 传两组文件。") from None
    ensure(type(parts)==list and len(parts)==2,"并行嵌字每次给两个独立批次。")
    index=review.read(ws,review.INDEX)
    sources={path:n for n,path in index.items()}
    busy=set()
    result=[]
    for files in parts:
        ensure(type(files)==list and 1<=len(files)<=64 and all(type(k)==str and k for k in files),"每批 files 填本批实际文件名。")
        ensure(len(set(files))==len(files),"同批 files 请勿重复。")
        numbers={sources[name] for name in files if name in sources}
        ensure(numbers and len(numbers)<=12,"每批派 1 至 12 张正文原稿，用 pages 查对应文件。")
        ensure(busy.isdisjoint(numbers),"两批原稿页号不能重叠。相连对白和共用字号仍应同批处理。")
        ensure(any(k.startswith("译稿/") for k in files),"嵌字必须提供本批定稿译文。")
        busy.update(numbers)
        meta=[]
        for k in files:
            file=ws.path(k)
            ensure(file.is_file(),"本批授权文件不存在，请按 list 与 pages 核对。")
            if k in sources:
                ensure(not ws.path(f"保留记录/{sources[k]}.json").exists(),"本批含已保留页，请按交付页序核对后重派。")
                with Image.open(file) as im:meta.append(f"{sources[k]}  {k}  {im.width}×{im.height}")
            elif k.startswith(("译稿/","用户反馈/")):
                ensure(file.suffix.lower() in (".txt",".md",".json"),"译稿及回执授权只允许本批的 TXT、Markdown 或 JSON。")
            else:
                match=re.fullmatch(r"(?:工程/([0-9]{3})(?:\.json|-clean\.png)|交付/zh-cn/([0-9]{3})\.jpg)",k)
                ensure(match and (match[1] or match[2]) in numbers,"仅能同时授权本批正文页的工程或成图。")
        result.append(dict(pages=sorted(numbers),meta=sorted(meta)))
    return json.dumps(result,ensure_ascii=False)

LETTERING_START = "嵌字专家首次接手本书，开工先通读 流程/references/清底与嵌字.md 全文一次。同一会话续做或返修按需回查，无需报告阅读进度。"


def lettering_tools(tools):
    """A compact operations card. Leave visual examples in the optional handbook."""
    rows = [
        LETTERING_START,
        "按定稿、原稿和选字回执落字，保护手调和保留区域。版式以实际成图为准，偏离示例不退稿。工具参数按需查 流程/工具.md。",
        '用 letter 出图，path 如 原稿/001.jpg，body 如 {"page":1,"erase":[[20,30,42,110]],"layers":[{"text":"你好","box":[20,30,42,110],"font":"黑体","size":30}]}。page 可省略，按原图映射正文页号。矩形为 [左,上,宽,高]。protect 锁定保留区。',
        "measure 用同样参数只试排。erase 可用矩形或带 box 的选区对象，mode 可选 auto、ink、box、wide。已有工程可用 measure 的 inspect 查版本并局部修改，保留其他内容。",
        "按需用 list 字体 查字面。真缺字按手册用 measure 字体 试补，再用 letter 字体 备份并覆盖原工作字面。看 工程/001-clean.png 与 交付/zh-cn/001.jpg。提示可供复看，实际问题先自行处理，改词等需要判断的交主编。"
    ]
    if "sourceKana" in tools:
        rows.append("拟声需要量原字时可用 measure 的 directions，按需提供 sourceBox、sourceKana。保留手排可用 flow=manual。")
    return "\n".join(rows)


def entries(ws):
    """Combine the installed rules for a single role, without pulling in other roles' briefs."""
    def load(name):return ws.path("流程/"+name+".md").read_text(encoding="utf-8-sig").strip()
    manual=load("SKILL")
    tools=load("工具")
    shared=manual.partition("## 主编")[0]
    for role in ("初译","嵌字"):
        base="\n".join(s for s in shared.splitlines() if not s.startswith(("|","name:","description:","---","# 漫画")) or s.startswith("| "+role+" |"))
        commands=lettering_tools(tools) if role=="嵌字" else "\n".join(s for s in tools.splitlines() if s.startswith("- list "))
        parts=[base.strip(),"## 本岗工具","路径从本书根目录起算，使用 / 分隔。op、path、body 都是字符串，未用项填空串。只用本次授权文件。",commands]
        if role=="嵌字":
            parts.append("如尚未选字，另读 流程/references/选字与试样.md，用 specimen 做校样。已确认的方案直接沿用。")
        else:parts.append(load("references/译文与人物依据"))
        parts.append("换泡或接句拿不准时可查 流程/references/断句与口吻.md。最终只返回本批页码、回稿路径及待核项。")
        ws.out("流程/"+role+"入口.md",("\n\n".join(parts)+"\n").encode("utf8"))
