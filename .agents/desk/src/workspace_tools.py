"""Trusted adapter for isolated Codex workspaces. No command or arbitrary import tool."""
import base64, hashlib, io, json, os, re, shutil, stat, sys
from pathlib import Path
from uuid import uuid4
from PIL import Image
BIN=Path(__file__).resolve().parent
SKILLS=BIN.parents[1]/"skills"
TOOLS=SKILLS/"koharu-lettering-zh"/"scripts"
sys.path[:0]=[str(BIN),str(TOOLS)]
import desk_review as review
import desk_access as access
import desk_sheets as sheets
import proof_guard
TEXT={".txt",".json",".md"}
IMAGE={".png",".webp",".jpg",".jpeg",".bmp",".tif",".tiff"}
ROLES={"初译","嵌字","原文校对","版面校对"}
FONTS={"黑体":"simhei.ttf","宋体":"simsun.ttc","微软雅黑":"msyh.ttc","楷体":"simkai.ttf","沐瑶软笔手写体 本机修订03":"MuyaoSoftbrush-Local03.ttf"}
class Denied(Exception):pass
def need(ok):
    if not ok:raise Denied()

def safe(p):
    st=p.lstat()
    need(not st.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    need(stat.S_ISDIR(st.st_mode) or (stat.S_ISREG(st.st_mode) and st.st_nlink==1))
    return p

class Workspace:
    def __init__(self,path,role,scope=None,session=""):
        self.native=False
        self.session=session
        self.root=Path(path)
        self.role=role
        self.scope=scope or []
        self.branch=next((f for f in self.scope if isinstance(f,str) and re.fullmatch(r"回稿/嵌字/批次-[0-9a-f]{32}",f)),None) if role=="嵌字" else None
        need(role in ROLES|{"汉化","整理","分段","收尾"})
        need(self.root.is_absolute() and self.root==self.root.resolve(strict=True))
        for v in [*reversed(self.root.parents),self.root]:safe(v)
        need(self.root.name=={"整理":"A","分段":"S","收尾":"收尾"}.get(role,"汉化工作区"))
        self.local_part=self.root.name=="汉化工作区" and self.root.parents[2].name in ("对象一","对象二")
    def native_scope(self):
        """CLI teammates share the book. Page IDs and proof hashes still come from the ledger."""
        self.native=True
        if self.role not in ROLES:return
        files=set()
        plans=self.path("工程")
        present={p.name for p in plans.iterdir() if p.is_file() and not p.is_symlink()} if plans.is_dir() else set()
        for no,source in review.read(self,review.INDEX).items():
            files.update((source,f"交付/zh-cn/{no}.jpg"))
            # Kept and still-in-progress pages have no editable project to compare against.
            for name in (no+".json",no+"-clean.png"):
                if name in present:files.add("工程/"+name)
        if self.role in {"初译","嵌字"}:
            if self.study:
                for tag,item in review.read(self,sheets.INDEX).items():
                    files.update((item["source"],sheets.paths(tag)[0]))
            for folder in ("译稿","用户反馈"):
                base=self.path(folder)
                if base.is_dir():
                    files.update(folder+"/"+p.name for p in base.iterdir() if p.is_file() and not p.is_symlink())
        self.scope=sorted(files)
    def path(self,relative,mkdir=False):
        if relative=="." or relative=="":return self.root
        need(isinstance(relative,str) and len(relative)<=220)
        p=self.root
        for part in relative.split("/"):
            need(part and not part.startswith(".") and part==part.strip() and not part.endswith(".")
                and not re.search(r'[~\\/:*?"<>|\x00-\x1f]',part) and not (os.path.isreserved(part) if hasattr(os.path,"isreserved") else Path(part).is_reserved()))
            p=p/part
            if os.path.lexists(p):safe(p)
            elif mkdir:
                p.mkdir(exist_ok=True)
                # Two independent workers can create the common parent at the same instant.
                need(stat.S_ISDIR(safe(p).stat().st_mode))
        need(p.resolve().is_relative_to(self.root))
        return p
    @property
    def study(self):
        return self.role!="整理" and self.path(sheets.INDEX).is_file()
    def allowed(self,key,write=False):
        if self.role=="分段":
            return key=="待确认.txt" or not write and key.split("/")[0] in ("原稿","附页","附页位置.txt","对象.txt","答复.txt")
        if self.role=="收尾":
            return key=="待确认.txt" or not write and key.split("/")[0] in ("合稿清单.txt","原文件名.txt","对象一","对象二","答复.txt")
        if self.native and self.role=="汉化" and "/" not in key and key.lower().endswith(".md"):
            # Codex may keep a short project note beside the manuscript directory.
            return key.casefold() not in {"agents.md","agents.override.md","skill.md"}
        if self.native and self.role in ROLES and not write and key.split("/")[0] in ("流程","回稿","译稿","原稿","用户反馈","工作台校样","工程","字体","交付","临时"):
            return True
        if self.role=="汉化" and write and (key==sheets.FOLDER or key.startswith(sheets.FOLDER+"/")) and self.study:
            return False
        top=key.split("/")[0]
        if self.role=="整理":
            return (key in ("人物.md","待确认.txt") or (not write and top in ("原稿","avatars","答复.txt")))
        if self.role in ROLES:
            if self.role=="嵌字" and not write:
                if key=="字体" or key in {"字体/"+f for f in FONTS.values()}:return True
                if key in ("工程","交付","交付/zh-cn"):return True
                page=re.fullmatch(r"(?:工程/([0-9]{3})(?:\.json|-clean\.png)|交付/zh-cn/([0-9]{3})\.jpg)",key)
                if page and self.path(review.INDEX).is_file():
                    n=page[1] or page[2]
                    if review.read(self,review.INDEX).get(n) in self.scope:return True
            if self.branch and top=="回稿":
                return key.startswith(self.branch+"/") or (not write and key==self.branch)
            if top=="回稿":return key.startswith("回稿/"+self.role+"/") or (not write and key=="回稿/"+self.role)
            return not write and (top=="流程" or key in self.scope or any(k.startswith(key+"/") for k in self.scope))
        return top in ("工程","临时","译稿","归档","交付","待确认.txt","开工说明.txt","验收.txt") or (
            not write and top in ("原稿","流程","用户反馈","答复.txt","回稿","工作台校样","字体"))
    def out(self,key,blob):
        p=self.path(key)
        self.path(str(p.parent.relative_to(self.root)).replace("\\","/"),True)
        temp=p.with_name("."+uuid4().hex+".tmp")
        with temp.open("xb") as f:f.write(blob)
        os.replace(temp,p)
    def image(self,key):
        if self.role=="收尾":
            from desk_parts import material
            p=material(self,key)
        else:p=self.path(key)
        need(p.suffix.lower() in IMAGE and p.stat().st_size<268435456)
        with Image.open(p) as im:
            need(im.format in {"PNG","JPEG","WEBP","BMP","TIFF"} and im.width*im.height<=85000000)
            return im.convert("RGB")
    def contact_sheet(self,key,cfg):
        from PIL import ImageDraw,ImageFont
        extra=cfg["also"]
        need(self.role in ("整理","汉化","初译","嵌字","分段","收尾"))
        review.ensure(isinstance(extra,list) and len(extra)<=6 and "box" not in cfg,"also 是额外页的路径数组，含首张至多 6 页，不同时传 box。")
        need(all(isinstance(k,str) for k in extra))
        extra=[key.rpartition("/")[0]+"/"+v if re.fullmatch(r"[0-9]{3}(?:-clean)?\.[a-zA-Z]+",v) else v for v in extra]
        paths=list(dict.fromkeys([key]+extra))
        review.ensure(1<=len(paths)<=6,"含首张在内每批最多 6 页，请分批调用。")
        need(all(isinstance(v,str) and re.fullmatch(r"(?:(?:原稿|附页|对象一|对象二)/[0-9]{3}\.[a-zA-Z]+|工程/[0-9]{3}-clean\.png|交付/zh-cn/[0-9]{3}\.jpg)",v) and self.allowed(v) for v in paths))
        width=cfg.get("width",510)
        review.ensure(type(width)==int and 240<=width<=2600,"缩略图 width 需为整数，建议 510。")
        width=min(820,width)
        cols=3 if len(paths)>4 else 2
        height=round(width*1.44)
        result=Image.new("RGB",(cols*(width+6),((len(paths)+cols-1)//cols)*(height+30)),"#242424")
        draw=ImageDraw.Draw(result)
        font=ImageFont.load_default(size=18)
        for i,name in enumerate(paths):
            im=self.image(name)
            im.thumbnail((width,height),Image.Resampling.LANCZOS)
            x=(i%cols)*(width+6)+3
            y=(i//cols)*(height+30)
            label=("source " if name.startswith("原稿/") else "clean " if name.startswith("工程/") else "print ")+name.split("/")[-1]
            draw.text((x+3,y+1),label,fill="white",font=font)
            result.paste(im,(x+(width-im.width)//2,y+25))
        buf=io.BytesIO();result.save(buf,format="JPEG",quality=91)
        review.mark_preview(self,paths)
        return "data:image/jpeg;base64,"+base64.b64encode(buf.getvalue()).decode("ascii")

    def init(self):
        need(self.role=="汉化")
        review.setup(self)
        import ink_flow
        flow_enabled=ink_flow.active(self)
        source=SKILLS/"shiba-localize"
        for p in [source/"SKILL.md",source/"工具.md",*(source/"references").glob("*.md")]:
            safe(p)
            content=p.read_bytes()
            if self.study and p.name in ("SKILL.md","工具.md") and p.parent==source:
                text=content.decode("utf-8-sig")
                if p.name=="SKILL.md":
                    intro="1. 首次读图前向用户说明能力范围。随时可用 pages 查正文页序、sheets 查附页。主编用 reading 和 view 通读整本合刊，按 流程/工具.md 的「资料附页」用 sheet_text 译完全部 S 页，交嵌字岗完成并核对后制作正文。核对封面、跨页、分话、封底和已存用户反馈。保留用户改动。"
                    text=re.sub(r"(?m)^1\. (?:首次读图前只向用户回答|先用 pages 获取交付正文页序).*",intro,text)
                if p.name=="工具.md":text=text.rstrip()+"\n\n"+safe(source/"资料附页.md").read_text(encoding="utf-8-sig")
                content=text.encode("utf8")
            if p.name=="工具.md" and self.path(proof_guard.CAPS).is_file():
                content=content.replace("校对专用 dispatch，path 填原文校对或版面校对".encode(),"校对用 dispatch，path 优先填双岗校对，单独复核可填原文校对或版面校对".encode())
                content+='\n- 嵌字用 measure 查看已出图页面的局部修改编号。原稿 path 不变，body 用 {"page":1,"inspect":true}，取 base 和从 1 开始的序号。若有 next，下一次加 start 指定该序号。返修可用 measure 试排，再用 letter 提交局部修改，如 {"page":1,"base":"返回的版本号","patch":{"layers":{"2":{"text":"修改文字"}},"erase":{"1":[30,40,50,60]}}}。只传变化字段。erase、protect 可用 "+" 键追加数组，protect 只填矩形，增删文字层或删除矩形仍用整页方案。提交后旧 base 失效。\n'.encode("utf8")
                content=content.replace("重做同页须保留完整方案".encode(),"返修可按编号局部修改，未指定的内容保持原样".encode())
                content+="\n双岗校对会并行独审本批成图，按文件版本跳过仍然有效且无问题的回执。返回两岗实际记录，无需立刻重复查询。修订后再按原页号派工。若同页反复返修，先推进其他已定稿的独立页，再汇总两岗意见，按具体位置局部修正，保留已核对的部分。\n".encode("utf8")
                content+="\n嵌字岗可在同一会话用 read 核验自己生成的选字 HTML，返回组数和样本数。已成功生成的文件无需反复提交。正式阅读校样由主编核对。\n".encode("utf8")
            if self.path(proof_guard.CAPS).is_file():
                if p.name=="SKILL.md":
                    content=content.replace("分开派原文独审与版面独审".encode(),"派双岗校对，同时进行原文和版面独审".encode())
                elif p.name=="独立校对.md":
                    text=content.decode("utf-8-sig")
                    text=text.replace("先认读关键位置、字序和边缘小字。","先认读关键位置、字序和边缘小字。刚读过的一侧可用 view 加页号看局部，body 如 {\"region\":\"右上\"}，可选左上/中上/右上、左中/居中/右中、左下/中下/右下。精确裁框才需要 size 查宽高。另一侧在 compare 之后开放，view 可填 003/原稿、003/成图 或 003/清底。")
                    text=text.replace("用 spot，body 填提示序号","用 spot，body 填 next 顺序查看每批至多 3 处，或填提示序号")
                    content=text.encode("utf8")
                elif p.name=="工具.md":
                    content=content.replace("erase 是原图坐标下要清除的矩形".encode(),"erase 填原图坐标下的选区".encode())
                    content+='\n- 嵌字用 letter 或 measure 时，erase 可逐处混用矩形 [左,上,宽,高] 和选区对象。纯白对白泡、旁白框通常用矩形，包含字间空隙和标点，框线留在选区外。拟声、灰底或跨线字可用 {"box":[36,80,208,95],"mode":"auto"}。可指定 box 整框、ink 沿字、wide 大框整区推理。ink 可加 polarity 为 dark 或 light，pad 为 0 至 12 的外扩像素，外扩限于框内。box 或 wide 可加 write 多边形，例如 {"box":[30,40,120,90],"mode":"wide","write":[[41,46],[134,54],[111,116],[40,108]]}，填原图绝对坐标。框内交 LaMa，只有多边形内写回。protect 最优先。measure 返回对象选区的策略和中文覆盖率，patch.erase 按编号替换整个选区对象。\n'.encode("utf8")
                    content+='\n- 嵌字用 measure，path 和 body 与 letter 相同。只量字，不清底、不出图、不改工程。窄泡、跨泡或斜排拿不准时按需试排。原日文所有列的字迹范围填 sourceBox，sourceSize 按原图实际字身像素填写，不要写等级或序号。清底框 erase 和译文落字框 box 分别测量。protect 保护的原符号不清除，中文与描边也必须避让。核对整列外侧、首尾和点列，检查提示时不要误擦原画。\n'.encode("utf8")
                    content+='\n正文已定译、选字后，两组独立页可以一次 dispatch，path 填嵌字，body 如 {"batches":[{"task":"制作第一组，沿用确认方案","files":["原稿/001.jpg","译稿/第一组.md","用户反馈/选字.json"]},{"task":"制作第二组，沿用确认方案","files":["原稿/006.jpg","译稿/第二组.md","用户反馈/选字.json"]}]}。每组列出完整原稿、实际定稿和所需回执。页号不能重叠，同一句、跨页或字号互相依赖时不要拆。只有一组时沿用普通派工。收到两批结果后核对成图，失败时只补缺页。\n'.encode("utf8")
            if flow_enabled:
                content=ink_flow.instructions(p.name,content)
            self.out("流程/"+p.relative_to(source).as_posix(),content)
        if self.native:
            import native_book
            native_book.install(self)
        elif self.path(proof_guard.CAPS).is_file():
            import desk_batches
            desk_batches.entries(self)
        for f in FONTS.values():
            src=Path(os.environ["WINDIR"])/"Fonts"/f
            if f=="MuyaoSoftbrush-Local03.ttf":
                import workspace_fonts
                src=workspace_fonts.WORKSPACE/workspace_fonts.FONT
                if not src.is_file() or not workspace_fonts.verified(safe(src),workspace_fonts.REVISED):continue
            dest=self.path("字体/"+f)
            if src.is_file() and not dest.exists():
                self.out("字体/"+f,src.read_bytes())
        return "OK"
    def body_number(self,key,data):
        """Original filenames are not delivery numbers when inserts are present."""
        review.ensure(isinstance(data,dict),"请填写本页参数。")
        if "page" in data:
            n=review.page_no(data["page"])
            review.original(self,n,key)
            return int(n)
        matches=[n for n,src in review.read(self,review.INDEX).items() if src==key]
        review.ensure(len(matches)==1,"该原图无法对应唯一正文页，请用 pages 核对原图。")
        return int(review.page_no(matches[0]))
    def accept_delivery(self,*,resuming=False):
        """Called by the host for a chief's final submission, never by package or preview."""
        need(self.role=="汉化")
        if resuming:
            review.finish(self,archive=True)
        else:
            self.use("review_finish","","")
        import cast_flow
        try:
            cast_flow.acceptance(self.root,create=True)
        except cast_flow.Fault as exc:
            raise review.ReviewError("验收.txt 已有不同内容或路径不可用，已保留原记录。请主编核对。",code="CHECK_C") from exc
        return "两岗校对记录与正文阅读包匹配，已登记主编验收。"
    def use(self,op,key,body):
        if self.role in ("分段","收尾"):
            from desk_parts import arrange,bind,material
            if self.role=="分段" and op=="arrange":return arrange(self,json.loads(body))
            if self.role=="收尾":
                if op=="bind":return bind(self,json.loads(body))
                if op=="read" and key=="原文件名.txt":
                    from cast_flow import load,thread_title
                    job=self.root.parents[1]
                    return thread_title(job,load(job)).split(" · ",1)[-1]
                if op=="list" and key.rstrip("/") in ("对象一","对象二"):
                    folder=material(self,key.rstrip("/"))
                    return "\n".join(key.rstrip("/")+"/"+f.name for f in sorted(folder.glob("*.jpg")))
            need(op in ("list","read","view","size","write"))
        if op=="dialogue":
            need(self.native and self.role in ("汉化","初译","嵌字"))
            from koharu_dialogue import dialogue
            return dialogue(self,body)
        if self.branch and op not in ("read","list","view","size","write","letter","measure"):
            raise review.ReviewError("本批只处理已定稿正文，选字另由主编安排。")
        if op=="list" and key.rstrip("/")=="字体" and self.role in ("嵌字","汉化") and body.lstrip().startswith("{") and access.modern(self):
            cfg=json.loads(body)
            if "text" in cfg:
                import fit_hint
                return fit_hint.font_coverage(self,access.current_faces(self,FONTS),cfg)
        if op in ("list","read") and self.role in ("汉化","嵌字") and key and (op=="list" or key.lower().endswith(tuple(access.EXTENSIONS))):
            rows=access.directory_query(self,key,FONTS,op=="read")
            if rows is not None:return rows
        if op=="list" and key.endswith("/") and not key.startswith("/"):key=key.rstrip("/")
        if op=="read" and body.strip() in ("{}","null"):body=""
        if op=="read" and body.lstrip().startswith("{"):
            data=json.loads(body)
            need(isinstance(data,dict) and set(data)<={"offset"})
            body=str(data.get("offset",0))
        if op in ("measure","letter") and key.rstrip("/")=="字体" and access.modern(self):
            if op=="letter" and not self.local_part and self.role=="汉化":
                review.require_read(self)
            from font_extend import workspace_call
            return workspace_call(self, FONTS, body, apply=op=="letter")
        if op in sheets.CONTROL:
            return sheets.handle(self,op,key,body,FONTS)
        if op in ("letter","measure") and self.role=="汉化" and not access.modern(self):
            raise Denied("本版主编没有试排和嵌字工具。请把页号、定稿和必要素材交给嵌字岗。")
        # Inventory and dry runs can guide the reading plan. They never count
        # as a viewed page or a completed sheet.
        production=(op in ("dispatch_scope","split_scope","review_plan","review_scope","review_finish","keep","specimen","letter","reader","package")
                    or op=="write" and key.split("/")[0] in ("译稿","工程","交付","验收.txt"))
        if production and not self.local_part and (self.role=="汉化" or self.role=="嵌字" and self.study):
            review.require_read(self)
            if self.study:sheets.require_complete(self,verify=op in ("review_finish","package","reader") or key=="验收.txt")
        if self.role in review.ROLES:
            if op in ("blind","compare","signals","spot","record"):
                return review.audit(self,op,key,body)
            if op in ("view","size","read") and not key.startswith("流程/"):
                if self.path(proof_guard.CAPS).is_file():
                    import review_zoom
                    key=review_zoom.resolve(self,key,op)
                elif op!="size":review.after_compare(self,key)
        if self.role=="汉化":
            if op=="reading" and (self.study or self.native):return review.reading(self)
            if op=="dispatch_scope":
                files=json.loads(body)
                originals=set(review.read(self,review.INDEX).values())
                review.ensure(all(not f.startswith("原稿/") or f in originals for f in files),"初译和嵌字只接收 pages 表内的正文，不能派发附页。")
                return "OK"
            if op=="pages":
                return "\n".join(f"{n} {key}" for n,key in review.read(self,review.INDEX).items())
            if op=="split_scope":
                need(access.modern(self))
                import desk_batches
                return desk_batches.groups(self,body)
            if op=="review_plan":
                need(access.modern(self))
                return review.plan_review(self,json.loads(body))
            if op=="review_scope":return review.scope(self,json.loads(body))
            if op=="reviews":return review.report(self,json.loads(body) if body else None,detail=bool(body))
            if op=="review_finish":
                review.finish(self,archive=True)
                return "两岗校对记录与正文阅读包匹配。"
            if op=="write" and key=="验收.txt" and body.removeprefix("\ufeff").strip()=="CHECKED":
                review.finish(self,archive=True)
        if op=="list":
            review.ensure(key in ("",".") or self.allowed(key),"目录未获授权。请从 list 的根目录（path 为空）查本岗可用文件。")
            entries=[]
            for p in sorted(self.path(key).iterdir()):
                name=p.relative_to(self.root).as_posix()
                try:
                    if self.allowed(name):
                        self.path(name)
                        entries.append(name+("/" if p.is_dir() else ""))
                except (Denied,OSError,ValueError):continue
            return "\n".join(entries)
        if op=="read":
            if self.role=="嵌字" and key.startswith("工作台校样/") and key.endswith(".html") and self.path(proof_guard.CAPS).is_file():
                return proof_guard.summary(self,key)
            review.ensure(self.allowed(key),"请检查本书相对路径。" if self.native else "本次派工没有这个相对路径。请核对本次文件清单，缺项由主编使用 dispatch 的 files 逐个授权。")
            p=self.path(key)
            if p.suffix.lower()==".html" and self.role=="汉化":
                return review.proof_summary(self,key)
            if self.native and self.role=="汉化" and re.fullmatch(r"交付/[^/]+\[中国翻訳\]\.zip",key):
                review.ensure(p.is_file(),"未找到该阅读包，请核对 package 返回的文件名。")
                count=review.finish(self,archive=True)
                return f"{key} 已核对 {count} 页，页序、CRC 和逐页文件内容与本版成图一致。"
            need(p.suffix.lower() in TEXT)
            offset=int(body or "0")
            review.ensure(0<=offset<=8000000,"read 的 body 留空从头读取，或传非负字符偏移。")
            with p.open(encoding="utf-8-sig") as f:
                if offset:f.read(offset)
                return f.read(50000)
        if op=="write":
            if self.native:
                review.ensure(self.allowed(key,True) and self.path(key).suffix.lower() in TEXT,
                    "workspace write 用于本书的文本文件。普通进度、译稿可用原生 apply_patch 写入，原稿与校对台账只读。")
            need(self.allowed(key,True) and self.path(key).suffix.lower() in TEXT and len(body)<=4000000)
            if key.endswith(".json"):json.loads(body)
            self.out(key,body.encode("utf8"))
            return "已保存 "+key
        if op in ("view","portrait","size"):
            review.ensure(self.allowed(key),"未授权这一图片路径。请用本岗 list 返回的完整相对路径，含原稿/ 等目录与扩展名。")
            cfg=json.loads(body or "{}") if op!="size" else {}
            review.ensure(isinstance(cfg,dict),"图片参数用 JSON 对象，查看整页可留空。")
            if "region" in cfg:
                review.ensure(op=="view" and self.role in review.ROLES and self.path(proof_guard.CAPS).is_file(),
                              "region 仅用于独立校对的 view。")
                review.ensure("box" not in cfg and "also" not in cfg,"region 不能与 box 或 also 同传。")
            if op=="view" and cfg.get("also"):return self.contact_sheet(key,cfg)
            if op=="view" and isinstance(cfg,dict) and not cfg.get("box",1):cfg.pop("box",None)
            im=self.image(key)
            if op=="size":return f"{im.width}x{im.height}"
            if "region" in cfg:
                import review_zoom
                cfg["box"]=review_zoom.region_box(cfg["region"],im.size)
            if "box" in cfg:
                box=cfg["box"]
                if not (isinstance(box,list) and len(box)==4 and all(type(v)==int for v in box)):
                    raise review.ReviewError("box 需要四个整数，依次为左、上、宽、高。")
                x,y,w,h=box
                if self.role!="整理" and self.path(proof_guard.CAPS).is_file() and (min(x,y)<0 or min(w,h)<=0 or x+w>im.width or y+h>im.height):
                    import review_zoom
                    help_text=' 也可用 {"region":"右上"} 等九个位置放大。' if self.role in review.ROLES else ""
                    raise review.ReviewError(review_zoom.crop_hint(box,im.size)+help_text)
                review.ensure(min(x,y)>=0 and min(w,h)>0 and x+w<=im.width and y+h<=im.height,
                    f"裁框超出 {im.width}×{im.height} 原图。box 填 [左,上,宽,高]，右、下两项要先减去左、上。")
                im=im.crop((x,y,x+w,y+h))
            if op=="portrait":
                need(self.role=="整理" and key.startswith("原稿/"))
                name=cfg.get("name","")
                name=name.removeprefix("avatars/") if isinstance(name,str) else ""
                review.ensure("box" in cfg and re.fullmatch(r"[A-Za-z0-9_-]{1,72}\.jpg",name),
                          "portrait 的 path 填原图，body 如 {\"box\":[10,20,90,90],\"name\":\"P01-1.jpg\"}。")
                im.thumbnail((800,800))
                buf=io.BytesIO();im.save(buf,format="JPEG",quality=97)
                self.out("avatars/"+name,buf.getvalue())
                return "avatars/"+name
            width=cfg.get("width",2600)
            need(type(width)==int and 240<=width<=2600)
            im.thumbnail((width,3600))
            buf=io.BytesIO()
            im.save(buf,format="JPEG",quality=94)
            if op=="view" and "box" not in cfg:review.mark_preview(self,[key])
            return "data:image/jpeg;base64,"+base64.b64encode(buf.getvalue()).decode("ascii")
        need(self.role in {"汉化","嵌字"})
        if op in ("letter","measure"):
            guarded=access.modern(self)
            # The editor can take over a returned body page, never register a review.
            if op=="measure" and not guarded:raise Denied("本版没有 measure，按原工作区的 letter 流程继续。")
            need(self.allowed(key) and key.startswith("原稿/"))
            from local_letter import render
            try:config=json.loads(body)
            except json.JSONDecodeError as exc:
                if not guarded:raise
                raise review.ReviewError(f"letter 的 body 应为 JSON 对象，检查第{exc.lineno}行第{exc.colno}列。") from None
            page=self.body_number(key,config)
            config["page"]=page
            if guarded:review.ensure(not self.path(f"保留记录/{page:03}.json").exists(),f"第{page}页已标为原样保留，无法覆盖，请主编核对派工。")
            need(not self.path(f"保留记录/{page:03}.json").exists())
            if "directions" in config:
                import ink_flow
                review.ensure(guarded and op=="measure" and ink_flow.active(self),
                              "原字走向查询仅用于新版任务的 measure。")
                return ink_flow.preview(self,key,config,FONTS)
            base=None
            if guarded and any(field in config for field in ("patch","base","inspect")):
                import letter_guard
                if "inspect" in config:
                    review.ensure(op=="measure","查看旧方案用 measure，不会重新出图。")
                    return letter_guard.inspect_page(self,key,config)
                base=config.get("base")
                config=letter_guard.patched_page(self,key,config)
            layers=config.get("layers")
            builtin=isinstance(layers,list) and all(isinstance(a,dict) and isinstance(a.get("font"),str) and a["font"] in FONTS for a in layers)
            available=FONTS if guarded and builtin else access.catalog(self,FONTS)
            if guarded:return render(self,key,config,available,guarded=True,measure=op=="measure",base=base)
            for layer in config.get("layers",[]):
                if layer.get("font") not in available and (access.modern(self) or len(available)>len(FONTS)):
                    raise review.ReviewError("该字面未接入。请用 list 字体 查看可用的完整字面名，或让用户刷新字体来源。")
            return render(self,key,config,available)
        if op=="specimen":
            if self.path(proof_guard.CAPS).is_file():
                # The proof directory is implicit. Only accept that exact prefix and
                # a single normal filename, never resolve paths supplied by the model.
                if re.fullmatch(r"工作台校样/[\w-]{1,60}\.html",key):key=key.split("/",1)[1]
                return proof_guard.specimen(self,key,body,access.specimen_faces(self,FONTS))
            import specimen
            from desk_access import proof_samples
            cfg=json.loads(body)
            need(re.fullmatch(r"[\w-]{1,60}\.html",key))
            dest=self.path("工作台校样/"+key)
            need(not dest.exists())
            self.path("工作台校样",True)
            for g in cfg["groups"]:
                for sample in g["samples"]:
                    n=sample["file"]
                    need("/" not in n and self.allowed("原稿/"+n))
                    review.ensure("原稿/"+n in review.read(self,review.INDEX).values(),"选字样本仅限正文。")
                    self.image("原稿/"+n)
            pool=access.specimen_faces(self,FONTS)
            cfg["fonts"]=list(pool)
            render_matrix=lambda faces,groups:proof_samples(self,faces,groups,pool)
            name="工程/选字-"+key[:-5]+".json"
            self.out(name,json.dumps(cfg,ensure_ascii=False).encode("utf8"))
            specimen.build(self.path("原稿"),self.path(name),dest,renderer=render_matrix)
            return "工作台校样/"+key
        need(self.role=="汉化")
        if op=="keep":
            need(re.fullmatch(r"原稿/[0-9]{3}\.[a-z]+",key))
            page=self.body_number(key,json.loads(body) if body.strip() else {})
            src=self.path(key)
            im=self.image(key)
            if src.suffix==".jpg":
                data=src.read_bytes()
            else:
                from local_letter import encode
                data=encode(im,"JPEG")
            name=f"交付/zh-cn/{page:03}.jpg"
            dest=self.path(name)
            if dest.exists():need(dest.read_bytes()==data)
            else:self.out(name,data)
            record=dict(file=name,source=key,sha256=hashlib.sha256(data).hexdigest())
            self.out(f"保留记录/{page:03}.json",json.dumps(record).encode())
            return name
        if op=="reader":
            import reader
            key=key.removeprefix("工作台校样/")
            need(re.fullmatch(r"[\w-]{1,60}\.html",key))
            cfg=json.loads(body)
            review.ensure(isinstance(cfg,dict) and isinstance(cfg.get("title"),str) and cfg["title"].strip(),"请提供对照校样的书名 title。")
            sources=[p.split("/")[-1] for p in review.read(self,review.INDEX).values()]
            review.ensure(cfg.get("files",sources)==sources,"原图列表与正文页序不符。可省略 files，由工作台按 pages 取正文。")
            target=self.path("工作台校样",True)/key
            need(not target.exists())
            self.path("工作台校样/工程/标记图源",True)
            pages=[]
            for i,src in enumerate(sources,1):
                need("/" not in src)
                names=[]
                for rel in ("原稿/"+src,f"交付/zh-cn/{i:03}.jpg"):
                    self.image(rel)
                    name=key[:-5]+"/"+rel
                    self.out("工作台校样/"+name,self.path(rel).read_bytes())
                    names.append(name)
                pages.append(dict(source=names[0],final=names[1]))
            html=reader.build(dict(title=cfg["title"],pages=pages),target.parent,target)
            self.out("工作台校样/"+key,html.encode("utf8"))
            return "工作台校样/"+key
        if op=="package":
            from package_book import package,package_name
            info=json.loads(body)
            review.ensure(isinstance(info,dict) and isinstance(info.get("title"),str) and info["title"].strip(),"请提供已核定的日文原题 title。")
            count=review.finish(self)
            if "count" in info:
                review.ensure(type(info["count"]) is int and info["count"]==count,"打包数量与正文不一致，请检查 pages。")
            self.path("交付/"+package_name(info["title"]))
            folder=self.path("交付/zh-cn")
            for p in folder.iterdir():safe(p)
            records=self.path("保留记录")
            if records.exists():
                for p in records.glob("*.json"):
                    record=json.loads(safe(p).read_bytes())
                    target=self.path("交付/zh-cn/"+p.stem+".jpg")
                    need(hashlib.sha256(target.read_bytes()).hexdigest()==record["sha256"])
            file,_=package(folder.parent,info["title"],count)
            if self.native:
                return f'交付/{file.name}\n已核对 {count} 页，页序、CRC 和逐页文件内容与成图一致，无需另行解压。'
            return "交付/"+file.name
        raise Denied()

if __name__=="__main__":
    try:
        req=json.load(sys.stdin)
        w=Workspace(sys.argv[1],sys.argv[2],req.get("scope"),req.get("session",""))
        if req.get("native") is True:w.native_scope()
        if sys.argv[3]=="init":print(w.init())
        elif sys.argv[3]=="accept":print(w.accept_delivery())
        elif sys.argv[3]=="fonts":print(access.refresh(w,req["path"],FONTS))
        else:print(w.use(req["op"],req["path"],req["body"]))
    except review.ReviewError as exc:
        prefix="审校提示："
        if req.get("report") is True and (exc.code or req.get("op")=="review_finish"):
            print(json.dumps(dict(message=prefix+str(exc),code=exc.code,revision=exc.revision),ensure_ascii=False))
            sys.exit(3)
        print(prefix+str(exc))
        sys.exit(2)
    except Exception as exc:
        hint={FileNotFoundError:"找不到指定文件，先 list 核对相对路径和实际扩展名。",json.JSONDecodeError:"body 需传有效 JSON 字符串。",PermissionError:"本机文件无法访问，请检查占用或访问权限。",Denied:"只允许本岗已授权的相对路径和参数。多页浏览时可先用单张 view、body 为空，核对第一张后分批。"}.get(type(exc),"")
        if isinstance(exc,Denied) and exc.args:hint=str(exc)
        print("操作被拒绝或校验未通过："+type(exc).__name__+" "+hint)
        sys.exit(2)
