"""Read the local SFX catalogue and exported choices. Never writes book data."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
import unicodedata as ud


HOME = Path(__file__).resolve().parents[3] / "资源" / "拟声选译"
PAGE = HOME / "拟声与拟声簇.html"
FORMAT = "koharu-sfx-choices/1"


def check(condition, why):
    if not condition:
        raise ValueError(why)


def string(x):
    return isinstance(x, str) and bool(x.strip())


def read_catalog(path=PAGE):
    raw = Path(path).read_text(encoding="utf-8-sig")
    matches = re.findall(r'<script type="application/json" id="catalog">(.*?)</script>', raw, flags=re.S)
    check(len(matches) == 1, "找不到唯一的拟声词库")
    db = json.loads(matches[0])
    check(isinstance(db, dict) and db.get("version") == 1 and string(db.get("revision"))
          and db.get("threshold") == 5, "词库版本或分档有误")
    entries, sources, books = db["entries"], db["sources"], db["books"]
    check(isinstance(entries, list) and entries and isinstance(sources, dict) and sources,
          "词条或出处表为空")
    by_id, assigned, source_ids = {}, {}, set()
    for k, s in sources.items():
        book, p = s["book"], s["page"]
        check(book in books and type(p) is int and 1 <= p <= books[book]["pages"]
              and k.startswith(f"{book}{p}.") and all(string(s[f]) for f in ("ja", "file", "loc")),
              f"出处信息不全或错页 {k}")
        check(isinstance(s["ids"], list) and s["ids"], f"出处没有原编号 {k}")
        for num in s["ids"]:
            check(string(num) and num.startswith(f"P{p:03}-") and (book, num) not in source_ids,
                  f"出处原编号重复或页码不符 {k}")
            source_ids.add((book, num))
    for e in entries:
        uid = e["id"]
        check(all(string(e[k]) for k in ("id", "ja", "scene", "cat", "hint")) and uid not in by_id
              and e["kind"] in ("single", "cluster"), f"词条资料异常 {uid}")
        by_id[uid] = e
        groups, opts = e["refs"], e["options"]
        check(isinstance(groups, list) and isinstance(e["parts"], list), f"出处格式异常 {uid}")
        n = 5 if len(groups) >= db["threshold"] else 3
        check(isinstance(opts, list) and len(opts) == n and all(string(t) for t in opts)
              and len({t.strip() for t in opts}) == n, f"应有 {n} 个不同译法 {uid}")
        seen = set()
        for g in groups:
            check(isinstance(g, list) and g and all(x in sources for x in g) and len(set(g)) == len(g)
                  and tuple(sorted(g)) not in seen, f"出处无效或重复 {uid}")
            seen.add(tuple(sorted(g)))
            if e["kind"] == "single":
                check(len(g) == 1 and g[0] not in assigned and not e["parts"], f"单项重复计数 {uid}")
                assigned[g[0]] = uid
            else:
                check(len(g) > 1 and len({sources[x]["book"] for x in g}) == 1, f"组合缺项或跨书 {uid}")
    check(set(assigned) == set(sources), "有出处未归到任何单项")
    for e in entries:
        if e["kind"] == "cluster":
            parts = e["parts"]
            check(parts and len(parts) == len(set(parts))
                  and all(p in by_id and by_id[p]["kind"] == "single" for p in parts),
                  f"声簇的单项引用有误 {e['id']}")
            for g in e["refs"]:
                check({assigned[x] for x in g} == set(parts), f"组内例子与单项不符 {e['id']} {g}")
    return db


def read_choices(path, db):
    path = Path(path)
    check(path.stat().st_size <= 2 * 1024 * 1024, "偏好文件过大")
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    check(isinstance(payload, dict) and payload.get("format") == FORMAT
          and payload.get("revision") == db["revision"], "偏好文件类型或词库版次不匹配")
    by_id = {e["id"]: e for e in db["entries"]}
    choices = payload["choices"]
    check(isinstance(choices, list) and 0 < len(choices) <= len(by_id), "没有可用的选择或备注")
    result = {}
    for p in choices:
        uid = p["id"]
        check(uid in by_id and uid not in result, f"未知或重复的词条 {uid}")
        e = by_id[uid]
        check(all(p[k] == e[k] for k in ("kind", "ja", "scene")), f"词条内容或场景不一致 {uid}")
        selected = p["selected"]
        check(isinstance(selected, list) and all(s in e["options"] for s in selected)
              and len(selected) == len(set(selected)), f"预设选项不符 {uid}")
        for k, cap in (("custom", 180), ("note", 350)):
            v = p[k]
            check(isinstance(v, str) and len(v.encode("utf-16-le")) <= 2 * cap
                  and not re.search(r"[\x00-\x1f\x7f]", v), f"自填或备注无效 {uid}")
        custom = [s.strip() for s in p["custom"].split("/") if s.strip()]
        words = list(dict.fromkeys(selected + custom))
        check(words or p["note"].strip(), f"空记录 {uid}")
        result[uid] = (words, p["note"].strip())
    return result


def discover(work=HOME, downloads=None):
    """Only consider explicit exports with the exact local filename pattern."""
    files = []
    for folder in (work, downloads if downloads is not None else Path.home() / "Downloads"):
        if folder.is_dir():
            files.extend(p for p in folder.glob("拟声偏好*.json")
                         if re.fullmatch(r"拟声偏好(?: ?\(\d+\))?\.json", p.name)
                         and p.is_file() and not p.is_symlink())
    if not files:
        return None
    files.sort(key=lambda f: f.stat().st_mtime_ns, reverse=True)
    if len(files) > 1 and files[0].stat().st_mtime_ns == files[1].stat().st_mtime_ns:
        raise ValueError("有同一时间的多份偏好，请用 --prefs 指定本次采用的文件")
    return files[0]


def normalize(txt):
    # Only the lookup key is folded. Keep voiced marks, ン, く and internal っ.
    s = ud.normalize("NFKC", txt).lower()
    s = "".join(chr(ord(ch) - 96) if "ァ" <= ch <= "ヶ" else ch for ch in s)
    s = re.sub(r"[\s♡♥❤・.⋯…~〜!！?？「」()（）]", "", s)
    return s[:-1] if len(s) > 1 and s.endswith("っ") else s


def lookup(db, words):
    keys = {normalize(w) for w in words}
    keys.discard("")
    if words and not keys:
        return []
    index = {}
    for e in db["entries"]:
        if e["kind"] == "single":
            raw = e["ja"].split("・") + [db["sources"][g[0]]["ja"] for g in e["refs"]]
            index[e["id"]] = {normalize(v) for v in raw}
    found = []
    for e in db["entries"]:
        aliases = set(index.get(e["id"], ()))
        if e["kind"] == "cluster":
            for pid in e["parts"]:
                aliases.update(index[pid])
            aliases.add(normalize(e["ja"]))
        if keys <= aliases:
            found.append(e)
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description="只读拟声偏好，按完整原音检索。多词同查可找组合。")
    parser.add_argument("--prefs", type=Path, help="本次采用的拟声偏好 JSON")
    parser.add_argument("--all", action="store_true", help="另列尚未选择的试译")
    parser.add_argument("--check", action="store_true", help="只核对词库与统计。若指定偏好也校验该文件")
    parser.add_argument("words", nargs="*", help="原音，可带促音、点列及心形")
    args = parser.parse_args(argv)
    try:
        db = read_catalog()
        path = args.prefs or (None if args.check else discover())
        selected = read_choices(path, db) if path else {}
        if args.check:
            count = Counter(("实见" if e["refs"] else "补充") + ("单项" if e["kind"] == "single" else "声簇")
                            for e in db["entries"])
            high = sum(len(e["refs"]) >= db["threshold"] for e in db["entries"])
            print(f"{len(db['sources'])} 处，{len(db['entries'])} 项，高频 {high} 项")
            print("，".join(f"{k} {n}" for k, n in sorted(count.items())))
            if path:
                print(f"偏好校验通过，共 {len(selected)} 条选择或备注")
            return 0
        print(f"采用 {path}，共 {len(selected)} 条选择或备注" if path else "未发现已导出的偏好。按原图判断。")
        for e in lookup(db, args.words):
            if e["id"] not in selected and not args.all:
                continue
            words, note = selected.get(e["id"], ([], ""))
            flag = "已选" if words else "仅备注" if note else "未选试译"
            kind = "整簇" if e["kind"] == "cluster" else "单项"
            value = " / ".join(words if words or note else e["options"])
            print(f"【{flag}·{kind}】{e['ja']}　{e['scene']}　{value}" + (f"　备注「{note}」" if note else ""))
        return 0
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as err:
        print(f"无法核对拟声资料，未采用该文件。{err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
