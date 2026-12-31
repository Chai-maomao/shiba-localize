"""Local recent fonts. Save only face names and optional file identifiers, never book data."""
import json
import os
import re
from uuid import uuid4


def location():
    from workspace_fonts import FONT, WORKSPACE
    return WORKSPACE / FONT.parents[2] / "最近选字.json"


def recent():
    try:
        items = json.loads(location().read_text("utf-8-sig"))
        return [r for r in items[:80] if isinstance(r, dict) and isinstance(r.get("name"), str)] if isinstance(items, list) else []
    except (ValueError, OSError):
        return []


def identity(row):
    sha = row.get("sha256")
    if isinstance(sha, str) and re.fullmatch("[0-9a-fA-F]{64}", sha):
        return sha.lower(), int(row.get("index") or 0)
    return row.get("name")


def migrated_history():
    from workspace_fonts import additions
    entries = recent()
    changed = additions() if entries else {}
    for row in entries:
        if row.get("sha256") in changed:
            row["sha256"] = changed[row["sha256"]][1]
    return entries


def remember(rows):
    """An approved plan is one use. Group order breaks ties. Preference storage is optional."""
    try:
        dst = location()
        if not dst.parent.is_dir():
            return
        selected = {}
        for row in rows:
            if not row.get("enabled", True) or row.get("inherit"):
                continue
            name = (row.get("font") or row.get("name") or "").strip()
            if not name or len(name) > 100 or re.search(r'[\x00-\x1f\\/:*?"<>|]',name):
                continue
            item = dict(name=name)
            key = identity(row)
            if isinstance(key, tuple):
                item.update(sha256=key[0], index=key[1])
            selected.setdefault(identity(item), item)
        if not selected:
            return
        old = migrated_history()
        for item in old:
            selected.setdefault(identity(item), item)
        records = list(selected.values())[:80]
        if records == old:
            return
        tmp = dst.with_suffix("."+uuid4().hex+".tmp")
        try:
            tmp.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf8")
            os.replace(tmp, dst)
        finally:
            tmp.unlink(missing_ok=True)
    except (OSError, ValueError, TypeError, AttributeError):
        pass


def ordered(faces):
    """Stable partition of available faces only. A previous font never expands the catalogue."""
    try:
        prior = migrated_history()
        positions = {identity(r):i for i,r in reversed(list(enumerate(prior)))}
        by_name = {r["name"]:i for i,r in reversed(list(enumerate(prior)))}
        def rank(face):
            key = identity(face)
            if isinstance(key, tuple):
                return positions.get(key, positions.get(face["name"], len(prior)))
            return by_name.get(key, len(prior))
        return sorted(faces, key=rank)
    except (ValueError, TypeError):
        return faces
