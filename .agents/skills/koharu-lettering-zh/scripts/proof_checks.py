"""Read-only editorial hints and independent proof coverage for book_check."""
import csv
import re
import unicodedata

from verify_text import plain


ROLES = ("原文", "版面")
FIELDS = ("阅读页", "页ID", "版本", "岗位", "审稿者", "所看文件", "逐页观察", "结论")
PAUSE = re.compile(r"[⋯…]+|[.．]{3,}")
DIALOGUE = ("对白", "心声", "手写台词")
# Match only an explicit break. NFKC normalizes full-width punctuation and
# expands … to three periods. Keep runs of dots and Latin abbreviations intact.
END_DOT = re.compile(r"""(?:[,。]|(?<![.a-zA-Z])\.)[\s」』”’"')\]】〉》〕♡♥❤\ufe0e\ufe0f]*\Z""")


def editorial_hints(layer, source=None, usage=None):
    """Heuristics only. A rendered page can override every hint below."""
    text = plain(layer["content"])
    if isinstance(source, str) and source.strip():
        def bangs(value):
            return unicodedata.normalize("NFKC", value).count("!")
        if bangs(text) > bangs(source):
            yield "感叹号多于原文，核实语气"
        if any(c in source for c in "♡♥❤っッ…⋯"):
            yield "核对短音或原绘符号的保留、大小、落点和余字中心"
    vertical = layer.get("direction") == "vertical"
    lines = [s.strip() for s in text.splitlines() if s.strip()]
    if usage in DIALOGUE:
        unit = "列" if vertical else "行"
        if lines[-1].strip("。！？!?…，、」』") == "了":
            where = "末泡" if len(lines) == 1 else f"末{unit}"
            yield f"{where}只剩「了」，合读前后句，检查是否拆开了助词"
        for i, line in enumerate(lines, 1):
            if END_DOT.search(unicodedata.normalize("NFKC", line)):
                if i == len(lines):
                    yield "泡末或接瓣处有逗号或句号，核对实际分泡"
                else:
                    yield f"第{i}{unit}末有逗号或句号，试读去点版"
    if not vertical:
        return
    for i, line in enumerate(lines, 1):
        for mark in PAUSE.finditer(line):
            if (any(ch.isalnum() for ch in line[:mark.start()]) and
                    any(ch.isalnum() for ch in line[mark.end():])):
                yield f"第{i}列句中省略号后可试换列"
                break
    if len(lines) < 2:
        return
    if (layer.get("style") or {}).get("align") == "center":
        yield "多列竖排设为居中，实看列首与整组中心"
    # Count printed characters only as a cue. Neither visible ink nor runtime wrapping
    # can be inferred reliably from a text layer.
    lengths = [sum(not c.isspace() and not unicodedata.combining(c)
                   and c not in "\ufe0e\ufe0f\u200d" for c in line) for line in lines]
    for i, size in enumerate(lengths):
        if 0 < i < len(lengths)-1 and size < min(lengths[i-1], lengths[i+1]):
            yield f"第{i+1}列短于两侧，核语义和原排法"
        if i and size >= 4 and size == lengths[i-1]:
            yield f"第{i}、{i+1}列等长，试换自然断点"


def template(rows):
    for row in rows:
        for role in ROLES:
            yield [row["阅读页"], row["页ID"], row["版本"], role, "", "", "", ""]


def read_proofs(paths):
    result = {}
    for path in paths:
        with path.open("r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if (not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames)
                    or not set(FIELDS).issubset(reader.fieldnames)):
                raise ValueError(f"{path.name} 请使用 --proof-sheet 输出的精审表头")
            for row in reader:
                if None in row or None in row.values():
                    raise ValueError(f"{path.name} 第{reader.line_num}行列数不符")
                row = {k: v.strip() for k, v in row.items()}
                key = (row["页ID"], row["岗位"])
                if not key[0] or key[1] not in ROLES:
                    raise ValueError(f"{path.name} 第{reader.line_num}行页ID或岗位无效")
                if key in result:
                    raise ValueError(f"同页同岗位有重复记录 {key}")
                result[key] = row
    return result


def proof_issues(rows, proofs):
    """Require two distinct reviewers and matching versions, never infer a pass."""
    expect = {str(row["页ID"]) for row in rows}
    for uid, role in sorted(proofs):
        if uid not in expect:
            yield f"精审表含当前工程以外的页 {uid} {role}"
    for row in rows:
        n = row["阅读页"]
        names = []
        for role in ROLES:
            item = proofs.get((str(row["页ID"]), role))
            label = f"第{n}页{role}精审"
            if not item:
                yield label + "缺记录"
                continue
            if (item["版本"] != row["版本"] or item["阅读页"] != str(n)):
                yield label + "页序或版本不符，须复看新图"
                continue
            name = unicodedata.normalize("NFKC", item["审稿者"]).strip().casefold()
            if name:
                names.append(name)
            missing = [k for k in ("审稿者", "所看文件", "逐页观察") if not item[k]]
            if missing:
                yield label + "缺" + "、".join(missing)
            if item["结论"] != "通过":
                yield label + "尚未通过"
        if len(names) == 2 and names[0] == names[1]:
            yield f"第{n}页两岗审稿者相同，须独立审稿"
