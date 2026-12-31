"""Private translation and lettering of verified inserts. Never assign a delivery number."""
from hashlib import sha256
import base64, json, os, re
from PIL import Image, ImageStat
import desk_review as review
from desk_review import ensure, save, read, digest

INDEX = "校对台账/资料附页.json"
FOLDER = "临时/资料附页"
RECEIPT = "校对台账/资料附页-"
CONTROL = {"sheets", "sheet_text", "sheet_scope", "sheet_context", "sheet_letter"}

def setup(ws, state):
    if state.get("study_sheets") is not True or state.get("mode") != "full":
        return
    if state.get("pruning") or state.get("stripped"):
        return
    names = state["handoff"]["inserted"]
    hashes = state["insert_hashes"]
    ensure(0 < len(names) == len(hashes) == len(set(names)) <= 999, "附页交接数量不一致。")
    entries = {}
    for i, (name, code) in enumerate(zip(names, hashes), 1):
        source = "原稿/" + name
        ensure(re.fullmatch(r"[0-9]{3}\.jpg", name) and digest(ws, source) == code, "资料附页与本版合刊不一致。")
        entries[f"S{i:03}"] = {"source": source, "sha": code}
    if ws.path(INDEX).exists():
        ensure(read(ws, INDEX) == entries, "资料附页清单已变化，请核对稿次。")
    else:
        save(ws, INDEX, entries)

def paths(key):
    ensure(isinstance(key, str) and re.fullmatch(r"S[0-9]{3}", key), "资料页号请用 sheets 返回的 S 编号。")
    return FOLDER + "/" + key + ".json", FOLDER + "/" + key + ".jpg", RECEIPT + key + ".json"

def status(ws, key, item, verify=False):
    text, image, proof = paths(key)
    if not ws.path(text).is_file():
        return "待翻译"
    if not ws.path(proof).is_file() or not ws.path(image).is_file():
        return "待嵌字"
    done = read(ws, proof)
    if done.get("source") != item["sha"] or done.get("text") != digest(ws, text):
        return "待嵌字"
    if verify:
        ensure(digest(ws, item["source"]) == item["sha"], "原附页已变更，请核对本版合刊。")
        if done.get("image") != digest(ws, image):
            return "待嵌字"
    return "已嵌字"

def require_complete(ws, verify=False):
    # A signed receipt belongs to exactly one translated draft. Never count an old render.
    if not ws.study or ws.path(RECEIPT + "收尾.json").is_file():
        return
    items = read(ws, INDEX)
    pending = []
    for key, item in items.items():
        step = status(ws, key, item, verify)
        if step != "已嵌字":
            pending.append(key + " " + step)
    if pending:
        handoff="交嵌字岗用 sheet_letter 只补缺项。" if getattr(ws,"native",False) else "再 dispatch 嵌字并指定 sheets 数组。"
        raise review.ReviewError("请先完成内部资料附页。" + "、".join(pending[:8]) +
                                 "。用 sheets 查看，主编用 sheet_text 译写，"+handoff,
                                 code="SHEET_PENDING",revision=sha256("\n".join(pending).encode()).hexdigest())

def context(ws, items):
    lines = []
    for code in items:
        draft = read(ws, paths(code)[0])
        hint = draft["terms"] or " ".join(draft["blocks"])[:160]
        lines.append(code + " " + hint)
    # A bounded, quoted reference for independent body lettering sessions.
    return json.dumps(lines, ensure_ascii=False) if sum(map(len, lines)) <= 1600 else json.dumps(
        [line[:max(16, 1600 // len(lines))] for line in lines[:72]], ensure_ascii=False)

def handle(ws, op, key, body, fonts):
    ensure(ws.study and ws.role == ("嵌字" if op == "sheet_letter" else "汉化"), "该岗位没有资料附页操作权限。")
    if ws.path(RECEIPT + "收尾.json").is_file():
        if op in ("sheets", "sheet_context"):
            return "资料附页已收尾。" if op == "sheets" else ""
        raise review.ReviewError("资料附页已收尾。")
    items = read(ws, INDEX)
    if op == "sheets":
        return "\n".join(f'{k} {item["source"]} {status(ws,k,item,True)}' for k, item in items.items())
    review.require_read(ws)
    if op == "sheet_context":
        require_complete(ws)
        return context(ws, items)
    data = json.loads(body or "{}")
    if op == "sheet_scope":
        ensure(isinstance(data, list) and 1 <= len(data) <= 12 and
               all(isinstance(k, str) and k in items for k in data) and len(set(data)) == len(data),
               '请用 {"sheets":["S001","S002"]}，每批 1 至 12 页，不要混用正文页号。')
        files = []
        for k in data:
            txt = paths(k)[0]
            ensure(ws.path(txt).is_file(), k + " 缺译稿，请主编先用 sheet_text 保存。")
            files.extend((items[k]["source"], txt))
        return json.dumps(files, ensure_ascii=False)
    ensure(key in items and isinstance(data, dict), "请按 sheets 中的 S 编号提交 JSON 对象。")
    txt, image, proof = paths(key)
    item = items[key]
    src = item["source"]
    ensure(op == "sheet_text" or (src in ws.scope and txt in ws.scope), "本次未获该附页和译稿的配对授权。")
    ensure(digest(ws, src) == item["sha"], "资料附页已变更。")
    if op == "sheet_text":
        blocks, terms = data.get("blocks"), data.get("terms", "")
        ensure(isinstance(blocks, list) and 1 <= len(blocks) <= 100 and
               all(isinstance(b, str) and 0 < len(b.strip()) <= 800 for b in blocks)
               and sum(map(len, blocks)) <= 12000 and isinstance(terms, str) and len(terms) <= 400,
               '请按原图分块，例 {"blocks":["人物介绍","小林是店长"],"terms":"小林＝店长"}。每块至多 800 字。')
        save(ws, txt, {"source": src, "blocks": [b.strip() for b in blocks], "terms": terms.strip()})
        return "已保存 " + txt + ("，交嵌字时附上此路径和 "+key+"。" if getattr(ws,"native",False) else "，派嵌字时使用 sheets 数组。")
    ensure(op == "sheet_letter", "操作未知。")
    old = digest(ws, txt)
    draft = read(ws, txt)
    ensure(draft.get("source") == src, "附页译稿与原页不符。")
    layer = render(ws, src, draft["blocks"], data, fonts)
    ensure(digest(ws, txt) == old, "译稿刚刚更新，请重读译稿后重新嵌字。")
    ws.out(image, layer)
    save(ws, proof, dict(source=item["sha"], text=old, image=sha256(layer).hexdigest()))
    return "data:image/jpeg;base64," + base64.b64encode(layer).decode("ascii")

def render(ws, src, blocks, data, fonts):
    from local_letter import typeset, encode
    boxes = data.get("boxes")
    ensure(isinstance(boxes, list) and len(boxes) == len(blocks),
           f"请为 {len(blocks)} 个译文块依次指定 boxes，每框为原图像素 [左,上,宽,高]。")
    name = data.get("font", "黑体")
    size = data.get("size", 34)
    ensure(isinstance(name, str) and name in fonts and ws.path("字体/" + fonts[name]).is_file()
           and type(size) == int and 10 <= size <= 160, "请使用本机可用字体和 10 至 160 的字号。")
    page = ws.image(src)
    previous = []
    for i, (box, text) in enumerate(zip(boxes, blocks), 1):
        hint = f"资料附页第 {i} 框"
        ensure(isinstance(box, list) and len(box) == 4 and all(type(v) == int for v in box),
               hint + "需要四个整数 [左,上,宽,高]。")
        x, y, w, h = box
        ensure(min(x,y) >= 0 and min(w,h) >= 14 and x+w <= page.width and y+h <= page.height,
               hint + f"越界或过小，原图为 {page.width}×{page.height}。")
        ensure(all(x >= r or y >= b or x+w <= l or y+h <= t for l,t,r,b in previous),
               hint + "与其他文字框重叠，请合并同一段或调整边界。")
        rect = (x, y, x+w, y+h)
        previous.append(rect)
        # These are generated reference sheets with flat paper backgrounds. Keep portraits outside boxes.
        paper = tuple(ImageStat.Stat(page.crop(rect)).median)
        ink = (24, 28, 29) if sum(paper) > 380 else (252, 252, 252)
        for px in range(min(size, h-3, w-3), 9, -1):
            n = max(1, (w-3) // px)
            lines = [s[j:j+n] for s in text.splitlines() for j in range(0, len(s), n) if s[j:j+n].strip()]
            if not lines or (len(lines)-1)*round(px*1.18)+px > h:
                continue
            mask, missing = typeset(ws, fonts, name, px, "\n".join(lines), vertical=False, wrapped=True)
            ensure(not missing, hint + "缺字，请主编先补入所选工作字面后重排。" + missing[:12])
            if mask.width <= w-2 and mask.height <= h-2:
                page.paste(paper, rect)
                a, b = x+(w-mask.width)//2, y+(h-mask.height)//2
                page.paste(ink, (a,b,a+mask.width,b+mask.height), mask)
                break
        else:
            raise review.ReviewError(hint + "放不下全部译文，请扩大框或重新分块。")
    return encode(page, "JPEG")

def cleanup_manifest(work, state):
    """Collect only expected private files after checking all receipts, before unlinking anything."""
    from cast_flow import check_path, require
    ledger = check_path(work / "校对台账", True)
    result = {}
    for i, sha in enumerate(state["insert_hashes"], 1):
        code = f"S{i:03}"
        p = ledger / ("资料附页-" + code + ".json")
        require(p.exists(), "SHEET_PENDING")
        receipt = json.loads(check_path(p).read_bytes())
        require(receipt.get("source") == sha, "SHEET_PENDING")
        result[code+".json"] = receipt.get("text")
        result[code+".jpg"] = receipt.get("image")
    validate_private(work, result, len(state["insert_hashes"]), False)
    return result

def validate_private(work, files, count, resuming):
    from cast_flow import check_path, require
    keys = {f"S{i:03}.{ext}" for i in range(1, count+1) for ext in ("json", "jpg")}
    require(count > 0 and set(files) == keys, "SHEET_PENDING")
    folder = check_path(work / "临时", True) / "资料附页"
    if resuming and not os.path.lexists(folder):
        return []
    require(os.path.lexists(folder), "SHEET_PENDING")
    actual = {p.name for p in check_path(folder, True).iterdir()}
    require(actual <= keys and (resuming or actual == keys), "SHEET_CHANGED")
    paths_to_remove = []
    for name in sorted(actual):
        path = check_path(folder / name)
        require(sha256(path.read_bytes()).hexdigest() == files[name], "SHEET_CHANGED")
        paths_to_remove.append(path)
    return paths_to_remove

def prune_private(work, state):
    from cast_flow import check_path, write
    files = validate_private(work, state["study_files"], len(state["insert_hashes"]), True)
    for path in files:
        path.unlink()
    folder = check_path(work / "临时", True) / "资料附页"
    if os.path.lexists(folder):
        check_path(folder, True).rmdir()
    write(check_path(work / "校对台账", True) / "资料附页-收尾.json", {"count": len(state["insert_hashes"])})
