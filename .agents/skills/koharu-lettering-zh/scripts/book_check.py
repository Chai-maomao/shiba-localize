"""Read-only checks on exported Koharu pages. No writes to projects or artwork.
See references/review.md. Only the optional new CSV files are written.
"""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
from zipfile import ZipFile, BadZipFile
from collections import Counter, defaultdict

from verify_text import (check, comparable, displayed_text_sizes, layer_index,
                         line_issues, load, marks_only, plain, source_ink_issue)
from proof_checks import DIALOGUE, FIELDS, editorial_hints, proof_issues, read_proofs, template

STEPS = ("原稿找漏", "译意口吻", "清底", "嵌字与点注", "整页连读")
META = ("阅读页", "页ID", "版本", "可见文字", "顶层文字", "隐藏文字",
        "空文字", "纯符号层", "程序发现", "复核提示")
HEADER = (*META, *STEPS, "说明")


def pages(path):
    raw = load(path)
    data = raw.get("pages") if isinstance(raw, dict) else raw
    if not isinstance(data, list) or not data:
        raise ValueError(f"{path.name} 需要有图层信息的逐页对象数组")
    seen = set()
    for n, page in enumerate(data, 1):
        if (not isinstance(page, dict) or not page.get("id") or
                not isinstance(page.get("layers"), list)):
            raise ValueError(f"{path.name} 第 {n} 页缺 ID 或图层，请用完整 get_page 回读")
        if page["id"] in seen:
            raise ValueError(f"{path.name} 第 {n} 页 ID 重复")
        seen.add(page["id"])
    return data


def fingerprint(obj):
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def index_tree(page):
    """Snapshot the parent chain, without storing siblings' changing contents."""
    result = {}
    def visit(layers, parents):
        for item in layers:
            uid = item["id"]
            if uid in result:
                raise ValueError(f"图层 ID 重复 {uid}")
            result[uid] = (item, list(parents))
            if item.get("children"):
                record = {k: v for k, v in item.items() if k != "children"}
                visit(item["children"], (*parents, record))
    visit(page["layers"], ())
    return result


def _stack_crossing(before, after, keys):
    """Detect crossing surviving siblings, including a parent moving as one unit."""
    def positions(pg):
        out = {}
        def visit(items):
            indexes = {row["id"]: i for i, row in enumerate(items)}
            for row in items:
                out[row["id"]] = indexes
                visit(row.get("children", []))
        visit(pg["layers"])
        return out
    left, right = positions(before), positions(after)
    for key in keys & left.keys() & right.keys():
        a, b = left[key], right[key]
        if any((a[x] < a[key]) != (b[x] < b[key]) for x in a.keys() & b.keys()):
            return True
    return False


def preserve(before, after, protected):
    if not protected:
        return []
    if not before:
        return ["有手调层保护清单，缺少 --before 对应页"]
    if not isinstance(protected, list) or len(set(protected)) != len(protected):
        raise ValueError("protected 应为不重复的图层 ID 列表")
    old, new = index_tree(before), index_tree(after)
    errors = []
    for uid in protected:
        if uid not in old or uid not in new:
            errors.append(f"手调层 {uid} 在改前或改后缺失")
        elif any(comparable(x) != comparable(y) for x,y in zip(old[uid],new[uid])):
            errors.append(f"手调层 {uid} 或父组有变化")
    keys = set(protected)
    keys.update(p["id"] for uid in protected if uid in old for p in old[uid][1])
    if _stack_crossing(before, after, keys):
        errors.append("手调层或父组跨过了仍存在的同级层，叠放顺序有变")
    return errors


def visible_text(row):
    t, shown, _ = row
    return shown and t["kind"] == "text" and bool(plain(t["content"]).strip())


def clean_issues(page, clean, ink):
    """Read the state captured while exporting the clean proof, not the restored state."""
    errors = []
    if clean.get("id") != page.get("id") or clean.get("background") != page.get("background") or clean.get("size") != page.get("size"):
        return ["清底快照与成稿的页 ID、底图或尺寸不符"]
    def minus_visibility(rows):
        return [({k:v for k,v in item.items() if k not in ("visible", "children")},
                 minus_visibility(item.get("children", []))) for item in rows]
    if minus_visibility(comparable(page["layers"])) != minus_visibility(comparable(clean["layers"])):
        errors.append("清底与成稿除显隐外还有图层差异，请重新从同一版导出")
    current = layer_index(clean)
    after = layer_index(page)
    # A mask clipped to a text layer disappears with that layer during a
    # clean export. Its own switch, geometry, payload and ancestry must not change.
    inherited = set()
    if any(r[0]["kind"] == "mask" for r in current.values()):
        printed_tree, clean_tree = index_tree(page), index_tree(clean)
        for key, (mask, parents) in printed_tree.items():
            if (mask["kind"] != "mask" or not parents or parents[-1]["kind"] != "text"
                    or key not in clean_tree or not parents[-1].get("visible", True)):
                continue
            clean_mask, clean_parents = clean_tree[key]
            expected = [*parents[:-1], dict(parents[-1], visible=False)]
            if (comparable(mask) == comparable(clean_mask)
                    and comparable(expected) == comparable(clean_parents)):
                inherited.add(key)
    for key, row in current.items():
        if (key in after and row[0]["kind"] not in ("text", "group") and key not in ink
                and key not in inherited
                and (row[1] != after[key][1] or (row[0]["kind"] == "mask"
                     and row[0].get("visible", True) != after[key][0].get("visible", True)))):
            errors.append(f"清底与成稿的非文字层显隐不同 {key}，请核对图形字与修底层")
        if visible_text(row):
            errors.append(f"清底仍有可见文字 {key}")
    for key in ink:
        if key in current and current[key][1]:
            errors.append(f"清底仍有指定的图形字 {key}")
    return errors


def reconcile(regions, current, graphics):
    """Each independently noted source region must be addressed or explained."""
    problems = []
    covered = set()
    names = set()
    for item in regions:
        name = item["spot"].strip()
        ids = item.get("layers", [])
        reason = item.get("retain", "").strip()
        if not name or name in names:
            raise ValueError(f"原稿位置名为空或重复 {name}")
        names.add(name)
        if not isinstance(ids, list) or bool(ids) == bool(reason):
            problems.append(f"原稿「{name}」应列出对应层，或说明保留原因")
            continue
        for uid in ids:
            if uid not in current or not current[uid][1] or not (
                    visible_text(current[uid]) or uid in graphics):
                problems.append(f"原稿「{name}」找不到对应的可见字层 {uid}")
            else:
                covered.add(uid)
    return covered, problems


def check_zip(path, items):
    """Optional test of the user's zh-cn/001.jpg packaging convention."""
    from PIL import Image
    expected = [f"zh-cn/{n:03}.jpg" for n in range(1, len(items)+1)]
    folder = path.parent / "zh-cn"
    if not folder.is_dir() or {f.name for f in folder.iterdir()} != {Path(k).name for k in expected}:
        raise ValueError("同级 zh-cn 目录与预期页数、三位文件名不符")
    values = []
    with ZipFile(path) as archive:
        if archive.namelist() not in (expected, ["zh-cn/", *expected]):
            raise ValueError("ZIP 中有错序、缺页、重复项或额外内容")
        for page, key in zip(items, expected):
            target = path.parent / key
            if not target.is_file() or archive.getinfo(key).file_size != target.stat().st_size:
                raise ValueError(f"包内外字节数不同 {key}")
            content = target.read_bytes()
            if content != archive.read(key):
                raise ValueError(f"包内外内容不同 {key}")
            with Image.open(target) as img:
                if img.format != "JPEG" or img.size != (page["size"]["width"], page["size"]["height"]):
                    raise ValueError(f"JPEG 格式或页面尺寸不符 {key}")
                img.load()
            values.append(hashlib.sha256(content).hexdigest())
    return values

def changed_lines(before, pg, idx, previous=None):
    def lines(tree):
        return {u:plain(row[0]["content"]).replace("\r\n","\n").replace("\r","\n")
                for u, row in tree.items() if visible_text(row)}
    a, b = lines(previous if previous is not None else layer_index(before)), lines(idx)
    for uid in dict.fromkeys([*a, *b]):
        old, new = a.get(uid,""), b.get(uid,"")
        if old == new:
            continue
        if not old:
            reason = "新显"
        elif not new:
            reason = "撤下"
        elif old.replace("\n","") == new.replace("\n",""):
            reason = "换列"
        else:
            reason = "改词"
        yield [pg["id"], uid, reason, old, new]


def text_layout(layer):
    # Include inline style overrides and frame bounds. A difference calls for
    # another look at the rendered page, never an automatic displacement.
    return comparable({k: layer.get(k) for k in ("content", "style", "direction", "transform", "frame")})


def row_for(n, pg, rules, global_keep, before=None, clean=None, jpeg=None, changes=None):
    idx = layer_index(pg)
    visible = {key: row[0] for key, row in idx.items() if visible_text(row)}
    page_top = {t["id"] for t in pg["layers"]}
    top = set(visible) & page_top
    blanks = sum(t["kind"] == "text" and not plain(t["content"]).strip() for t, _, _ in idx.values())
    hidden = sum(t["kind"] == "text" and not shown and bool(plain(t["content"]).strip())
                 for t, shown, _ in idx.values())
    marks = sum(marks_only(plain(t["content"])) for t in visible.values())
    keep = global_keep + rules.get("keep", [])
    if not all(isinstance(word, str) and word.strip() for word in keep):
        raise ValueError("keep 只能包含非空词组")
    errors, warnings = [], []
    previous = layer_index(before) if before is not None else {}
    if before is not None:
        delta = list(changed_lines(before, pg, idx, previous))
        if delta:
            counts = Counter(rec[2] for rec in delta)
            warnings.append("文字变动 " + "、".join(f"{key} {cnt}" for key, cnt in counts.items()))
            if changes is not None:
                changes.extend([n,*rec] for rec in delta)
    if top:
        warnings.append(f"正文组外有 {len(top)} 个顶层字，清底要一起隐藏")
    if not visible:
        warnings.append("没有可见非空文字，请核对原稿及是否为重复导入的平面页")
    if any(not t.get("name") for t in visible.values()):
        warnings.append("有未命名文字，按 ID 定位")
    graphics = set(rules.get("graphics", []))
    for key in graphics:
        if key not in idx or not idx[key][1] or idx[key][0]["kind"] not in ("image", "raster"):
            errors.append(f"图形字 {key} 缺失、隐藏或类型不符")
    errors.extend(preserve(before, pg, rules.get("protected", [])))
    if clean is not None:
        errors.extend(clean_issues(pg, clean, graphics))
    targets = rules.get("texts", [])
    if targets or any(rules.get(k) for k in ("groups", "notes", "retired", "full_page")):
        errors.extend(check(pg, {**rules, "texts":targets, "keep":keep}, warnings=warnings))
    listed = {t["id"]: t for t in targets}
    for key, layer in visible.items():
        target = listed.get(key, {})
        usage = target.get("usage")
        hints = list(editorial_hints(layer, target.get("source"), usage))
        if (usage in DIALOGUE and key in previous and visible_text(previous[key])
                and text_layout(previous[key][0]) != text_layout(layer)):
            hints.append("字面或排法有变，按新成图复看泡心")
        if hints:
            warnings.append(f"{key} " + "、".join(hints))
        if key in listed:
            continue
        issue = source_ink_issue(plain(layer["content"]), {}, False)
        if issue:
            warnings.append(f"{key} 未列入清单，{issue}")
        if idx[key][2]:
            warnings.append(f"{key} 锁定")
        for msg in line_issues(plain(layer["content"]), keep, allow_mark=True):
            warnings.append(f"{key} {msg}")
    if "regions" in rules:
        used, missing = reconcile(rules["regions"], idx, graphics)
        errors.extend(missing)
        if rules.get("all_regions"):
            for key in sorted((set(visible) | graphics) - used):
                errors.append(f"未对应原稿位置的字层 {key}")
    elif rules.get("all_regions"):
        errors.append("要求全页对应，缺少 regions")
    key = fingerprint([n, comparable(pg), comparable(before), comparable(clean), jpeg, rules, global_keep])
    row = dict(zip(META, [n, pg["id"], key, len(visible), len(top), hidden, blanks,
                          marks, " / ".join(errors), " / ".join(warnings)]))
    return row


def check_size_groups(items, rows, groups):
    """Compare only the relations identified on the source pages, largest level first."""
    if not isinstance(groups, list):
        raise ValueError("size_groups 须为数组")
    if not groups:
        return
    pages_by_id = {pg["id"]: pg for pg in items}
    by_id = {r["页ID"]: r for r in rows}
    measured = {}
    # Use the original page keys so overlapping groups never propagate unrelated checks.
    original_keys = {uid: row["版本"] for uid, row in by_id.items()}
    epsilon = 1e-6  # matrix round-off only, never a layout adjustment
    for num, group in enumerate(groups, 1):
        label = group.get("label", f"字号组 {num}")
        levels = group.get("levels")
        if not isinstance(label, str) or not label.strip() or not isinstance(levels, list) or not levels:
            raise ValueError(f"字号组 {num} 需要有效的名称和从大到小的 levels")
        seen, involved, errors, hints = set(), {}, [], []
        previous = None
        for rank, level in enumerate(levels, 1):
            members = level.get("members")
            target = level.get("target_px")
            if not isinstance(members, list) or not members:
                raise ValueError(f"{label} 第 {rank} 档没有成员")
            if "target_px" in level and (type(target) not in (int, float)
                                         or not math.isfinite(target) or target <= 0):
                raise ValueError(f"{label} 的 target_px 须为有限正数")
            sizes = []
            for member in members:
                if (not isinstance(member, list) or len(member) != 2
                        or not all(isinstance(key, str) and key.strip() for key in member)):
                    raise ValueError(f"{label} 每个成员应为 [页ID, 文字层ID]")
                page_id, layer_id = member
                if page_id not in by_id or tuple(member) in seen:
                    raise ValueError(f"{label} 页不存在或成员重复 {page_id}/{layer_id}")
                seen.add(tuple(member))
                involved[page_id] = original_keys[page_id]
                if page_id not in measured:
                    measured[page_id] = displayed_text_sizes(pages_by_id[page_id])
                values = measured[page_id].get(layer_id)
                where = f"第{by_id[page_id]['阅读页']}页/{layer_id}"
                if not values or any(not pair or any(not math.isfinite(x) or x <= 0 for x in pair)
                                     for pair in values):
                    errors.append(f"{where} 无可核对的可见文字或字号")
                    continue
                sizes.extend((pair, where) for pair in values)
            if not sizes:
                continue
            # Test both axes. Nonuniform scaling or a single rich-text span can break a group.
            bounds = []
            for axis in range(2):
                values = [(pair[axis], where) for pair, where in sizes]
                bounds.append((min(values), max(values)))
            for axis, ((low, a), (high, b)) in enumerate(bounds):
                dim = "横向" if axis == 0 else "纵向"
                # An explicitly fixed numeric target is verifiable. A relative
                # comparison alone is a cue to inspect the visible glyphs in context.
                if target is not None and max(abs(low-target), abs(high-target)) > epsilon:
                    value, where = (low, a) if abs(low-target) > epsilon else (high, b)
                    errors.append(f"{where} {dim}字号 {value:g} 与整组定值 {target:g} 不符")
                    break
                if high - low > epsilon:
                    hints.append(f"同组{dim}字号不一，{a} 为 {low:g}，{b} 为 {high:g}")
                    break
            if previous is not None:
                for larger, smaller in zip(previous, bounds):
                    big, a = larger[0]
                    small, b = smaller[1]
                    if big <= small + epsilon:
                        hints.append(f"字号层级可能拉平或颠倒，{a} 为 {big:g}，{b} 为 {small:g}")
                        break
            previous = bounds
        if len(seen) < 2:
            raise ValueError(f"{label} 至少需要两个不同的文字层")
        stamp = fingerprint([group, involved])
        for page_id in involved:
            row = by_id[page_id]
            row["版本"] = fingerprint([row["版本"], stamp])
            for field, messages in (("程序发现", errors), ("复核提示", hints)):
                if messages:
                    issue = f"{label} " + "、".join(messages)
                    row[field] = " / ".join(filter(None, (row[field], issue)))


def read_review(file):
    with file.open("r", encoding="utf-8-sig", newline="") as stream:
        records = csv.DictReader(stream)
        if not records.fieldnames or not set(HEADER).issubset(records.fieldnames):
            raise ValueError("请使用本工具输出的校对表，保留表头")
        result = {}
        for record in records:
            key = record["页ID"]
            if not key or key in result or None in record or None in record.values():
                raise ValueError("校对表页 ID 重复、为空或列数不符")
            result[key] = record
    return result


def match_review(row, previous):
    """Carry a reviewer decision forward only for this exact input version."""
    if row["程序发现"]:
        return "本页程序检查未完成，旧结论不沿用"
    if not previous:
        return "缺少复核记录"
    if previous["版本"] != row["版本"] or previous["阅读页"] != str(row["阅读页"]):
        return "页序或版本已变，原结论不沿用"
    row.update({k: previous[k] for k in (*STEPS, "说明")})
    open_steps = [s for s in STEPS if row[s].strip() != "通过" and not (
        row[s].strip() == "无此项" and s not in ("原稿找漏", "整页连读") and row["说明"].strip())]
    return ("待核 " + "、".join(open_steps)) if open_steps else ""


def safe_cell(s):
    # Opened in spreadsheets, labels and dialogue should remain literal text.
    if isinstance(s, str) and s.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + s
    return s


def audit(args):
    items = pages(args.pages)
    data = load(args.plan) if args.plan else {}
    before = {p["id"]: p for p in pages(args.before)} if args.before else {}
    clean = pages(args.clean) if args.clean else [None]*len(items)
    if len(clean) != len(items):
        raise ValueError("清底与成稿的页数不符")
    expected = args.expected if args.expected is not None else data.get("expected")
    if expected is not None and (type(expected) != int or expected < 1):
        raise ValueError("预期页数须为正整数")
    problems = []
    if expected is not None and expected != len(items):
        problems.append(f"预期 {expected} 页，实有 {len(items)} 页")
    ids = [pg["id"] for pg in items]
    if before and list(before) != ids:
        problems.append("与改前快照页数、页序或 ID 不符，请核对工程版本")
    plans = data.get("pages", [])
    rules = {r["page"]:r for r in plans}
    if len(rules) != len(plans) or set(rules) - set(ids):
        raise ValueError("规则中页 ID 重复或在当前工程不存在")
    if data.get("all_pages") and set(ids) != set(rules):
        problems.append("要求全书检查，规则缺页")
    reviews = read_review(args.review) if args.review else {}
    if set(reviews) - set(ids):
        problems.append("校对表中有当前工程以外的页面")
    jpg = check_zip(args.zip, items) if args.zip else [None]*len(items)
    seen = defaultdict(list)
    result, pending, changes = [], [], []
    if args.changes and not args.before:
        raise ValueError("--changes 需要 --before")
    for n, pg in enumerate(items, 1):
        uid = pg["id"]
        bg = pg.get("background")
        if isinstance(bg, dict) and bg.get("file"):
            seen[("底图", bg["file"])].append(n)
        if jpg[n-1]:
            seen[("成图", jpg[n-1])].append(n)
        if uid in before and (before[uid].get("background") != bg or before[uid].get("size") != pg.get("size")):
            problems.append(f"第 {n} 页底图或尺寸变动")
        row = row_for(n, pg, rules.get(uid, {}), data.get("keep", []),
                      before.get(uid), clean[n-1], jpg[n-1], changes)
        result.append(row)
    size_groups = data.get("size_groups", [])
    check_size_groups(items, result, size_groups)
    for row in result:
        n = row["阅读页"]
        if row["程序发现"]:
            problems.append(f"第 {n} 页 {row['程序发现']}")
        if args.review:
            message = match_review(row, reviews.get(row["页ID"]))
            if message:
                pending.append(f"第 {n} 页 {message}")
    for (kind, _), same in seen.items():
        if len(same)>1:
            for n in same:
                result[n-1]["复核提示"] += f" {kind}重复页 {','.join(map(str, same))}"
    sheet = getattr(args, "proof_sheet", None)
    proofs = getattr(args, "proof", None)
    independent = list(proof_issues(result, read_proofs(proofs))) if proofs else []
    outputs = [p.resolve() for p in (args.changes, args.report, sheet) if p]
    if len(set(outputs)) != len(outputs) or any(p.exists() for p in outputs):
        raise ValueError("校对表、精审表和改词表请分别使用未占用的文件名")
    if sheet:
        with sheet.open("x", newline="", encoding="utf-8-sig") as out:
            writer = csv.writer(out)
            writer.writerow(FIELDS)
            writer.writerows([safe_cell(c) for c in row] for row in template(result))
    if args.changes:
        with args.changes.open("x", newline="", encoding="utf-8-sig") as out:
            writer=csv.writer(out)
            writer.writerow(["阅读页","页ID","层ID","变动","改前","当前"])
            writer.writerows([safe_cell(c) for c in row] for row in changes)
    if args.report:
        with args.report.open("x", newline="", encoding="utf-8-sig") as out:
            writer=csv.DictWriter(out, fieldnames=HEADER)
            writer.writeheader()
            writer.writerows({k:safe_cell(v) for k,v in row.items()} for row in result)
    def total(field):
        return sum(r[field] for r in result)
    print(f"{len(items)} 页，{total('可见文字')} 个可见非空文字层，其中顶层 {total('顶层文字')} 个。"
          f"隐藏非空文字 {total('隐藏文字')} 个，空文字 {total('空文字')} 个，纯符号层 {total('纯符号层')} 个。")
    warnings = [r["阅读页"] for r in result if r["复核提示"]]
    if warnings:
        print("建议对照画面核实的页码", ", ".join(map(str,warnings)))
        for row in [r for r in result if r["复核提示"]][:4]:
            print(f"复核提示 · 第 {row['阅读页']} 页", row["复核提示"][:220])
    if args.zip:
        print("ZIP 条目、顺序、JPEG 格式、尺寸和同级 zh-cn 内容相符。")
    print(f"有逐页规则 {len(rules)} 页，清底快照 {len(clean) if args.clean else 0} 页。"
          + (f"校对表待复核 {len(pending)} 页。" if args.review else "未读取人工校对表。"))
    print(f"已检查清单列出的  {len(size_groups)} 组字号关系。" if size_groups
          else "未指定 size_groups，未运行全书字号关系检查。")
    print(f"双岗精审记录待核 {len(independent)} 项。" if proofs else "未核对独立精审记录。")
    for p in problems + pending + independent:
        print(p)
    print("检查限定于所给文件。程序不能判定漏译、残影、真实字面、语气或是否实际看过图。")
    return 1 if problems or pending or independent else 0


def main():
    parser = argparse.ArgumentParser(description="只读核对 Koharu 逐页快照与选填的校对资料")
    parser.add_argument("pages", type=Path, help="按阅读顺序的完整页面 JSON")
    parser.add_argument("--expected", type=int, help="独立核实的页数")
    parser.add_argument("--proof-sheet", type=Path, help="另存空白双岗精审表 CSV，每页原文、版面各一行")
    parser.add_argument("--proof", action="append", type=Path, help="核对已填精审表 CSV，可多次给出不同分工表")
    for opt, desc in (("plan","核对规则 JSON"),("before","改前快照"),("clean","关掉所有印字时的快照"),
                      ("changes","按图层 ID 另存改词表 CSV"),("zip","同级有 zh-cn 的阅读包"),("report","另存新校对表 CSV"),("review","读入校对人填写的 CSV")):
        parser.add_argument("--"+opt, type=Path, help=desc)
    args = parser.parse_args()
    try:
        return audit(args)
    except (OSError, BadZipFile, ValueError, KeyError, TypeError, AttributeError, IndexError, ImportError, csv.Error) as e:
        parser.error(f"输入或核验条件有误 {e}")


if __name__ == "__main__":
    raise SystemExit(main())
