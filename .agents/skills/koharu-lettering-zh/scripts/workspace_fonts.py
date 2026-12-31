"""Use the verified private Muyao face for local lettering. Does not install fonts.
Usage: python workspace_fonts.py INPUT.json OUTPUT.json
Input is a book's resolved {group: face} table, not a reader's selection JSON.
"""
from pathlib import Path
import argparse
import hashlib
import json
from functools import lru_cache
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

WORKSPACE = Path(__file__).resolve().parents[4]
FONT = Path('.agents/资源/本地字体/沐瑶软笔手写体/修订版/MuyaoSoftbrush-Local03.ttf')
ORIGINAL = '2344dc2802aca9e176775ff7bbd793aecf4ab4a049947e61238664488fb7956d'
PRIOR = '477351b2f1f9795c84479bab6ceb91c4b6201b074768031c63d1186738292d29'
REVISED = '0998821acbd51ed2b0b97a1acd43ce0629b9f2daf9e8c562a8adfe7fcff85212'
NAME = '沐瑶软笔手写体 本机修订03'
FAMILY = 'Muyao Softbrush Local 03'
PS = 'MuyaoSoftbrushLocal03-Regular'
VERSIONS = {
    PRIOR: (FONT.with_name('MuyaoSoftbrush-Local02.ttf'), '沐瑶软笔手写体 本机修订02',
            'Muyao Softbrush Local 02', 'MuyaoSoftbrushLocal02-Regular'),
    REVISED: (FONT, NAME, FAMILY, PS),
}
OLD_NAMES = ('沐瑶软笔手写体', 'Muyao-Softbrush')
ALIASES = {s.casefold(): h for h, version in VERSIONS.items() for s in version[1:]}
NAMES = {n.casefold() for n in OLD_NAMES} | set(ALIASES)


@lru_cache(maxsize=64)
def _digest(path, modified, size):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@lru_cache(maxsize=64)
def _names(path, digest):
    from fontTools.ttLib import TTFont
    with TTFont(path, lazy=True) as font:
        table = font["name"]
        aliases = {n.toUnicode().strip().casefold() for n in table.names if n.nameID in (1, 4, 6, 16)}
        return (aliases, table.getBestFamilyName(), table.getDebugName(6),
                int(font["OS/2"].usWeightClass) if "OS/2" in font else 400)


def additions(root=None):
    """Resolve a prior selection by its digest, including the originally approved file."""
    from font_extend import lineage
    base = (Path(root or WORKSPACE) / FONT.parents[2]).resolve()
    updated = {}
    if not base.is_dir():
        return updated
    folders = [base, base / FONT.parents[1].name / FONT.parent.name]
    folders.extend(p for p in base.iterdir() if p.is_dir() and not p.name.startswith("."))
    for folder in folders:
        cache = folder / ".补字"
        if not cache.is_dir() or cache.resolve() != cache:
            continue
        for d in cache.iterdir():
            path = folder / d.name
            if path.suffix.lower() not in (".ttf", ".otf") or not path.is_file() or path.resolve() != path:
                continue
            stat = path.stat()
            current = _digest(path, stat.st_mtime_ns, stat.st_size)
            versions = lineage(path, current)
            if len(versions) > 1:
                for old in versions:
                    updated.setdefault(old, (path, current, versions[-1]))
    return updated


def verified(path, expected):
    from font_extend import lineage
    return expected in lineage(path, hashlib.sha256(path.read_bytes()).hexdigest())


def resolve_face(face, root=WORKSPACE):
    """Return a new record. Only the known Regular face can be substituted."""
    record = dict(face)
    digest = str(face.get('sha256', '')).lower()
    identifiers = {str(face.get(key) or '').strip().casefold()
                   for key in ('name', 'family', 'local')} - {''}
    changed = additions(root)
    revision = changed.get(digest)
    if not digest and not identifiers.intersection(NAMES):
        matches = []
        for path, current, base in set(changed.values()):
            if base in VERSIONS:
                continue
            labels, _, _, weight = _names(path, current)
            if identifiers and identifiers <= labels and face.get("weight", weight) == weight:
                matches.append((path, current, base))
        if len(matches) == 1:
            revision = matches[0]
    if revision:
        path, current, digest = revision
        if digest not in VERSIONS:
            _, family, local, weight = _names(path, current)
            if face.get("weight", weight) != weight:
                raise ValueError("工作字面与所选字重不一致。")
            record.update(path=str(path), sha256=current, family=family, local=local, weight=weight)
            return record
    if not identifiers.intersection(NAMES) and digest not in (ORIGINAL, *VERSIONS):
        return record
    pinned = {ALIASES[k] for k in identifiers if k in ALIASES}
    if digest in VERSIONS:
        pinned.add(digest)
    if len(pinned)>1 or (pinned and digest == ORIGINAL):
        raise ValueError('沐瑶版本名与字库摘要不一致，请核对原方案。')
    if face.get('weight', 400) != 400:
        if digest == ORIGINAL or pinned:
            raise ValueError('沐瑶本机修订版只提供真实的 400 字重。')
        return record
    if digest and digest not in (ORIGINAL, *VERSIONS):
        raise ValueError('同名字体的摘要与已核沐瑶版本不符，请先核对字面。')
    if not digest and any(str(face.get(k) or '').strip().casefold() not in NAMES
                          for k in ('local','family') if face.get(k)):
        raise ValueError('沐瑶字族与本机名称不一致，请先核对选字。')
    root = Path(root).resolve()
    # Generic assignments follow the new default. A versioned project stays pinned.
    wanted = next(iter(pinned), REVISED)
    relative, name, family, local = VERSIONS[wanted]
    file = (root / relative).resolve(strict=True)
    from font_extend import lineage
    current = hashlib.sha256(file.read_bytes()).hexdigest()
    if not file.is_relative_to(root) or wanted not in lineage(file, current):
        raise ValueError('工作区沐瑶修订版路径或摘要异常，请用原版重建并复核。')
    record.update(name=name, family=family, local=local, weight=400, path=str(file), sha256=current)
    return record


def trial_face(face):
    """Only this verified local path may be sent to the WPF sample renderer."""
    effective = resolve_face(face)
    sample = {k: effective[k] for k in ('name', 'family', 'local', 'weight')}
    if effective.get('sha256') in VERSIONS or effective.get('sha256') in additions():
        sample.update(workspaceFile=effective['path'], workspaceSha256=effective['sha256'])
    return sample


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('source', type=Path)
    ap.add_argument('output', type=Path)
    args = ap.parse_args()
    rows = json.loads(args.source.read_text('utf-8-sig'))
    if not isinstance(rows, dict) or not rows or not all(
            isinstance(v, dict) and any(v.get(k) for k in ('name','family','local'))
            for v in rows.values()):
        ap.error('请输入按组展开的实装字面表，保留用户原选字 JSON。')
    out = {k: resolve_face(face) for k, face in rows.items()}
    with args.output.open('x', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    from font_usage import remember
    remember(out.values())
    for k, face in out.items():
        if face.get('sha256') in VERSIONS or face.get('sha256') in additions():
            print(k, face['name'], face['path'])


if __name__ == '__main__':
    main()
