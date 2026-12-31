"""分段交接。主编读图定类和读序，本工具生成两份任务并按原位置核收译稿。"""
import argparse
import json
from pathlib import Path
import re
from uuid import uuid4

from PIL import Image

ROLES = ("日常", "色情")
FACT_KEYS = ("who", "when", "detail", "source")
SKILL = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, data):
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def sources(folder):
    def key(path):
        return [int(s) if s.isdigit() else s.casefold()
                for s in re.split(r"([0-9]+)", path.name)]
    paths = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower()
             in {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}]
    if not paths:
        raise ValueError("原稿目录中没有支持的单页图片")
    return sorted(paths, key=key)


def init(folder, plan):
    pages = [{"source": p.name, "parts": [{"role": "", "spots": None, "context": ""}]}
             for p in sources(folder)]
    save(plan, {"folder": str(folder.resolve()), "shared": "", "facts": [],
                "editor_notes": "", "pages": pages})


def filled(value):
    return isinstance(value, str) and bool(value.strip())


def layout(plan):
    if not isinstance(plan["shared"], str):
        raise ValueError("shared 须为共用译名及要求的文本")
    for fact in plan["facts"]:
        if not all(filled(fact[k]) for k in FACT_KEYS):
            raise ValueError("人物依据须注明角色、剧情时间、原作信息和出处")
    folder = Path(plan["folder"])
    files = {p.name: p for p in sources(folder)}
    names = [p["source"] for p in plan["pages"]]
    if len(names) != len(files) or set(names) != files.keys():
        raise ValueError("分段表与原稿目录不一致，检查缺页、重页及增删文件")
    units = []
    segment = 0
    for page, rec in enumerate(plan["pages"], 1):
        parts = rec["parts"]
        if not parts:
            raise ValueError(f"第 {page} 页没有分段")
        seen = set()
        with Image.open(files[rec["source"]]) as im:
            w, h = im.size
            if getattr(im, "n_frames", 1) != 1:
                raise ValueError(f"第 {page} 页须先拆成单页图片")
        for n, part in enumerate(parts, 1):
            uid = f"P{page:03d}-{n:02d}"
            role, spots = part["role"], part["spots"]
            if role not in ROLES:
                raise ValueError(f"{uid} 未定类")
            if not isinstance(part.get("context", ""), str):
                raise ValueError(f"{uid} 接话提示须为文本")
            if not isinstance(spots, list) or not all(filled(s) for s in spots):
                raise ValueError(f"{uid} 须按读序列出位置，无字请填 []")
            if len(set(spots)) != len(spots) or seen.intersection(spots):
                raise ValueError(f"{uid} 同页位置重复")
            seen.update(spots)
            box = part.get("box", [0, 0, w, h] if len(parts) == 1 else [])
            if (not isinstance(box, list) or len(box) != 4 or
                    not all(type(x) is int for x in box) or
                    not (0 <= box[0] < box[2] <= w and 0 <= box[1] < box[3] <= h)
                    or (len(parts) > 1 and box == [0, 0, w, h])):
                raise ValueError(f"{uid} 取图范围缺失、越界或拆页时仍给了整页")
            if not units or units[-1]["role"] != role or part.get("new"):
                segment += 1
            units.append(dict(id=uid, segment=segment, page=page, source=rec["source"],
                              role=role, box=box, spots=spots, context=part.get("context", "")))
    return units


def template(unit):
    return [dict(id=f"{unit['id']}-{i:02d}", loc=loc, state="", speaker="",
                 ja="", zh="", group="", note="")
            for i, loc in enumerate(unit["spots"] or ["无字核对"], 1)]


def prepare(plan_path, dest):
    plan = read(plan_path)
    units = layout(plan)
    facts = [{k: item[k] for k in FACT_KEYS} for item in plan["facts"]]
    run = uuid4().hex
    dest.mkdir(parents=True, exist_ok=False)
    tasks = {}
    for u in units:
        role = u["role"]
        target = dest / role
        if role not in tasks:
            target.mkdir()
            tasks[role] = dict(run=run, role=role, shared=plan["shared"], facts=facts, units=[])
        filename = u["id"] + ".png"
        with Image.open(Path(plan["folder"]) / u["source"]) as im:
            crop = im.crop(u["box"]).convert("RGBA")
            crop.info.clear()
            crop.save(target / filename)
        view = {k: u[k] for k in ("id", "segment", "page", "box", "spots", "context")}
        tasks[role]["units"].append(dict(view, image=filename))
    for role, task in tasks.items():
        target = dest / role
        save(target / "任务.json", task)
        rows = [r for u in task["units"] for r in template(u)]
        save(target / "回稿.json", dict(run=run, role=role, rows=rows))
        message = (
            f"你是本书{role}段日译简中翻译岗。默认禁止联网搜索。可使用本岗授权的资料和工具。仅在用户明确要求联网操作时按指定范围执行。查询授权不含上传或在线翻译。"
            f"先读 {SKILL / 'SKILL.md'}、{SKILL / 'references/translation.md'}、"
            f"{SKILL / 'references/voice.md'} 和 {SKILL / 'references/segments.md'} 中的「人物依据」及「译者回稿」。"
            f"本次任务目录为 {target.resolve()}，临时文件只放本目录下的临时子目录，读取任务目录的任务.json 和列出的图片。"
            "尊重作者设定，按本篇出处和本段时间线核对人物信息，只采用有据可查的设定。"
            "先读图再译，逐段核对接话。仅填写本目录回稿.json。不要查找全书、旧对话、旧译或另一岗材料，"
            "不改工程，不另行派工。缺资料向主编报位置。完成后只报段号、条数和待核位置。")
        (target / "派工.txt").write_text(message, encoding="utf-8")
        print(role, len(task["units"]), "处，派工消息见", target / "派工.txt")
    save(dest / "总表.json", dict(run=run, folder=plan["folder"], shared=plan["shared"],
                                  facts=facts, units=units))


def merge(dest, output):
    master = read(dest / "总表.json")
    units = master["units"]
    answers = {}
    for role in dict.fromkeys(u["role"] for u in units):
        data = read(dest / role / "回稿.json")
        if data["run"] != master["run"] or data["role"] != role:
            raise ValueError(f"{role} 回稿批次或岗位不符")
        expected = {r["id"]: (r["loc"], bool(u["spots"]))
                    for u in units if u["role"] == role for r in template(u)}
        for row in data["rows"]:
            key = row["id"]
            if key not in expected:
                raise ValueError(f"{role} 重复或越权位置 {key}")
            loc, has_text = expected.pop(key)
            if row["loc"] != loc:
                raise ValueError(f"{key} 原位置被改动")
            state = row["state"]
            if state == "待核":
                if not filled(row["note"]):
                    raise ValueError(f"{key} 须注明疑点")
            elif has_text and state == "已译":
                if not all(filled(row[k]) for k in ("speaker", "ja", "zh")):
                    raise ValueError(f"{key} 漏填说话人、原文或译文")
            elif has_text and state == "保留":
                if not filled(row["ja"]) or not filled(row["note"]):
                    raise ValueError(f"{key} 须记原字和保留原因")
            elif has_text or state != "无字" or not filled(row["note"]):
                raise ValueError(f"{key} 状态不符或缺无字说明")
            answers[key] = row
        if expected:
            raise ValueError(f"{role} 漏交 {', '.join(expected)}")
    for u in units:
        u["rows"] = [answers[r["id"]] for r in template(u)]
    master["pending"] = [key for key, r in answers.items() if r["state"] == "待核"]
    save(output, master)
    print("已按读序合稿", len(answers), "项，待核", len(master["pending"]), "项。仍须主编看图复核。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True)
    for func, first, second in [(init, "folder", "plan"), (prepare, "plan", "dest"),
                                (merge, "dest", "output")]:
        cmd = sub.add_parser(func.__name__)
        cmd.add_argument(first, type=Path)
        cmd.add_argument(second, type=Path)
        cmd.set_defaults(func=func, args=(first, second))
    opts = parser.parse_args()
    try:
        opts.func(*(getattr(opts, k) for k in opts.args))
    except (OSError, KeyError, TypeError, ValueError) as exc:
        parser.error(str(exc))
