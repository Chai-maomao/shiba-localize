"""柴猫猫工作台的本机诊断工具。不加载项目脚本，不启动模型。"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import getpass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import struct
import sys
import time
import zipfile

STAGES = {
    "full": ("SCOPE", "READ", "REVIEW", "DESIGN", "LOCALIZE", "DONE"),
    "md": ("SCOPE", "READ", "DONE"),
    "ja": ("SCOPE", "READ", "REVIEW", "DESIGN", "DONE"),
    "localize": ("SCOPE", "LOCALIZE", "DONE"),
}
ID = re.compile("[a-f0-9]{32}")
PAGE = re.compile(r"[0-9]{3}\.(?:jpg|png|webp|tif|bmp)")
REVIEWERS = (("原文校对", "source"), ("版面校对", "layout"))
EVENTS = ("workspace", "dispatch", "tool_hint", "access_denied", "retry", "error",
          "trial_failed", "paused", "send_failed", "connection", "autofix", "standby", "review")
MAX_VALUE = (1 << 63) - 1
ERRORS = {
    "ARGUMENT": (2, "参数不完整或格式不正确，请用命令后跟 -h 查看用法。"),
    "ROOT_REQUIRED": (2, "开发目录下请用 --root 指定工作台根目录。"),
    "INVALID_ID": (2, "任务 ID 应为 4 至 32 位十六进制字符。"),
    "INPUT": (2, "需要非空 UTF-8 标准输入，回复最长 16000 个字符。"),
    "TERMINAL": (2, "attach 需要本机交互终端，自动化请使用 status、watch 和对应操作命令。"),
    "CONFIRM": (2, "这项操作可能消耗模型额度，请显式传入 --confirm。"),
    "NOT_FOUND": (3, "未找到任务，请用 list 核对根目录与任务 ID。"),
    "AMBIGUOUS": (3, "多个任务共享此前缀，请使用更长的 ID。"),
    "ROOT": (3, "本机工作台根目录不存在或不可用。"),
    "UNSAFE": (4, "发现链接、特殊文件或非本机路径，已拒绝。"),
    "INVALID_DATA": (4, "工作台元数据缺失、格式异常或过大。"),
    "IO": (4, "读取本地元数据失败，请检查文件权限或稍后重试。"),
    "STALE": (4, "任务阶段、稿次或操作票据已变化，请重新查询状态。"),
    "BUSY": (4, "工作台正在处理其他操作，请稍后重试。"),
    "NOT_READY": (4, "工作台尚未就绪，请在窗口中检查运行环境。"),
    "GATE": (4, "请先在工作台处理人工确认、校样或待机提问。"),
    "SOURCE": (4, "请在新建页选择完整制作，或显式提供有效的本机原稿路径。"),
    "OFFLINE": (5, "未连接本机工作台，请打开同一根目录下支持 CLI 的新版工作台。"),
    "PROTOCOL": (5, "工作台接口版本不匹配，或未能验证本机连接。"),
    "INCOMPLETE": (6, "结构检查发现缺项或不一致，请查看 issues。"),
    "INSTALL": (6, "工作台安装结构不完整，请查看 missing。"),
    "UNCERTAIN": (7, "未收到操作回执，可能已受理。先核对 live 和 list，勿直接重发。"),
    "INTERRUPTED": (130, "已结束本次查询。工作台任务不受影响。"),
}


class Problem(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def ensure(ok, code="INVALID_DATA"):
    if not ok:
        raise Problem(code)


def number(value, maximum=MAX_VALUE):
    ensure(type(value) is int and 0 <= value <= maximum)
    return value


def unique(pairs):
    obj = dict(pairs)
    ensure(len(obj) == len(pairs))
    return obj


def decode(raw):
    try:
        value = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
    except (ValueError, RecursionError):
        raise Problem("INVALID_DATA") from None
    ensure(isinstance(value, dict))
    return value


def local_root(raw):
    if not raw:
        here = Path(__file__).absolute()
        ensure(tuple(x.lower() for x in here.parts[-4:-1]) == (".agents", "desk", "bin"),
               "ROOT_REQUIRED")
        raw = here.parents[3]
    path = Path(os.path.abspath(raw))
    if os.name == "nt":
        ensure(re.fullmatch("[a-zA-Z]:", path.drive) and ":" not in str(path)[2:], "UNSAFE")
        import ctypes
        ensure(ctypes.windll.kernel32.GetDriveTypeW(str(path.anchor)) in (2, 3, 6), "UNSAFE")
    else:
        ensure(not str(path).startswith("//"), "UNSAFE")
    ensure(probe(path, folder=True), "ROOT")
    return path


def plain(info):
    ensure(not stat.S_ISLNK(info.st_mode) and
           not (getattr(info, "st_file_attributes", 0) & 0x400), "UNSAFE")
    ensure(stat.S_ISDIR(info.st_mode) or (stat.S_ISREG(info.st_mode) and info.st_nlink == 1),
           "UNSAFE")
    return info


def probe(path, folder=False):
    # Do not resolve a path through a link, including a junction at any parent.
    try:
        for part in reversed(path.parents):
            ensure(stat.S_ISDIR(plain(part.lstat()).st_mode), "UNSAFE")
        info = plain(path.lstat())
    except FileNotFoundError:
        return None
    ensure(stat.S_ISDIR(info.st_mode) == folder, "UNSAFE")
    return info


def files(folder, maximum=4096):
    if not probe(folder, folder=True):
        return {}
    items = {}
    with os.scandir(folder) as it:
        for entry in it:
            ensure(len(items) < maximum)
            # Windows DirEntry.stat() omits nlink and file ID. Always request full metadata.
            items[entry.name] = plain(os.lstat(entry.path))
    return items


def metadata(path, limit=524288, optional=False, *, checked=None):
    # A receipt listing already verified its parents and lstat'd each file. Compare the
    # opened handle to that snapshot before reading, even if the directory was renamed.
    info = probe(path) if checked is None else checked
    if not info and optional:
        return None
    ensure(info and stat.S_ISREG(info.st_mode) and 0 < info.st_size <= limit)
    with path.open("rb") as f:
        opened = plain(os.fstat(f.fileno()))
        ensure(os.path.samestat(info, opened), "UNSAFE")
        raw = f.read(limit + 1)
    ensure(len(raw) <= limit)
    return decode(raw)


def task_index(root):
    directory = root / ".cast-jobs"
    if not probe(directory, True):
        return []
    found = []
    with os.scandir(directory) as entries:
        for entry in entries:
            if not ID.fullmatch(entry.name):
                continue
            info = entry.stat(follow_symlinks=False)
            if stat.S_ISDIR(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400:
                found.append((getattr(info, "st_birthtime", info.st_ctime), entry.name))
    return [key for _, key in sorted(found, reverse=True)]


def resolve(root, key):
    ensure(isinstance(key, str) and re.fullmatch("[0-9A-Fa-f]{4,32}", key), "INVALID_ID")
    matches = [name for name in task_index(root) if name.startswith(key.lower())]
    ensure(matches, "NOT_FOUND")
    ensure(len(matches) == 1, "AMBIGUOUS")
    return root / ".cast-jobs" / matches[0]


def short(key, index):
    size = 8
    while size < 32 and any(x != key and x.startswith(key[:size]) for x in index):
        size += 1
    return key[:size]


def stages_for(state):
    stages = STAGES[state["mode"]]
    if state.get("split_editors") and "LOCALIZE" in stages:
        i = stages.index("LOCALIZE")
        return stages[:i] + ("SPLIT", "LOCALIZE", "MERGE") + stages[i+1:]
    return stages


def status_of(folder):
    raw = metadata(folder / "status.json")
    phase, mode = raw.get("phase"), raw.get("mode")
    ensure(isinstance(mode, str) and mode in STAGES and phase in stages_for(raw))
    version = number(raw.get("version"), 9999)
    resume = raw.get("resume_phase", "")
    path = stages_for(raw)
    at = path.index(phase)
    ensure(resume == "" or (at + 1 < len(path) and path[at + 1] == resume))
    for field in ("translate_cover", "translate_sfx", "stripped"):
        ensure(type(raw.get(field, False)) is bool)
    count = raw.get("body_count")
    if count is not None:
        ensure(number(count, 999) > 0)
    flags = {}
    if raw.get("model_led"): flags["model_led"] = True
    if raw.get("entrypoint") == "codex" and raw.get("desk_app") is True:
        flags["app_base"] = True
    if raw.get("split_editors"):
        flags["split_editors"] = True
        if raw.get("active_part") in ("对象一", "对象二"):
            flags["active_part"] = raw["active_part"]
    return dict(phase=phase, mode=mode, version=version, resume_phase=resume or None, **flags,
                body_pages=count, translated_cover=raw.get("translate_cover", False),
                translated_sfx=raw.get("translate_sfx", False), stripped=raw.get("stripped", False))


def usage(folder):
    data = metadata(folder / ".desk-usage.json", 8388608, optional=True)
    if data is None:
        return None
    rows = data.get("Sessions")
    ensure(isinstance(rows, list) and type(data.get("EarlierUnknown", False)) is bool)
    counts = dict.fromkeys(("Input", "Cached", "Output", "Reasoning", "Total"), 0)
    pending = 0
    for row in rows:
        ensure(isinstance(row, dict) and type(row.get("Pending", False)) is bool)
        for key in counts:
            counts[key] += number(row.get(key, 0))
        pending += int(row.get("Pending", False) or not row.get("Total"))
    return dict(total=counts["Total"] or None, input=counts["Input"], output=counts["Output"],
                cached_input=counts["Cached"], reasoning_output=counts["Reasoning"],
                sessions=len(rows), pending=pending, earlier_unknown=data.get("EarlierUnknown", False),
                complete=bool(rows) and not pending and not data.get("EarlierUnknown", False))


def metrics(folder):
    data = metadata(folder / ".desk-metrics.json", 1048576, optional=True)
    if data is None:
        return None
    ensure(data.get("schema") == 1 and isinstance(data.get("stages"), dict))
    stages = {}
    total = dict.fromkeys(EVENTS, 0)
    for key, values in data["stages"].items():
        ensure(re.fullmatch("[0-9]{1,4}:(SCOPE|READ|REVIEW|DESIGN|SPLIT|LOCALIZE|MERGE|DONE)", key)
               and isinstance(values, dict))
        stages[key] = {k: number(values[k]) for k in EVENTS if k in values}
        for k, v in stages[key].items():
            total[k] += v
    last = data.get("last_event")
    ensure(last is None or last == "started" or last in EVENTS)
    return dict(scope="observed_events", workspace=total["workspace"], dispatch=total["dispatch"],
                review=total["review"], last_event=last,
                errors={k: total[k] for k in EVENTS[2:10] if total[k]},
                autofix=total["autofix"], standby=total["standby"], stages=stages)


def valid_file(info):
    return bool(info and stat.S_ISREG(info.st_mode) and info.st_size)


def page_count(items, pattern):
    return sum(1 for name, info in items.items() if re.fullmatch(pattern, name) and valid_file(info))


def workspace(edition):
    return edition / "C" / "临时" / "汉化工作区"


def index_of(work):
    rows = metadata(work / "校对台账" / "页序.json", optional=True)
    if rows is None:
        return {}
    ensure(0 < len(rows) <= 999 and set(rows) == {f"{i:03}" for i in range(1, len(rows) + 1)})
    ensure(all(isinstance(s, str) and s.startswith("原稿/") and PAGE.fullmatch(s[3:])
               for s in rows.values()))
    order = [int(rows[n][3:6]) for n in sorted(rows)]
    ensure(order[0] > 0 and order == sorted(set(order)))
    return rows


def progress(folder, state):
    """Use file counts only. No manuscript, image, prose, or receipt is opened."""
    edition = folder / f"v{state['version']:03}"
    phases = stages_for(state)
    at = phases.index(state["phase"])
    summary = {}
    for i, name in enumerate(phases):
        complete = i < at or (i == at and (state["resume_phase"] or name == "DONE"))
        row = summary[name] = {"state": "complete" if complete else "current" if i == at else "pending"}
        if i > at:
            continue
        if state.get("model_led") or state.get("split_editors"):
            if name == "LOCALIZE" and state.get("active_part"):
                row["active_part"] = state["active_part"]
            continue
        if name == "READ":
            row.update(markdown=valid_file(probe(folder / "A" / "人物.md")),
                       portraits=page_count(files(folder / "A" / "avatars"), r"[\w-]+\.(?:jpg|jpeg|png|webp)"))
        if name == "DESIGN":
            row.update(inserts=page_count(files(edition / "B" / "pages"), r"[0-9]{3}\.jpg"),
                       album=page_count(files(edition / "日文合刊"), PAGE))
        if name == "LOCALIZE":
            work = workspace(edition / state.get("active_part",""))
            row.update(expected=state["body_pages"] or len(index_of(work)) or None,
                       exported=page_count(files(work / "交付" / "zh-cn"), r"[0-9]{3}\.jpg"),
                       receipts={key: page_count(files(work / "校对台账" / role), r"[0-9]{3}\.json")
                                 for role, key in REVIEWERS})
    return summary


def zip_structure(path, info, pictures, expected):
    """Inspect the central directory only. No member is extracted or decoded."""
    if not valid_file(info) or info.st_size < 22:
        return False
    try:
        with path.open("rb") as file:
            ensure(os.path.samestat(info, plain(os.fstat(file.fileno()))), "UNSAFE")
            file.seek(-22, os.SEEK_END)
            sig, disk, other, n, count, size, offset, comment = struct.unpack("<4s4H2LH", file.read(22))
            if (sig != b"PK\x05\x06" or disk or other or comment or n != count or
                    count != len(expected) + 1 or size > 2**20):
                return False
            if offset == 0xffffffff:
                # Standard ZIP64 end records for packages larger than 4 GiB.
                file.seek(-98, os.SEEK_END)
                end = struct.unpack("<4sQ2H2L4Q", file.read(56))
                if end[0:2] != (b"PK\x06\x06", 44) or end[-4:-1] != (n, n, size):
                    return False
                offset = end[-1]
            if offset + size not in (info.st_size - 22, info.st_size - 98):
                return False
            file.seek(offset)
            directory = file.read(size)
            if len(directory) != size:
                return False
            pos = 0
            for name in [""] + expected:
                item = struct.unpack_from("<4s6H3L5H2L", directory, pos)
                sig, _, _, flags, method, _, _, _, _, raw_size, length, extra, note, *_ = item
                pos += 46
                if (sig != b"PK\x01\x02" or flags & 1 or
                        directory[pos:pos+length] != ("zh-cn/" + name).encode("ascii") or
                        method != (zipfile.ZIP_DEFLATED if name else zipfile.ZIP_STORED) or
                        raw_size != (pictures[name].st_size if name else 0)):
                    return False
                pos += length + extra + note
            return pos == len(directory)
    except (KeyError, struct.error, OSError, OverflowError, ValueError):
        return False


def receipt_check(path, role, page, original, checked):
    row = metadata(path, limit=262144, checked=checked)
    ensure(row.get("role") == role and row.get("page") == page)
    ensure(isinstance(row.get("issues"), list) and len(row["issues"]) <= 50)
    hashes = row.get("hashes")
    pair = {original, f"交付/zh-cn/{page}.jpg"}
    ensure(isinstance(hashes, dict) and set(hashes) in
           (pair, pair | {f"工程/{page}-clean.png", f"工程/{page}.json"}))
    ensure(all(isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)
               for value in hashes.values()))
    return hashes, len(row["issues"])


def receipt_current(work, role, page, original, receipt, output, hashes, count):
    """Structure-only diagnostics. Do not open a manuscript, bitmap or lettering plan."""
    path = work / "校对台账" / "进度" / role / (page + ".json")
    if not probe(path):
        # Old books do not have metadata stamps. A newer delivery merits rechecking.
        return valid_file(output) and output.st_mtime_ns <= receipt.st_mtime_ns
    row = metadata(path, limit=2048)
    stamps = row.get("stamps")
    if (row.get("page") != page or row.get("role") != role or row.get("raw") != original[3:]
            or type(row.get("pending")) is not int or row["pending"] != count
            or type(stamps) is not list or len(stamps) != len(hashes) + 1):
        return False
    files_info = [receipt, probe(work / original), output]
    if len(hashes) == 4:
        files_info += [probe(work / "工程" / (page + "-clean.png")), probe(work / "工程" / (page + ".json"))]
    for item, stamp in zip(files_info, stamps):
        if (not valid_file(item) or not isinstance(stamp, list) or len(stamp) != 2
                or not all(type(n) is int for n in stamp)
                or stamp != [item.st_size, item.st_mtime_ns // 100]):
            return False
    return True


def coverage(work, pages, issues, images):
    rows = {}
    fingerprints = {}
    for role, key in REVIEWERS:
        directory = work / "校对台账" / role
        present = files(directory)
        missing, invalid, pending, stale = [], [], [], []
        checked = issue_count = 0
        def inspect(page):
            name = page + ".json"
            if name not in present:
                return page, None, None
            try:
                hashes, count = receipt_check(directory / name, role, page, pages[page], present[name])
                current = images.get(page + ".jpg")
                # Missing deliverables still need the open repair list from the last review.
                if count and not valid_file(current):
                    return page, hashes, count
                if not receipt_current(work, role, page, pages[page], present[name], current, hashes, count):
                    return page, hashes, -1
                return page, hashes, count
            except Problem as exc:
                if exc.code == "UNSAFE":
                    raise
                return page, None, 0

        # Only read independently validated, bounded metadata. Fold results in page order.
        with ThreadPoolExecutor(max_workers=6) as readers:
            for page, hashes, problems in readers.map(inspect, sorted(pages)):
                if hashes is None:
                    (missing if problems is None else invalid).append(page)
                    continue
                fingerprints.setdefault(page, []).append(hashes)
                if problems == -1:
                    stale.append(page)
                elif problems:
                    issue_count += problems
                    pending.append(page)
                else:
                    checked += 1
        extras = len(set(present) - {n + ".json" for n in pages})
        rows[key] = dict(clear=checked, missing=missing, invalid=invalid, pending=pending,
                         issue_count=issue_count, extras=extras, stale=stale)
        if missing or invalid or pending or stale or extras:
            issues.append("review_" + key)
    mismatched = sorted(n for n, pair in fingerprints.items() if len(pair) == 2 and pair[0] != pair[1])
    if mismatched:
        issues.append("review_mismatch")
    rows["mismatch"] = mismatched
    return rows


def verify(folder):
    state = status_of(folder)
    edition = folder / f"v{state['version']:03}"
    stages = stages_for(state)
    issues = []
    if state.get("model_led") or state.get("split_editors"):
        return dict(id=folder.name, scope="model_report", phase=state["phase"],
                    version=state["version"], mode=state["mode"], issues=[], acceptance="by_model")
    result = dict(id=folder.name, scope="structure_only", phase=state["phase"],
                  version=state["version"], mode=state["mode"], issues=issues)
    if "READ" in stages:
        draft = folder / "A"
        md = valid_file(probe(draft / "人物.md"))
        pics = page_count(files(draft / "avatars"), r"[\w-]+\.(?:jpg|jpeg|png|webp)")
        result["cast"] = dict(markdown=md, portraits=pics)
        if not md:
            issues.append("cast")
    if "DESIGN" in stages:
        inserts = files(edition / "B" / "pages")
        album = files(edition / "日文合刊")
        num = page_count(inserts, r"[0-9]{3}\.jpg")
        bound = sorted(n for n, info in album.items() if valid_file(info) and PAGE.fullmatch(n))
        result["japanese"] = dict(inserts=num, album=len(bound))
        if (num < 2 or not valid_file(inserts.get("manifest.json")) or
                set(inserts) != {"manifest.json", *(f"{i:03}.jpg" for i in range(1, num + 1))}):
            issues.append("inserts")
        if (not state["body_pages"] or len(bound) != state["body_pages"] + num
                or len(bound) != len(album) or len(bound) > 999
                or any(int(n[:3]) != i for i, n in enumerate(bound, 1))):
            issues.append("album")
    if "LOCALIZE" in stages:
        work = workspace(edition)
        ledger = index_of(work)
        expected = state["body_pages"] or len(ledger)
        if not ledger or len(ledger) != expected:
            issues.append("review_index")
        delivery = work / "交付"
        contents = files(delivery)
        images = files(delivery / "zh-cn")
        required = [f"{i:03}.jpg" for i in range(1, expected + 1)]
        missing = [n[:3] for n in required if not valid_file(images.get(n))]
        extra = len(set(images) - set(required))
        if not expected or missing or extra:
            issues.append("body")
        zips = [n for n in contents if n.endswith("[中国翻訳].zip")]
        archive = (bool(expected) and len(zips) == 1 and
                   zip_structure(delivery / zips[0], contents[zips[0]], images, required))
        if not archive:
            issues.append("archive")
        acceptance = valid_file(probe(work / "验收.txt"))
        if not acceptance:
            issues.append("receipt")
        if state["mode"] == "full" and not state["stripped"]:
            issues.append("insert_removal")
        result["delivery"] = dict(expected=expected or None, exported=len(required)-len(missing),
                                  missing=missing, extras=extra, archive=archive,
                                  acceptance_file=acceptance)
        result["reviews"] = coverage(work, ledger, issues, images)
    ensure(status_of(folder) == state, "STALE")
    return result


def pipe_name(root):
    tag = hashlib.sha256(str(root).upper().encode("utf-8")).hexdigest()[:24].upper()
    return "\\\\.\\pipe\\ShibaDesk-v1-" + tag


def check_peer(handle):
    """Check server SID and desktop session before sending any text or file path."""
    import ctypes as ct
    from ctypes import wintypes as wt
    from contextlib import ExitStack
    api = ct.WinDLL("kernel32", use_last_error=True)
    adv = ct.WinDLL("advapi32", use_last_error=True)
    api.OpenProcess.restype = wt.HANDLE
    adv.EqualSid.argtypes = [ct.c_void_p, ct.c_void_p]
    pid = wt.DWORD()
    ensure(api.GetNamedPipeServerProcessId(wt.HANDLE(handle), ct.byref(pid)), "PROTOCOL")

    def sid(proc, stack):
        token, length = wt.HANDLE(), wt.DWORD()
        ensure(adv.OpenProcessToken(proc, 8, ct.byref(token)), "PROTOCOL")
        stack.callback(api.CloseHandle, token)
        adv.GetTokenInformation(token, 1, None, 0, ct.byref(length))
        ensure(0 < length.value <= 4096, "PROTOCOL")
        data = ct.create_string_buffer(length.value)
        ensure(adv.GetTokenInformation(token, 1, data, length, ct.byref(length)), "PROTOCOL")
        return data

    with ExitStack() as stack:
        ident = wt.DWORD()
        sessions = []
        users = []
        for process in (os.getpid(), pid.value):
            ensure(api.ProcessIdToSessionId(process, ct.byref(ident)), "PROTOCOL")
            sessions.append(ident.value)
            p = wt.HANDLE(api.OpenProcess(0x1000, False, process))
            ensure(p.value, "PROTOCOL")
            stack.callback(api.CloseHandle, p)
            users.append(sid(p, stack))
        ensure(sessions[0] == sessions[1] and
               adv.EqualSid(*(ct.c_void_p.from_buffer(u).value for u in users)), "PROTOCOL")


def exchange(root, payload):
    if os.name != "nt":
        raise Problem("OFFLINE")
    import _winapi as win
    name = pipe_name(root)
    try:
        win.WaitNamedPipe(name, 500)
        # Open locally, overlapped and with SECURITY_SQOS_PRESENT | SECURITY_IDENTIFICATION.
        handle = win.CreateFile(name, 0xC0000000, 0, 0, 3, 0x40110000, 0)
    except OSError:
        raise Problem("OFFLINE") from None
    deadline = time.monotonic() + 6
    failure = "PROTOCOL"

    def complete(op):
        remaining = max(0, int(1000 * (deadline - time.monotonic())))
        if win.WaitForSingleObject(op.event, remaining) != 0:
            op.cancel()
            raise Problem(failure)
        n, error = op.GetOverlappedResult(True)
        ensure(not error and n, failure)
        return n

    try:
        check_peer(handle)
        packet = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
        ensure(len(packet) <= 131072, "INPUT")
        if payload["command"] != "live":
            failure = "UNCERTAIN"
        op, _ = win.WriteFile(handle, packet, True)
        ensure(complete(op) == len(packet), failure)
        data = bytearray()
        while not data.endswith(b"\n"):
            op, _ = win.ReadFile(handle, 4096, True)
            complete(op)
            data.extend(op.getbuffer())
            ensure(len(data) <= 16384, failure)
        try:
            return decode(bytes(data))
        except Problem:
            raise Problem(failure) from None
    except KeyboardInterrupt:
        if failure == "UNCERTAIN":
            raise Problem(failure) from None
        raise
    except OSError:
        raise Problem(failure) from None
    finally:
        win.CloseHandle(handle)


def request(root, command, **kwargs):
    answer = exchange(root, dict(schema=1, command=command, **kwargs))
    failure = "PROTOCOL" if command == "live" else "UNCERTAIN"
    ensure(isinstance(answer, dict) and answer.get("schema") == 1, failure)
    if answer.get("ok") is not True:
        code = answer.get("code")
        raise Problem(code if isinstance(code, str) and code in ERRORS else failure)
    if command != "live":
        ensure(answer.get("accepted") is True and answer.get("action") == command, failure)
        return dict(accepted=True, action=command)
    # Project even a local response onto a closed schema; never relay arbitrary pipe fields.
    state, action = answer.get("state"), answer.get("action")
    ensure(state in ("idle", "starting", "running", "standby", "html", "review",
                     "done", "boundary", "question", "paused", "app"), failure)
    ensure(action in (None, "start", "reply", "steer", "continue"), failure)
    ensure(type(answer.get("ready")) is bool and type(answer.get("busy")) is bool, failure)
    job, phase, version = (answer.get(k) for k in ("id", "phase", "version"))
    if job is not None:
        ensure(isinstance(job, str) and ID.fullmatch(job) and phase in stages_for(dict(mode="full",split_editors=True))
               and type(version) is int and 0 <= version <= 9999, failure)
    else:
        ensure(phase is None and version is None, failure)
    if kwargs.get("job"):
        ensure(job == kwargs["job"], "STALE")
    ticket = answer.get("ticket")
    ensure((action is None and ticket is None) or
           (action and isinstance(ticket, str) and ID.fullmatch(ticket)), failure)
    info = dict(connected=True, ready=answer["ready"], busy=answer["busy"], state=state,
                id=job, phase=phase, version=version, action=action, ticket=ticket)
    if answer.get("appBase") is True or state == "app":
        ensure(action is None, failure)
        info["app_base"] = True
    # Optional for older desks. Do not expose paths, account details or provider URLs.
    cli = answer.get("cli")
    if (isinstance(cli, dict) and cli.get("channel") in ("desktop", "standalone")
            and cli.get("backend") in ("codex", "api") and isinstance(cli.get("version"), str)
            and len(cli["version"]) <= 64
            and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][a-zA-Z0-9.+-]+)?", cli["version"])):
        info["cli"] = {field: cli[field] for field in ("channel", "backend", "version")}
    p = answer.get("reported")
    if p is not None:
        ensure(isinstance(p, dict) and type(p.get("current")) is int and type(p.get("total")) is int
               and 0 <= p["current"] <= p["total"] <= 99999 and p["total"], failure)
        info["reported"] = dict(current=p["current"], total=p["total"])
    return info


def live_info(root, args, key=""):
    if args.offline:
        return dict(connected=False, reason="disabled")
    try:
        return request(root, "live", job=key)
    except Problem as exc:
        if key and exc.code not in ("OFFLINE", "PROTOCOL"):
            raise
        return dict(connected=False, reason=exc.code)


def checkpoint(folder, state, runtime, connected):
    """Expose coarse progress only. An offline record never proves whether a worker is live."""
    if state["phase"] in ("REVIEW", "DONE") or state["resume_phase"]:
        return None
    row = metadata(folder / ".desk-resume.json", 4096, optional=True)
    if row is None:
        return None
    ensure(type(row.get("schema")) is int and row["schema"] == 1)
    epoch = row.get("epoch")
    ensure(isinstance(epoch, str) and re.fullmatch("(?:[0-9a-f]{32})?", epoch))
    status = metadata(folder / "status.json")
    if (row.get("phase") != state["phase"] or number(row.get("version"), 9999) != state["version"]
            or epoch != status.get("epoch", "")):
        return None
    recorded = row.get("state")
    ensure(recorded in ("running", "standby", "html", "paused", "stopped"))
    stamp = number(row.get("savedAt"), 253402214399)
    ensure(stamp >= 1577836800)
    total = number(row.get("total"), 99999)
    current = number(row.get("current"), total)
    unit = row.get("unit")
    ensure(unit in (("pages", "steps") if total else ("",)))
    pending = recorded in ("running", "standby", "html")
    interrupted = pending and runtime in ("question", "paused") if connected else None
    return dict(state=recorded, saved_at=stamp, interrupted=interrupted,
                reported=dict(current=current, total=total, unit=unit) if total else None)


def summarize(folder, info, detailed=False):
    state = status_of(folder)
    runtime = "unknown"
    if info.get("id") == folder.name:
        ensure((info["phase"], info["version"]) == (state["phase"], state["version"]), "STALE")
        runtime = info["state"]
    elif state["phase"] in ("DONE", "REVIEW"):
        runtime = state["phase"].lower()
    elif state["resume_phase"]:
        runtime = "boundary"
    elif info.get("connected"):
        runtime = "paused"
    if state.get("app_base") and state["phase"] not in ("DONE", "REVIEW"):
        runtime = "app"
    result = dict(id=folder.name, state=runtime, **state)
    if detailed:
        result["live"] = info
    warnings = []
    try:
        last = checkpoint(folder, state, runtime, info.get("connected", False))
        if last:
            result["last_run"] = last
    except (Problem, OSError) as err:
        if isinstance(err, Problem) and err.code == "UNSAFE":
            raise
        warnings.append("checkpoint_unavailable")
    for field, reader in (("tokens", usage), ("tools", metrics)):
        try:
            value = reader(folder)
        except (Problem, OSError) as err:
            if isinstance(err, Problem) and err.code == "UNSAFE":
                raise
            warnings.append(field + "_unavailable")
            value = None
        if detailed:
            result[field] = value
        elif field == "tokens":
            result["tokens"] = value["total"] if value else None
        else:
            result["workspace_calls"] = value["workspace"] if value else None
    if detailed:
        result["progress"] = progress(folder, state)
        ensure(status_of(folder) == state, "STALE")
    if warnings:
        result["warnings"] = warnings
    return result


def list_jobs(root, args):
    info = live_info(root, args)
    index = task_index(root)
    items = []
    for key in index[:args.limit]:
        try:
            row = summarize(root / ".cast-jobs" / key, info)
        except (Problem, OSError) as err:
            row = dict(id=key, error=err.code if isinstance(err, Problem) else "IO")
        row["short"] = short(key, index)
        items.append(row)
    return dict(items=items, total=len(index), connected=info["connected"],
                **({"reason": info["reason"]} if not info["connected"] else {}))


def doctor(root, args):
    scripts = root / ".agents" / "skills" / "koharu-lettering-zh" / "scripts"
    binary = root / ".agents" / "desk" / "bin"
    probes = {"workflow": scripts / "cast_flow.py", "boundary": scripts / "cast_rollback.py",
              "review": scripts / "desk_review.py", "adapter": binary / "workspace_tools.py",
              "cli": binary / "desk_cli.py"}
    missing = [name for name, path in probes.items() if not valid_file(probe(path))]
    info = live_info(root, args)
    return dict(python=list(sys.version_info[:2]), missing=missing, live={
        key: info[key] for key in ("connected", "ready", "busy", "reason", "cli") if key in info
    })


def cli_caption(live):
    info = live.get("cli")
    if not info:
        return ""
    source = "桌面内置 CLI" if info["channel"] == "desktop" else "独立 CLI"
    return "  " + source + " " + info["version"] + (" · 自定义 API" if info["backend"] == "api" else "")


def read_line(prompt, private=False):
    try:
        if private:
            return getpass.getpass(prompt, stream=sys.stderr).strip()
        print(prompt, file=sys.stderr, end="", flush=True)
        return input().strip()
    except (EOFError, OSError):
        raise Problem("INPUT") from None


def get_input(source=False, private=False):
    try:
        if sys.stdin.isatty():
            value = read_line("原稿绝对路径（隐藏输入）> " if source else "消息 > ", source or private)
            ensure(value and "\x00" not in value and
                   len(value.encode("utf-16-le")) <= (64000 if source else 32000), "INPUT")
            return value
        stream = sys.stdin.buffer
        raw = stream.read(131073)
        ensure(0 < len(raw) <= 131072, "INPUT")
        value = raw.decode("utf-8-sig").strip()
        ensure(value and "\x00" not in value and
               len(value.encode("utf-16-le")) <= (64000 if source else 32000), "INPUT")
        return value
    except (AttributeError, UnicodeError, OSError):
        raise Problem("INPUT") from None


def mutate(root, args):
    ensure(not args.offline, "ARGUMENT")
    if args.command == "start":
        ensure(args.confirm, "CONFIRM")
        data = dict(confirm=True)
        if args.source is not None or args.source_stdin:
            ensure(not args.ticket, "ARGUMENT")
            path = get_input(True) if args.source_stdin else args.source
            ensure(re.match(r"^[a-zA-Z]:[\\/]", path) and not any(c in path[2:] for c in "\0:\r\n"),
                   "SOURCE")
            data.update(source=path, translate_cover=args.translate_cover, translate_sfx=args.translate_sfx is not False)
        else:
            ensure(not args.translate_cover and args.translate_sfx is None and args.ticket and
                   ID.fullmatch(args.ticket), "ARGUMENT")
            data["ticket"] = args.ticket
        return request(root, "start", **data)
    ensure(ID.fullmatch(args.ticket) and 0 <= args.version <= 9999, "ARGUMENT")
    folder = resolve(root, args.job)
    before = status_of(folder)
    ensure((before["phase"], before["version"]) == (args.phase, args.version), "STALE")
    ensure(args.phase not in ("REVIEW", "DONE"), "GATE")
    data = dict(job=folder.name, phase=args.phase, version=args.version, ticket=args.ticket)
    if args.command == "continue":
        ensure(args.confirm, "CONFIRM")
        data["confirm"] = True
    else:
        ensure(args.phase != "SCOPE" and not before["resume_phase"], "GATE")
        data["message"] = get_input(private=args.private)
    return request(root, args.command, **data)



class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's default includes the original argument, potentially a path or message.
        raise Problem("ARGUMENT")


def parser():
    def options():
        return Parser(add_help=False, allow_abbrev=False, argument_default=argparse.SUPPRESS)

    base, output, offline = options(), options(), options()
    base.add_argument("--root", metavar="DIR", help="工作台根目录，安装位置可省略")
    offline.add_argument("--offline", action="store_true", help="只读本机元数据，不连接工作台")
    formatting = output.add_mutually_exclusive_group()
    formatting.add_argument("--text", action="store_true", help="精简文本，方便终端使用")
    formatting.add_argument("--json", action="store_true", help="输出 JSON（默认）")
    p = Parser(prog=r".\shiba.cmd", description="柴猫猫工作台 · 本地诊断和会话控制",
               epilog=r"在工作台目录运行 .\shiba.cmd list --text 查看任务，随后用 "
                      r".\shiba.cmd attach 6ab47e91 --messages 对话。",
               parents=[base, output, offline], allow_abbrev=False)
    sub = p.add_subparsers(dest="command", required=True)
    for cmd, help_text in (
            ("list", "列任务，默认不含文件名和路径"),
            ("status", "阶段进度、用量、工具计数和可用操作"),
            ("watch", "持续观察任务，默认逐行 JSON"),
            ("attach", "绑定单个任务，按回车刷新，直接回复或补充指令"),
            ("verify", "只核对产物结构与两岗校对覆盖"),
            ("doctor", "自检安装结构及工作台连接"),
            ("live", "查看当前工作台及可用操作票据"),
            ("start", "启动完整制作，可能消耗额度"),
            ("reply", "从 UTF-8 标准输入回复本次待机"),
            ("steer", "从 UTF-8 标准输入为当前执行轮次补充指令"),
            ("continue", "继续已暂停的任务，可能消耗额度")):
        shared = [base]
        if cmd != "attach":
            shared.append(output)
        if cmd in ("status", "watch", "list", "verify", "doctor"):
            shared.append(offline)
        q = sub.add_parser(cmd, parents=shared, help=help_text, description=help_text,
                           allow_abbrev=False)
        if cmd in ("status", "watch", "verify", "reply", "steer", "continue", "live", "attach"):
            q.add_argument("key", nargs="?", help="完整或唯一的短 ID")
            q.add_argument("--job", help="也可用 --job 指定任务")
        if cmd in ("attach", "steer", "reply"):
            q.add_argument("--private", action="store_true", help="在终端隐藏当前输入")
        if cmd == "attach":
            q.add_argument("--messages", action="store_true", help="仅在交互终端显示本节点公开回复，可能涉及作品内容")
            q.epilog = "输入 /help 查看命令，/quit 离开。默认只显示进度。"
        if cmd == "list":
            q.add_argument("--limit", type=int, default=30, help="最多 500 条，默认 30")
        if cmd == "watch":
            q.add_argument("--interval", type=float, default=3, help="秒数，默认 3")
            q.add_argument("--count", type=int, default=0, help="轮询次数，0 表示持续观察")
            q.add_argument("--changes-only", action="store_true", help="有变化时才输出")
            q.add_argument("--until-action", action="store_true", help="遇待机、校样、暂停、定稿或完成时退出")
        if cmd in ("reply", "steer", "continue"):
            q.add_argument("--phase", required=True, choices=stages_for(dict(mode="full",split_editors=True)), help="预期阶段")
            q.add_argument("--version", type=int, required=True, help="预期稿次")
            q.add_argument("--ticket", required=True, help="从 live 或 status 取得本次操作票据")
        if cmd in ("start", "continue"):
            q.add_argument("--confirm", action="store_true", help="确认提交，可能消耗额度")
        if cmd == "start":
            source = q.add_mutually_exclusive_group(required=True)
            source.add_argument("--source", metavar="PATH", help="本机原稿的绝对路径")
            source.add_argument("--source-stdin", action="store_true", help="从 UTF-8 标准输入读取原稿路径")
            source.add_argument("--ticket", help="使用新建页已选素材与选项的 live 票据")
            q.add_argument("--translate-cover", action="store_true", help="翻译封面")
            q.add_argument("--translate-sfx", action=argparse.BooleanOptionalAction, default=None, help="默认翻译拟声词，用 --no-translate-sfx 保留原字")
    return p


PHASE_LABELS = {"SCOPE": "调度确认", "READ": "整理人物", "REVIEW": "作者定稿", "DESIGN": "日文制页",
                "SPLIT": "分段插页", "LOCALIZE": "简中汉化", "MERGE":"合稿收尾", "DONE": "已完成"}
STATE_LABELS = {"unknown": "运行状态未知", "idle": "空闲", "starting": "正在创建", "running": "执行中",
                "standby": "待机", "html": "等校样回执", "review": "等你确认", "done": "已完成",
                "boundary": "阶段末尾", "question": "等你处理", "paused": "已暂停"}
EVENT_LABELS = dict(zip(EVENTS, ("调用工具", "派工", "工具提示", "权限拒绝", "重试", "错误",
                                 "试排未通过", "暂停", "发送失败", "连接问题", "自动修正",
                                 "待机", "审校")))
EVENT_LABELS["started"] = "启动"
STATE_LABELS["app"] = "Codex App"


def caption(row):
    phase = PHASE_LABELS[row["phase"]]
    state = STATE_LABELS[row["state"]]
    if row.get("last_run", {}).get("interrupted"):
        state = "上次中断" if row["state"] == "paused" else "上次中断，等你处理"
    return phase if phase == state else phase + " · " + state


def instruction(info):
    if info.get("app_base"):
        return "请在 Codex App 的原对话中继续。"
    if not info.get("connected"):
        return "工作台未连接" if info.get("reason") != "disabled" else "离线查询"
    action = info.get("action")
    if not action:
        return ""
    suffix = " --confirm" if action in ("start", "continue") else ""
    target = "" if not info["id"] else (
        f" {info['id']} --phase {info['phase']} --version {info['version']}")
    return f"{action}{target} --ticket {info['ticket']}{suffix}"


ACTION_LABELS = {"start": "启动完整制作", "reply": "待机回复", "steer": "补充要求", "continue": "继续运行"}
MODE_LABELS = {"full": "完整制作", "md": "仅人物稿", "ja": "日文附页", "localize": "直接汉化"}
ISSUE_NAMES = {"cast": "人物稿", "inserts": "日文附页", "album": "日文合刊", "review_index": "正文页序",
               "body": "正文成图", "archive": "阅读包", "receipt": "验收记录", "insert_removal": "移除附页",
               "review_source": "原文校对", "review_layout": "版面校对", "review_mismatch": "两岗校对版本"}


def as_text(data):
    if not data["ok"] and data["code"] not in ("INCOMPLETE", "INSTALL"):
        return data["code"] + "  " + data["message"]
    cmd = data["command"]
    if cmd == "list":
        lines = [f"共 {data['total']} 项 · " + ("已连接" if data["connected"] else "离线")]
        for row in data["items"]:
            if "error" in row:
                lines.append(f"{row['short']}  {row['error']}")
                continue
            lines.append(f"{row['short']}  {MODE_LABELS[row['mode']]}  v{row['version']:03}  {caption(row)}  "
                         f"{row['tokens'] or '—'} tokens")
        return "\n".join(lines)
    if cmd in ("status", "watch"):
        tokens, tools = data["tokens"], data["tools"]
        stats = "用量未知"
        if tokens and tokens["total"]:
            stats = f"{tokens['total']} tokens · 输入 {tokens['input']} · 缓存 {tokens['cached_input']}"
            if not tokens["complete"]:
                stats += "（不完整）"
        count = tools["workspace"] if tools else "—"
        line = (f"{data['id'][:8]}  {MODE_LABELS[data['mode']]} v{data['version']:03}  {caption(data)}  "
                f"{stats} · 工具 {count}")
        stage = data["progress"][data["phase"]]
        if stage.get("active_part"):
            line += " · " + stage["active_part"]
        measured = data["live"].get("reported")
        if measured:
            line += f" · 上报 {measured['current']}/{measured['total']}"
        if "exported" in stage:
            line += f" · 成图 {stage['exported']}/{stage['expected'] or '?'}"
        if "portraits" in stage:
            line += f" · 头像 {stage['portraits']} 张 · " + ("人物稿已保存" if stage["markdown"] else "尚无人物稿")
        if "inserts" in stage:
            line += f" · 附页 {stage['inserts']} 张"
        if tools and tools["last_event"]:
            line += f" · 最近 {EVENT_LABELS[tools['last_event']]}"
        last = data.get("last_run")
        if last and data["state"] in ("unknown", "paused", "question"):
            last_name = {"running": "执行中", "standby": "等回复", "html": "等校样", "paused": "暂停", "stopped": "手动停止"}
            stamp = time.strftime("%m.%d %H:%M", time.localtime(last["saved_at"]))
            line += f" · 上次记录 {stamp} {last_name[last['state']]}"
            report = last.get("reported")
            if report:
                line += f" · 上次上报 {report['current']}/{report['total']} " + ("页" if report["unit"] == "pages" else "步")
            if last["interrupted"]:
                line += " · 继续会新开会话，沿用已存文件"
        if cmd == "watch":
            return time.strftime("%H:%M:%S  ") + line
        return "\n".join(filter(None, [line, instruction(data["live"])]))
    if cmd == "live":
        identity = (f"{data['id'][:8]}  v{data['version']:03}  {caption(data)}"
                    if data["id"] else STATE_LABELS[data["state"]])
        line = identity if data.get("app_base") else identity + "  " + ("就绪" if data["ready"] else "未就绪") + cli_caption(data)
        return "\n".join(filter(None, [line, instruction(data)]))
    if cmd == "verify":
        if data.get("scope") == "model_report":
            return "本任务由模型核对。工作台只显示模型上报的进度。"
        rows = ["结构与覆盖无缺项（不核正文）"] if data["ok"] else [
            ("待核对" if data["phase"] == "DONE" else "待核对（制作中含后续节点）") +
            "  " + "、".join(ISSUE_NAMES.get(issue, issue) for issue in data["issues"])]
        if "cast" in data:
            rows.append(f"人物稿  {'已生成' if data['cast']['markdown'] else '尚未生成'} · 头像 {data['cast']['portraits']} 张")
        if "japanese" in data:
            rows.append(f"日文合刊  {data['japanese']['album']} 页 · 附页 {data['japanese']['inserts']} 页")
        if "delivery" in data:
            delivery = data["delivery"]
            rows.append(f"正文  {delivery['exported']}/{delivery['expected'] or '?'}")
            if delivery["missing"]:
                rows.append("缺页  " + ", ".join(delivery["missing"]))
            for label, key in REVIEWERS:
                group = data["reviews"][key]
                rows.append(f"{label}  已核 {group['clear']} 页 · 待修 {group['issue_count']} 项")
                for field, title in (("missing", "缺回执"), ("invalid", "回执异常"), ("stale", "需重审"), ("pending", "待修")):
                    if group[field]:
                        rows.append(f"{label} {title}  " + ", ".join(group[field]))
            if data["reviews"]["mismatch"]:
                rows.append("两岗记录版本不一致  " + ", ".join(data["reviews"]["mismatch"]))
        return "\n".join(rows)
    if cmd == "doctor":
        missing = "安装项齐全" if data["ok"] else "缺少 " + ", ".join(data["missing"])
        live = data["live"]
        connection = ("工作台已就绪" if live.get("ready") else "工作台检查中或暂未就绪")
        if not live["connected"]:
            connection = "离线查询" if live.get("reason") == "disabled" else ERRORS["OFFLINE"][1]
        return missing + "  " + connection + cli_caption(live)
    return f"工作台已受理「{ACTION_LABELS.get(cmd, cmd)}」，请通过 live 或 status 确认进展。"


def emit(cmd, data, text_mode, error=None):
    result = dict(schema=1, ok=not error, command=cmd, **data)
    if error:
        result.update(code=error, message=ERRORS[error][1])
    out = as_text(result) if text_mode else json.dumps(result, ensure_ascii=False, separators=(",", ":"))
    print(out, flush=True)
    return ERRORS[error][0] if error else 0


ATTACH_TIPS = ("回车刷新 · /watch 持续观察 · /continue --confirm 继续 · /quit 离开\n"
               "/verify 检查交付 · /last 回看本节点消息（需 --messages）\n"
               "待机时输入答复，运行时输入补充指令。"
               "以 / 开头的消息请多写一个 /。")
ACTION_HINTS = {"reply": "回复待机", "steer": "补充指令", "continue": "已暂停"}


def snapshot(root, args, folder):
    # A transition between the pipe and disk snapshots is normal. Never retry a write.
    for attempt in range(2):
        try:
            info = live_info(root, args, folder.name)
            return summarize(folder, info, detailed=True)
        except Problem as exc:
            if exc.code != "STALE" or attempt:
                raise


class PublicReplies:
    """Opt-in, interactive rendering of public workbench events for this task only."""
    visible = {"Codex", "初译", "嵌字", "原文校对", "版面校对", "计划", "待机", "暂停", "错误",
               "发送失败", "试排未通过", "本条用量"}
    def __init__(self, folder):
        self.folder = folder
        self.path, self.identity, self.offset = None, None, 0
        self.recent = []

    @staticmethod
    def render(raw, phase):
        try:
            event = decode(raw)
        except Problem:
            return ""
        who, at, msg = (event.get(k) for k in ("Title", "At", "Body"))
        if not all(isinstance(x, str) for x in (who, at, msg)) or who not in PublicReplies.visible:
            return ""
        if not re.fullmatch(r"[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}", at):
            return ""
        # A copied terminal line must never act as a control sequence or a command prompt.
        msg = "".join(c for c in msg[:10000] if c.isprintable() or c == "\n").strip()
        if not msg:
            return ""
        if who == "Codex":
            who = PHASE_LABELS[phase]
        return f"{at[-8:]}  {who}\n  │ " + msg.replace("\n", "\n  │ ")

    def poll(self, row):
        phase = row["phase"]
        version = 0 if phase in ("SCOPE", "READ") else row["version"]
        path = self.folder / f".desk-{version:03}-{phase}.jsonl"
        if path != self.path:
            self.path, self.identity, self.offset = path, None, 0
            self.recent = []
        info = probe(path)
        if not info:
            self.identity, self.offset, self.recent = None, 0, []
            return []
        reset = not self.identity or not os.path.samestat(self.identity, info) or info.st_size < self.offset
        if reset:
            # Drop the old journal even when its replacement has no complete line yet.
            self.identity, self.offset, self.recent = None, 0, []
        if not reset and info.st_size == self.offset:
            return []
        cap = 512 * 1024
        start = max(0 if reset else self.offset, info.st_size - cap)
        with path.open("rb") as stream:
            opened = plain(os.fstat(stream.fileno()))
            ensure(os.path.samestat(info, opened), "UNSAFE")
            stream.seek(start)
            raw = stream.read(cap)
        end = raw.rfind(b"\n") + 1
        if not end:
            return []
        self.identity, self.offset = opened, start + end
        rendered = [line for part in raw[:end].splitlines() if (line := self.render(part, phase))]
        self.recent = (self.recent + rendered)[-8:]
        return rendered[-(4 if reset else 12):]


def attach(root, args):
    ensure(sys.stdin.isatty() and sys.stdout.isatty() and not args.offline and
           not getattr(args, "json", False), "TERMINAL")
    folder = resolve(root, args.job)
    print(f"已绑定 {folder.name}\n{ATTACH_TIPS}", flush=True)
    transcript = PublicReplies(folder) if args.messages else None
    if transcript:
        print("已启用本节点公开回复。仅在本终端显示，可能包含作品信息。")
    following = False
    previous = None
    while True:
        try:
            row = snapshot(root, args, folder)
        except KeyboardInterrupt:
            if not following:
                return 0
            following = False
            continue
        info = row["live"]
        ensure(info["connected"], info.get("reason", "OFFLINE"))
        action = info.get("action")
        if row != previous or not following:
            print(as_text(dict(command="watch", ok=True, **row)), flush=True)
        if transcript:
            try:
                for reply in transcript.poll(row):
                    print(reply, flush=True)
            except (Problem, OSError):
                print("公开消息暂不可读，已切回只看状态。请在工作台查看。")
                transcript = None
        previous = row
        if following and row["state"] in ("running", "starting"):
            try:
                time.sleep(2)
            except KeyboardInterrupt:
                following = False
            continue
        following = False
        try:
            line = read_line(ACTION_HINTS.get(action, "仅查看") + " > ", args.private)
        except KeyboardInterrupt:
            return 0
        if not line or line == "/status":
            continue
        if line == "/quit":
            return 0
        if line == "/help":
            print(ATTACH_TIPS)
            continue
        if line == "/last":
            if transcript is None:
                print("请在工作台查看，或用 attach 任务ID --messages 接入本节点公开回复。")
            else:
                # The desktop may have deleted the journal while the prompt waited for input.
                try:
                    transcript.poll(row)
                    print("\n".join(transcript.recent) or "本节点暂无公开消息。")
                except (Problem, OSError):
                    transcript = None
                    print("公开消息暂不可读，已切回只看状态。")
            continue
        if line == "/verify":
            try:
                report = verify(folder)
                print(as_text(dict(command="verify", ok=not report["issues"], code="INCOMPLETE", **report)))
            except (Problem, OSError):
                print("当前暂时无法检查交付，请稍后重试。")
            continue
        if line == "/watch":
            following = True
            continue
        # Use exactly the operation, ticket and turn shown before input. No auto-resend.
        details = dict(job=folder.name, phase=row["phase"], version=row["version"], ticket=info["ticket"])
        if line == "/continue --confirm" and action == "continue":
            details["confirm"] = True
        elif action in ("reply", "steer") and (not line.startswith("/") or line.startswith("//")):
            message = line[1:] if line.startswith("//") else line
            if "\x00" in message or len(message.encode("utf-16-le")) > 32000:
                print(ERRORS["INPUT"][1])
                continue
            details["message"] = message
        else:
            print("未提交。请确认当前状态，输入 /help 查看可用操作。")
            continue
        try:
            request(root, action, **details)
            print(f"工作台已受理「{ACTION_LABELS[action]}」。", flush=True)
            if transcript:
                print("正在跟进回复，按 Ctrl+C 可随时补充要求。", flush=True)
                following = True
        except Problem as err:
            if err.code in ("OFFLINE", "PROTOCOL", "UNCERTAIN"):
                raise
            print(err.code + "  " + ERRORS[err.code][1], flush=True)


def run(args):
    cmd = args.command
    if hasattr(args, "job"):
        ensure(not (args.key and args.job), "ARGUMENT")
        args.job = args.job or args.key
        ensure(cmd == "live" or args.job, "ARGUMENT")
    if cmd == "list":
        ensure(1 <= args.limit <= 500, "ARGUMENT")
    if cmd == "watch":
        ensure(math.isfinite(args.interval) and 0.5 <= args.interval <= 3600
               and 0 <= args.count <= 1000000, "ARGUMENT")
    root = local_root(getattr(args, "root", None))
    problem = None
    if cmd == "attach":
        args.text = True
        return attach(root, args)
    if cmd == "list":
        data = list_jobs(root, args)
    elif cmd == "doctor":
        data = doctor(root, args)
        if data["missing"]:
            problem = "INSTALL"
    elif cmd == "live":
        ensure(not args.offline, "ARGUMENT")
        key = resolve(root, args.job).name if args.job else ""
        data = request(root, "live", job=key)
    elif cmd == "verify":
        data = verify(resolve(root, args.job))
        if data["issues"]:
            problem = "INCOMPLETE"
    elif cmd in ("status", "watch"):
        folder = resolve(root, args.job)
        previous = None
        iteration = 0
        while True:
            data = snapshot(root, args, folder)
            if cmd == "status":
                break
            iteration += 1
            if not args.changes_only or previous != data:
                emit(cmd, data, args.text)
            if (args.count and iteration >= args.count or
                    args.until_action and data["state"] in ("review", "done", "boundary", "paused",
                                                            "standby", "html", "question")):
                return 0
            previous = data
            time.sleep(args.interval)
    else:
        data = mutate(root, args)
    return emit(cmd, data, args.text, problem)


def main(argv=None):
    cmd, text_mode = None, False
    try:
        args = parser().parse_args(argv)
        args.text = getattr(args, "text", False) and not getattr(args, "json", False)
        args.offline = getattr(args, "offline", False)
        cmd, text_mode = args.command, args.text
        return run(args)
    except Problem as exc:
        code = exc.code
    except KeyboardInterrupt:
        code = "INTERRUPTED"
    except BrokenPipeError:
        return 0
    except OSError:
        code = "IO"
    except (RecursionError, ValueError, TypeError, OverflowError, UnicodeError):
        code = "INVALID_DATA"
    return emit(cmd, {}, text_mode, code)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())

