"""Model-reported milestones. No agent launcher, manuscript inspection or acceptance gate."""
from pathlib import Path
import argparse
import shutil
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from cast_flow import SKILL, MD, Fault, jobdir, require, save

NAMES = ("对象一", "对象二")


def record_stage(s, completed=""):
    # Several agents may finish before the UI gets its next event. No paths or page data here.
    if s.get("entrypoint") == "cli" and s.get("model_led"):
        s.setdefault("milestones", []).append(dict(phase=s["phase"], part=s.get("active_part",""), completed=completed))


def copy_assets(original, dest):
    from cast_flow import check_path
    original = check_path(original, True)
    dest.mkdir(parents=True, exist_ok=True)
    check_path(dest, True)
    shutil.copyfile(check_path(original / MD), dest / MD)
    (dest / "avatars").mkdir(exist_ok=True)
    check_path(dest / "avatars", True)
    if (original / "avatars").is_dir():
        for f in check_path(original / "avatars", True).iterdir():
            if f.is_file() and f.suffix.lower() in (".jpg", ".jpeg", ".webp", ".png"):
                shutil.copyfile(check_path(f), dest / "avatars" / f.name)


def report(job, s, action):
    phase = s["phase"]
    root = jobdir(job, s)
    if phase == "READ" and action == "submit-a":
        s["phase"] = "DONE" if s["mode"] == "md" else "REVIEW"
        if s["phase"] == "REVIEW":
            from uuid import uuid4
            token = uuid4().hex
            try:
                copy_assets(job / "A", job / (".read-" + token))
                s["read_snapshot"] = token
            except (OSError, Fault):
                pass  # Optional undo snapshot. A missing draft cannot reject the model's report.
    elif phase == "REVIEW" and action == "approve":
        # A user click releases only the approved source for the next role.
        s["version"] += 1
        root = jobdir(job, s)
        approved = root / "B" / "input"
        copy_assets(job / "A", approved)
        for key in ("active_part", "remaining", "parts"):
            s.pop(key, None)
        s.update(phase="DESIGN", workspace=True)
    elif phase == "DESIGN" and action == "submit-b":
        s.update(phase="DONE" if s["mode"] == "ja" else "SPLIT", insert=True)
        if s["phase"] == "SPLIT":
            (root / "S").mkdir(exist_ok=True)
    elif phase == "SPLIT" and action in ("submit-s", "submit-s1", "submit-s2"):
        chosen = list(NAMES) if action == "submit-s" else [NAMES[int(action[-1])-1]]
        s.update(phase="LOCALIZE", parts=chosen, remaining=chosen, active_part=chosen[0], workspace=True)
    elif phase == "LOCALIZE" and action in ("submit-c1", "submit-c2"):
        done = NAMES[int(action[-1])-1]
        require(done in s["parts"], "ORDER")
        if done not in s["remaining"]:
            return phase
        todo = [p for p in s["remaining"] if p != done]
        s.update(phase="LOCALIZE" if todo else "MERGE", remaining=todo, active_part=todo[0] if todo else "")
    elif phase == "MERGE" and action == "submit-m":
        s.update(phase="DONE")
    elif action == "reopen" and phase in ("DESIGN", "SPLIT", "LOCALIZE", "MERGE", "DONE") and s["mode"] in ("full", "ja"):
        s.update(phase="REVIEW", active_part="")
    else:
        raise Fault("ORDER")
    if action in ("approve","reopen"):
        s.pop("milestones",None)
    record_stage(s, done if phase=="LOCALIZE" and action.startswith("submit-c") else "")
    save(job, s)
    return s["phase"]


def brief(job, s):
    from cast_chat import EDITOR_GUIDANCE, ps_path, specimen_command
    base = jobdir(job, s)
    script = ps_path(SKILL / "scripts" / "cast_flow.py")
    role = {"DESIGN":"b", "SPLIT":"s", "LOCALIZE":"c", "MERGE":"m"}[s["phase"]]
    cmd = "submit-" + role
    ref = "cast-" + role
    extra = ""
    if role == "b":
        where = base / "B"
        task = "按 input 中的定稿和头像制作日文附页，不读取原稿。"
        extra = (f"可用 python -B -X utf8 {ps_path(Path(__file__).resolve())} layout {ps_path(where)} 起草版式。\n"
                 f"制页命令：python -B -X utf8 {ps_path(SKILL / 'scripts' / 'cast_pages.py')} {ps_path(where)}\n")
        if s["mode"] == "ja":
            extra += f"用本地插页工具生成日文合刊：python -B -X utf8 {ps_path(Path(__file__).resolve())} album {ps_path(where)}\n"
    elif role == "s":
        where = base / "S"
        task = "把原稿按日常和露骨场景分成两组，按各自的原读序整理。"
        if s["mode"] == "full":
            task += "把日文附页分别插到两组的合适位置。"
            extra = f"原稿：{job / 'A' / '原稿'}\n附页：{base / 'B' / 'pages'}\n"
        else:
            extra = f"原稿：{where / '原稿'}\n"
    elif role == "c":
        part = s["active_part"]
        require(part in NAMES, "ORDER")
        where = base / part / "C" / "临时" / "汉化工作区"
        cmd += str(NAMES.index(part) + 1)
        ref = "codex-native-c"
        opening = "请接着本稿进度继续。" if (where / "开工说明.txt").is_file() else "你可以帮我汉化这个本子吗？"
        task = f"{opening}\n图包地址：原稿/\n你是汉化主编，负责本稿翻译、嵌字与校对。\n{EDITOR_GUIDANCE}"
        extra = ("翻译封面" if s.get("translate_cover") else "保留封面") + "，" + ("翻译拟声词" if s.get("translate_sfx") else "保留拟声词") + "。"
        if s["mode"] == "full":
            extra += "附页按本稿 附页.txt 识别，照常翻嵌，内部稿单放。"
        extra += (f"最终只交本稿正文成图和工程。正文放 交付/zh-cn/，从 001.jpg 连号。附页留存，不打包。\n"
                  f"{specimen_command()}\n"
                  f"可选批量对照 sheets、返修对照 changes、测字与差分：python -I -B -X utf8 {ps_path(SKILL / 'scripts' / 'cast_visual.py')} --help\n")
    else:
        where = base / "收尾"
        task = "你是合稿收尾岗。请按合稿清单恢复原书顺序，移除内部附页，从 000.jpg 重新编号，核对并交付全书。"
        extra = (f"原文件名参考：{job / 'source.txt'}\n打包工具：{SKILL / 'scripts' / 'package_book.py'}\n")
    return (f"{task}\n本岗目录：{where}\n本岗说明：{SKILL / 'references' / (ref+'.md')}\n{extra}"
            f"禁止联网搜索。自行核对，完成后报告进度\npython -B -X utf8 {script} {cmd} {ps_path(job)} --version {s['version']}")


def design_tool(action, folder):
    """Optional designer tools, never run by the desktop as an acceptance check."""
    from cast_flow import read_cast, write, scaffold
    from cast_insert import japanese
    data, _ = read_cast(folder / "input")
    if action == "layout":
        path = folder / "layout.json"
        if not path.exists():
            write(path, scaffold(data, "ja"))
    else:
        japanese(folder.parents[1], folder.parent, folder, data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["layout", "album"])
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    design_tool(args.action, args.folder.absolute())
