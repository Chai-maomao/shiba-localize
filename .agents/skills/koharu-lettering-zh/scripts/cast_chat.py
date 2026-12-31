"""Codex conversation handoff. No GUI, RPC connection or agent launcher."""
from pathlib import Path
import argparse
import os
import re
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from cast_flow import Fault, SKILL, acceptance, check_path, editor, jobdir, load, lock, require, step


EDITOR_GUIDANCE = (
    "通读后先用本稿实字和短译做选字页，立即回复可点击链接，确认后再正式嵌字。"
    "待选就重发原链接，可继续初译。仅本稿已确认、用户已指明字体或明确授权代选的部分免问。「直接汉化」不代表代选。\n"
    "可亲自翻嵌，按难点分工。译稿和嵌字稿按需对照工作流内的规范。"
    "另派初译岗、嵌字岗时，首条消息各附对应规范路径。"
    "独审逐页核对原意和版面，可由同一位独立校对兼看。返修续原岗，复看改动及关联处。"
)
FONT_RELAY = "主编发回选字链接时，立即在用户当前对话展示，标明本稿，答复转回原主编。无需等到交稿。"


def check_channel(state):
    require((state.get("model_led") and state.get("entrypoint") == "cli") or
            (not state.get("desk_tools") and state.get("entrypoint", "codex") == "codex"), "OTHER_ENTRY")
    require(not state.get("resume_phase"), "NO_TASK")


def workspace(job, state):
    check_channel(state)
    require(state["phase"] == "LOCALIZE" and state.get("workspace"), "ORDER")
    return editor(check_path(jobdir(job, state), True), state)


def ps_path(path):
    return "'" + str(path).replace("'", "''") + "'"


def specimen_command():
    return ("按主编入口的 proofs.md 写选区，在本稿目录运行以下命令，把输出的选字链接贴到回复中\n"
            f"python -I -B -X utf8 {ps_path(SKILL / 'scripts' / 'specimen.py')} --book '临时/字样选区.json'")


def font_proofs(job, state):
    """Only public links in this edition. A link implies neither a pending nor a confirmed choice."""
    if state["phase"] != "LOCALIZE" or state.get("resume_phase"):
        return {}
    from cast_relay import NAMES
    parts = [key for key in NAMES if key in state.get("remaining", ())] if state.get("split_editors") else [""]
    links = {}
    for part in parts:
        work = jobdir(job, state) / part / "C" / "临时" / "汉化工作区"
        marker = work / "临时" / ".shiba-font-proof"
        try:
            if not marker.is_file() or marker.resolve() != marker.absolute() or marker.stat().st_size > 32:
                continue
            name = check_path(marker).read_text(encoding="utf8")
            if not re.fullmatch(r"选字[0-9]{2,9}\.html", name):
                continue
            target = work / "工作台校样" / name
            if target.resolve() == target.absolute() and target.is_file():
                from specimen import proof_link
                links[part or "本稿"] = proof_link(check_path(target))
        except (OSError, RuntimeError, UnicodeError, Fault):
            continue  # Stale progress must not prevent dispatch or resume.
    return links


def receive_app(job):
    """The desktop composer supplies the request. Only the base can claim it, once."""
    from cast_flow import declared, save
    thread = os.environ.get("CODEX_THREAD_ID", "").lower()
    if not re.fullmatch(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", thread) or not thread.strip("0-"):
        thread = ""  # The return link is optional on hosts without an ID.
    with lock(job, wait=True):
        s = load(job)
        require(s.get("desk_app") and s.get("entrypoint") == "codex" and s.get("model_led")
                and not s.get("desk_tools"), "OTHER_ENTRY")
        owner = s.get("app_thread")
        if owner and thread and owner != thread:
            return dict(action="open_thread", phase=s["phase"], thread=owner,
                        sender_note="本任务已有基座，请回原对话继续，不再派工。")
        if s["phase"] != "SCOPE":
            return dict(action="resume", phase=s["phase"], version=s["version"],
                        status=f"python -B -X utf8 {ps_path(SKILL / 'scripts' / 'cast_flow.py')} status {ps_path(job)} --next",
                        sender_note="已接手。沿用原任务和已派岗位，不重复开工。")
        if thread and not owner:
            s["app_thread"] = thread
            save(job, s)
        declared(job, s)
    return ticket(job, next_step=True)


def ticket(job, *, next_step=False):
    """Return role briefs without launching threads or inspecting production work."""
    from cast_flow import MD, ROLE, thread_title
    with lock(job, wait=True):
        state = load(job)
        if not next_step:
            check_channel(state)
            return _ticket(job, state)
        phase = state["phase"]
        result = dict(phase=phase, version=state["version"], job=str(job))
        # Each Codex shell call starts fresh. Return commands that do not rely on $f or $j.
        flow = "python -B -X utf8 " + ps_path(SKILL / "scripts" / "cast_flow.py")
        if phase in ROLE and not state.get("resume_phase"):
            check_channel(state)
            cli = state.get("entrypoint") == "cli"
            if links := font_proofs(job, state):
                result["font_proofs"] = links
            if phase == "LOCALIZE" and state.get("split_editors"):
                from cast_relay import brief, NAMES
                tickets = []
                for key in state["remaining"]:
                    require(key in NAMES, "ORDER")
                    item = dict(state, active_part=key)
                    tickets.append(dict(key=key, title=thread_title(job, item), prompt=brief(job, item)))
                note = ("各稿独立，先发齐新票再等。每位主编只收自己的 prompt 和本稿协作设置。已开工的续原会话。"
                        if cli else "每张票交给独立主编，原样发票，已开工的续原会话。只转交本稿必要的委托信息。")
                result.update(action="native_tasks" if cli else "create_threads", tickets=tickets,
                              sender_note=note + FONT_RELAY,
                              status=f"{flow} status {ps_path(job)}")
                return result
            # This note belongs to the sender. Keep the role ticket free of routing advice.
            note = "仅供派工者。原样使用 title 和 prompt。只补本次委托所需的已知事实、范围和页码对应，不追加推测、泛化警告或预设结论。"
            result.update(action="native_task" if cli else "create_thread",
                          sender_note=note + (FONT_RELAY if phase == "LOCALIZE" else ""),
                          title=thread_title(job, state), prompt=_ticket(job, state),
                          status=f"{flow} status {ps_path(job)}")
        elif phase == "REVIEW":
            result.update(action="review", file=str(job / "A" / MD),
                          after_approval=f"{flow} approve {ps_path(job)} --version {state['version']} --next")
        elif phase == "DONE":
            edition = jobdir(job, state)
            files = {}
            if state["mode"] == "md":
                files["人物稿"] = str(job / "A" / MD)
            if state["mode"] in ("full", "ja"):
                files["日文附页"] = str(edition / "B" / "pages")
                if state.get("insert"):
                    files["日文合刊"] = str(edition / "日文合刊")
            if state["mode"] in ("full", "localize"):
                where = edition / "C" / "临时" / "汉化工作区" if state.get("model_led") else editor(edition, state)
                files["汉化交付"] = str(where / "交付")
            result.update(action="done", files=files)
        return result


def _ticket(job, state):
    if state.get("model_led") and state["phase"] in ("DESIGN", "SPLIT", "LOCALIZE", "MERGE"):
        from cast_relay import brief
        return brief(job, state)
    if state["phase"] != "LOCALIZE":
        return step(job, "ticket")
    work = workspace(job, state)
    opening = work / "开工说明.txt"
    intro = ("请接着上次的进度继续。" if opening.is_file() and check_path(opening).stat().st_size
             else "你可以帮我汉化这个本子吗？")
    cover = "翻译封面" if state.get("translate_cover") else "保留封面"
    sound = "翻译拟声词" if state.get("translate_sfx") else "保留拟声词"
    if state["mode"] == "full" and not state.get("stripped"):
        inserted = state["handoff"]["inserted"]
        require(inserted and all(re.fullmatch(r"[0-9]{3}\.jpg", n) for n in inserted), "INSERT_CHANGED")
        sheets = "资料附页为 " + "、".join(inserted) + "。通读后只给其余正文连续编号，勿自行删页。"
    else:
        sheets = "原稿内各页按顺序连续编号。"
    card = check_path(SKILL / "references" / "codex-native-c.md")
    visual = f"python -I -B -X utf8 {ps_path(SKILL / 'scripts' / 'cast_visual.py')}"
    finish = f"python -B -X utf8 {ps_path(Path(__file__).resolve())} finish --version {state['version']} --checked"
    return (f"{intro}\n图包地址：原稿/\n"
            f"你是汉化主编。留在本 Codex 对话继续，禁止联网搜索。用原生工具，按提示词限定各岗范围。\n"
            f"本书目录：{work}\n主编入口：{card}\n{EDITOR_GUIDANCE}\n{cover}，{sound}。{sheets}\n"
            f"{specimen_command()}\n"
            f"本书目录可按需测字、看选区、差分和版面：{visual} --help\n"
            f"主编核准后，在本书目录执行以下命令同时确认验收并收尾\n{finish}")


def finish(work, version, *, approved_title=None, checked=False):
    """Validate before pruning. Reuse the ordinary locked, version-checked commits."""
    require(len(work.parents) >= 4 and work.name == "汉化工作区", "WORKSPACE")
    job = work.parents[3]
    with lock(job):
        state = load(job)
        require(state["version"] == version, "OLD_VERSION")
        require(workspace(job, state) == work, "WORKSPACE")
        if not checked or os.path.lexists(work / "验收.txt"):
            acceptance(work)
        from cast_insert import verify_body
        if state["mode"] == "localize" and not state.get("input_digest"):
            original = check_path(work / "原稿", True)
            names = sorted(p.name for p in original.iterdir())
            require(names and all(re.fullmatch(rf"{i:03}\.(?:jpg|webp|png|bmp|tif)", name)
                                  for i, name in enumerate(names, 1)), "BOOK_FORMAT")
            state = dict(state, body_count=len(names), insert_hashes=[])
        # Full books need the delivery check before any sheets are removed.
        # Newly fingerprinted direct books verify inside the submit lock.
        if not state.get("input_digest"):
            verify_body(work, state, approved_title=approved_title)
    if state["mode"] == "full" and not state.get("stripped"):
        step(job, "strip-c", version)
    return step(job, "submit-c", version, approved_title=approved_title if state.get("input_digest") else None,
                chief_checked=checked)


def explain(exc):
    code = exc.args[0]
    help_text = {
        "CHECK_C": "核对独审结果和定稿，核准后用 --checked 收尾。已有验收记录不一致时请先核对，原记录已保留。",
        "BODY_EXPORT": "按已核准的正文检查交付/zh-cn 和阅读包，保留旧版，不覆盖手调文件。",
        "EMPTY_DELIVERY": "先导出本版正文到交付/zh-cn。",
        "SOURCE_CHANGED": "汉化副本原稿和交接时不符，先核对原稿页序和版本，保留当前工程。",
        "INSERT_CHANGED": "合刊副本和交接版本不符，先核对本版页序，勿手动删附页。",
        "INSERT_REMAINS": "核对资料附页、正文及当前版，勿把内部稿混入交付。",
        "OLD_VERSION": "这张票已过期，请使用当前版本的主编票。",
        "BUSY": "本版正在提交，操作结束后先查进度。",
    }
    message = help_text.get(code, "请在本书目录核对岗位票、输入文件和当前版本。")
    if code == "BODY_EXPORT" and isinstance(exc.__cause__, (ValueError, OSError)):
        message = str(exc.__cause__)[:360] + " " + message
    return f"NEEDS_EDIT {code}  {message}"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["finish"])
    parser.add_argument("--version", required=True, type=int)
    parser.add_argument("--checked", action="store_true", help="主编确认已复核定稿，与收尾一起登记验收")
    parser.add_argument("--title", help="如已核定日文原题，缺包时用本版已验收正文补建，已有包只核对")
    args = parser.parse_args()
    try:
        print(finish(Path.cwd(), args.version, approved_title=args.title, checked=args.checked))
    except Fault as exc:
        print(explain(exc))
        sys.exit(2)
    except Exception:
        print("NEEDS_EDIT CHECK_FILES  请先核对本书路径和交付文件，保留当前工程。")
        sys.exit(2)
