"""Read-only checks for selected visible, editable Koharu text layers."""
import argparse
import json
import math
import unicodedata
from pathlib import Path


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def comparable(value, optional=False):
    """Koharu may include null style fields or omit them in API readback."""
    if isinstance(value, list):
        return [comparable(item, optional) for item in value]
    if isinstance(value, dict):
        result = {k: comparable(v, optional or k in ("style", "attributes"))
                  for k, v in value.items() if not (optional and v is None)}
        if result.get("attributes") == {}:
            result.pop("attributes")
        return result
    return value


def plain(content):
    if isinstance(content, str):
        return content
    return "".join(span["insert"] for span in content)


# Optional checks are enabled only for groups the letterer has identified.
def _concat(a, b):
    # Koharu stores 2 x 3 affine matrices, with translation in the last column.
    return tuple(tuple(a[i][0]*b[0][j] + a[i][1]*b[1][j] +
                       (a[i][2] if j == 2 else 0) for j in range(3)) for i in range(2))


def _world(layers, table, parent=((1, 0, 0), (0, 1, 0))):
    for row in layers:
        local = row.get("transform")
        transform = parent if local is None else _concat(parent, local)
        table[row["id"]] = transform
        if row.get("children"):
            _world(row["children"], table, transform)


def _glyph_styles(layer):
    base = {"weight": 400, "tracking": 0, "stroke_width": 0}
    base.update(comparable((layer.get("style") or {}).get("chars") or {}, True))
    spans = layer["content"]
    if isinstance(spans, str):
        spans = [{"insert": spans}]
    for span in spans:
        style = {**base, **comparable(span.get("attributes") or {}, True)}
        for ch in span["insert"]:
            yield ch, style


def _display_size(st, matrix):
    # Both axes can change independently, including through transformed parents.
    size = st.get("size")
    if not size:
        return None
    return tuple(size * math.hypot(matrix[0][axis], matrix[1][axis]) for axis in (0, 1))


def _main_styles(layer):
    """Keep mixed punctuation and fallback symbols out of a body-size comparison."""
    glyphs = [(c, st) for c, st in _glyph_styles(layer) if not c.isspace()]
    return [st for c, st in glyphs if c.isalnum()] or [st for _, st in glyphs]


def displayed_text_sizes(page):
    """Index effective horizontal and vertical em sizes, including ancestor transforms."""
    world = {}
    _world(page["layers"], world)
    return {
        uid: [_display_size(style, world[uid]) for style in _main_styles(layer)]
        for uid, (layer, visible, _) in layer_index(page).items()
        if visible and layer["kind"] == "text"
    }


def _check_position(body, side, glyphs, start, term, world, note, label, errors, warnings):
    if note.get("side") not in ("left", "right"):
        errors.append(f"{label} 指定 left 或 right 以检查左右位置")
        return
    if not all(isinstance(m.get("frame"), dict) and
               m["frame"].get("box", {}).get("anchor") == "center" for m in (body, side)):
        warnings.append(f"{label} 间距检查只适用于中心定位的文字框，请看实图核对")
        return
    a, b = world[body["id"]], world[side["id"]]
    # Projection into the main text's own coordinate system also handles rotation.
    det = a[0][0]*a[1][1] - a[0][1]*a[1][0]
    size = glyphs[start][1].get("size", 0)
    if abs(det) < 1e-9 or not size or size <= 0:
        warnings.append(f"{label} 无法计算横向间距")
        return
    dx, dy = b[0][2]-a[0][2], b[1][2]-a[1][2]
    offset = (dx*a[1][1] - dy*a[0][1])/det/size
    along = (dy*a[0][0] - dx*a[1][0])/det/size
    if (offset if note["side"] == "right" else -offset) <= 0:
        errors.append(f"{label} 旁注未在指定一侧")
    for key in ("min_offset_em","max_offset_em","max_shift_em"):
        if key in note and (not math.isfinite(note[key]) or note[key] < 0):
            raise ValueError(f"{label} {key} 需要非负的有限数字")
    if note.get("min_offset_em", 0) > note.get("max_offset_em", math.inf):
        raise ValueError(f"{label} 最小横距大于最大横距")
    if abs(offset) > note.get("max_offset_em", math.inf):
        errors.append(f"{label} 框心横距为 {abs(offset):.3f} em，太远")
    if abs(offset) < note.get("min_offset_em", 0):
        errors.append(f"{label} 框心横距为 {abs(offset):.3f} em，太近")
    if "max_shift_em" not in note:
        return
    # Only estimate the centre for a single centred column of full-width cells.
    # In all other cases use a measured anchor centre in local em units.
    target = note.get("target_em")
    if target is None:
        track = glyphs[start][1].get("tracking", 0)
        uniform = all(unicodedata.east_asian_width(c) in "WF" and c.isalnum() and
                      st.get("size") == size and st.get("tracking", 0) == track
                      for c, st in glyphs)
        if (not uniform or body["style"].get("align") != "center" or
                "\n" in plain(side["content"]) or "\r" in plain(side["content"])):
            warnings.append(f"{label} 无法估计词心，请实测 target_em 或只作目视检查")
            return
        target = (start + len(term)/2 - len(glyphs)/2) * (1 + track/1000)
    if abs(along - target) > note["max_shift_em"]:
        (errors if note.get("target_em") is not None else warnings).append(f"{label} 旁注纵向偏离词心 {abs(along-target):.3f} em，请核对实际输出")


def _compare_groups(page, lookup, plan, errors, warnings):
    if not (plan.get("groups") or plan.get("notes")):
        return
    world = {}
    _world(page["layers"], world)
    known = {t["id"] for t in plan["texts"]}
    fields = {"family", "weight", "tracking", "size", "fill", "stroke",
              "stroke_width", "orientation", "direction", "display_size"}

    def get_all(ids, label):
        if len(ids) < 2 or len(set(ids)) != len(ids) or not set(ids) <= known:
            errors.append(f"{label} 须给出清单中至少两个不同的文字层 ID")
            return []
        if any(k not in lookup or lookup[k][0]["kind"] != "text" for k in ids):
            return []  # Reported by check().
        return [lookup[k][0] for k in ids]

    for i, group in enumerate(plan.get("groups", []), 1):
        label = group.get("label", f"同组 {i}")
        members = get_all(group["members"], label)
        same = group.get("same", ["family", "weight"])
        if not same or not set(same) <= fields:
            errors.append(f"{label} 未知或缺少样式字段")
            continue
        for field in same:
            values = []
            for member in members:
                letters = _main_styles(member)
                if field == "direction":
                    values.append(member.get(field, "horizontal"))
                elif field == "display_size":
                    values.extend(_display_size(st, world[member["id"]]) for st in letters)
                else:
                    values.extend(st.get(field) for st in letters)
            if field == "display_size":
                tolerance = group.get("tolerance_px", 0.25)
                if not math.isfinite(tolerance) or tolerance < 0:
                    raise ValueError("tolerance_px 需要非负的有限数字")
                if any(not item or min(item) <= 0 for item in values):
                    warnings.append(f"{label} 无法确认变换后的字号")
                elif any(max(axis)-min(axis) > tolerance + 1e-6 for axis in zip(*values)):
                    warnings.append(f"{label} 缩放后字号不一致，请检查文字层及父组缩放")
            elif field in ("family", "size") and None in values:
                warnings.append(f"{label} 无法确认 {field}")
            elif values and any(v != values[0] for v in values[1:]):
                warnings.append(f"{label} 的 {field} 不一致")

    targets = {}
    for i, note in enumerate(plan.get("notes", []), 1):
        label = note.get("label", f"旁注 {i}")
        members = get_all([note["body"], note["note"]], label)
        if not members:
            continue
        body, side = members
        if any(m.get("direction") != "vertical" for m in members):
            warnings.append(f"{label} 正文或旁注是横排，请核对原稿")
        full = plain(body["content"])
        if plain(side["content"]) != note["text"]:
            errors.append(f"{label} 小字不符")
        term = note["anchor"]
        start = note.get("start", full.find(term))
        if not term or start < 0 or not full.startswith(term, start) or (
                "start" not in note and full.find(term, start+1) >= 0):
            errors.append(f"{label} 对应词缺失或不唯一，重复时请指定 start")
            continue
        glyphs = list(_glyph_styles(body))
        indexes = set(range(start, start+len(term)))
        expected = targets.setdefault(body["id"], (glyphs, set()))[1]
        if expected & indexes:
            errors.append(f"{label} 标注词范围重复")
        expected.update(indexes)
        fonts = {glyphs[j][1].get("family") for j in indexes}
        fonts.update(st.get("family") for c, st in _glyph_styles(side) if not c.isspace())
        if None in fonts or len(fonts) != 1:
            warnings.append(f"{label} 旁注与标注词的字体不同或未指定")
        if any(key in note for key in ("side", "max_offset_em", "min_offset_em", "max_shift_em")):
            _check_position(body, side, glyphs, start, term, world, note, label, errors, warnings)

    for uid, (glyphs, indexes) in targets.items():
        actual = {j for j, (_, st) in enumerate(glyphs) if st.get("emphasis") == "dot"}
        if actual != indexes:
            errors.append(f"{uid} 着重号与对应词的范围不符")


# Only the letterer can identify a printed icon. Count only replacements,
# not hearts left in the original artwork. Variation selectors do not add icons.
HEARTS = frozenset("♡♥❤❣❥💓💔💕💖💗💘💙💚💛💜💝💞💟🖤🤍🤎🧡🩵🩶🩷")


def source_ink_issue(text, rule, has_stroke):
    count = rule.get("iconHearts", 0)
    if type(count) is not int or count < 0 or count != sum(c in HEARTS for c in text):
        return "程序心形与原处确认可重排的图标数 iconHearts 不符，手绘或不明心形须原位保留"
    if "sourceStroke" in rule:
        if type(rule["sourceStroke"]) is not bool:
            return "sourceStroke 须为布尔值"
        if not rule["sourceStroke"] and has_stroke:
            return "原字无描边，排字却加了描边"
    return None


def _check_ink(uid, layer, rule, errors, warnings):
    glyphs = [st for c, st in _glyph_styles(layer) if not c.isspace()]
    text = plain(layer["content"])
    count = sum(c in HEARTS for c in text)
    if count and "iconHearts" not in rule:
        warnings.append(f"{uid} 请对照原图核实 {count} 个心形的来源和位置，清单未指定 iconHearts")
        rule = dict(rule, iconHearts=count)
    issue = source_ink_issue(text, rule,
                             any(st.get("stroke_width", 0) for st in glyphs))
    if issue:
        errors.append(f"{uid} {issue}")
    # Per-occurrence targets, not a common style imposed on the entire sound.
    expected = rule.get("expectStyle", {})
    permitted = {"family", "weight", "size", "tracking", "fill", "stroke", "stroke_width", "opacity"}
    if not isinstance(expected, dict) or not set(expected) <= permitted:
        raise ValueError(f"{uid} expectStyle 含未知字段或格式不符")
    body = _main_styles(layer) if expected else []
    for key, value in expected.items():
        values = ([layer.get("opacity", 1)] if key == "opacity" else
                  [st.get(key) for st in body])
        if key == "opacity":
            if type(value) not in (int, float) or not 0 <= value <= 1:
                raise ValueError(f"{uid} opacity 须在 0 到 1 之间")
            if math.isclose(values[0], value, abs_tol=1e-6):
                continue
        if value is None or not values or any(v != value for v in values):
            errors.append(f"{uid} {key} 与本处核定样式不符")


def marks_only(s):
    return all(c.isspace() or c in "~〜～♡♥❤〰﹏" or
               unicodedata.category(c)[0] == "P" or
               unicodedata.category(c) in {"Cf", "Mn"} for c in s)


def line_issues(text, keep=(), allow_mark=None, breaks=None, *, hints=None):
    """Check explicit breaks only. The renderer can still introduce other breaks."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    lines = [s.strip() for s in lines]
    if any(not line for line in lines):
        if hints is None:
            yield "有空列"
        else:
            hints.append("有空列")
    if any(line and marks_only(line) for line in lines) and not (allow_mark and marks_only(text)):
        message = "有独立标点，请确认是否为原作独立反应或曲线分字"
        if hints is None or allow_mark is False:
            yield message
        else:
            hints.append(message)
    if any(line[:1] and not marks_only(line) and line[0] in "，。、！？‼⁉：；）》】」』〕〉］,!?)]" for line in lines[1:]):
        if hints is None:
            yield "下一列开头有收尾标点"
        else:
            hints.append("下一列开头有收尾标点")
    if any(line[-1:] and line[-1] in "（《【「『〔〈［(“‘[" for line in lines[:-1]):
        if hints is None:
            yield "开括号或引号落在列尾"
        else:
            hints.append("开括号或引号落在列尾")
    compact = "".join(lines)
    actual = "\n".join(lines)
    allowed = breaks or {}
    if not isinstance(allowed, dict):
        raise ValueError("breaks 应为明确分列和理由的映射")
    for form, reason in allowed.items():
        if ("\n" not in form or form not in actual or form.replace("\n","") not in keep
                or not isinstance(reason, str) or not reason.strip()):
            yield "分列例外与本处原词、实际断点或理由不符"
    for word in keep:
        explained = sum(actual.count(form) for form in allowed if form.replace("\n","") == word)
        if compact.count(word) > sum(line.count(word) for line in lines) + explained:
            yield f"「{word}」在列间拆开"


def layer_index(page):
    lookup = {}

    def walk(layers, shown=True, locked=False):
        for layer in layers:
            uid = layer["id"]
            if uid in lookup:
                raise ValueError("图层 ID 重复")
            visible = shown and layer.get("visible", True) and layer.get("opacity", 1) > 0
            fixed = locked or layer.get("locked", False)
            lookup[uid] = (layer, visible, fixed)
            walk(layer.get("children", []), visible, fixed)

    walk(page["layers"])
    return lookup


def check(page, plan, *, warnings=None):
    """Only explicit mismatches fail. Collect visual cues separately for the reviewer."""
    if warnings is None:
        warnings = []
    if not page.get("id") or page["id"] != plan["page"]:
        raise ValueError("当前页 ID 与校对清单不符")
    lookup = layer_index(page)
    wanted = plan["texts"]
    retired = plan.get("retired", [])
    if (not isinstance(retired, list) or not all(isinstance(uid, str) and uid for uid in retired)
            or len(set(retired)) != len(retired)):
        raise ValueError("retired 应为不重复的旧层 ID 列表")
    if (not wanted and not plan.get("full_page") and not retired) or len({t["id"] for t in wanted}) != len(wanted):
        raise ValueError("待验文字为空或 ID 重复")
    errors = []
    keep = plan.get("keep", [])
    if not isinstance(keep, list) or not all(isinstance(t, str) and t.strip() for t in keep):
        raise ValueError("keep 须为不能跨列的词组列表")
    for t in wanted:
        uid = t["id"]
        if uid not in lookup:
            errors.append(f"{uid} 缺层")
            continue
        layer, visible, locked = lookup[uid]
        if layer["kind"] != "text" or not visible or locked:
            errors.append(f"{uid} 不是可见且未锁定的原生文字，请连同父组检查")
            continue
        actual = plain(layer["content"]).replace("\r\n", "\n").replace("\r", "\n")
        if not actual.strip() or actual != t["text"]:
            errors.append(f"{uid} 正文或换列与清单不符")
        _check_ink(uid, layer, t, errors, warnings)
        if "direction" in t and layer.get("direction", "horizontal") != t["direction"]:
            errors.append(f"{uid} 文字方向与清单不符")
        if "family" in t:
            used = {st.get("family") for ch, st in _glyph_styles(layer) if ch.isalnum()}
            # An isolated reaction has no letters. Check its actual punctuation
            # spans, including overrides, without changing the mixed-text rule.
            if not used and marks_only(actual):
                used = {st.get("family") for ch, st in _glyph_styles(layer)
                        if not ch.isspace() and unicodedata.category(ch) not in {"Cf", "Mn"}}
            if used != {t["family"]}:
                errors.append(f"{uid} 正文字族与分配不符")
        hints = []
        errors.extend(f"{uid} {msg}" for msg in line_issues(actual, keep, t.get("allow_mark"), t.get("breaks"), hints=hints))
        warnings.extend(f"{uid} {msg}" for msg in hints)
    if plan.get("full_page"):
        known = {t["id"] for t in wanted}
        for uid, (layer, shown, _) in lookup.items():
            if (uid not in known and shown and layer["kind"] == "text" and
                    plain(layer["content"]).strip()):
                errors.append(f"{uid} 可见文字未列入本页清单")
    for uid in retired:
        if uid in lookup and lookup[uid][1]:
            errors.append(f"{uid} 旧字仍可见")
    _compare_groups(page, lookup, plan, errors, warnings)
    return errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="只读核对已改文字和被替换的旧层")
    parser.add_argument("page")
    parser.add_argument("plan")
    args = parser.parse_args()
    try:
        data = load(args.plan)
        warnings = []
        problems = check(load(args.page), data, warnings=warnings)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
        parser.error(f"输入或核验条件有误 {exc}")
    for warning in warnings:
        print("复核提示", warning)
    if problems:
        raise SystemExit("\n".join(problems))
    print(f"已核对 {len(data['texts'])} 个原生文本框及 {len(data.get('retired', []))} 个旧层。压边、叠字和自动换列仍需看图。")
