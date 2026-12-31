"""Locate earlier marks on a revised whole-book reader, without importing or changing them."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

from package_book import file_digest, inspect_pages, inventory
from review import SCHEMA, compact, data_block, read_feedback


def checked(reader):
    """Verify page identities and both halves of the local full-page reader."""
    cfg = data_block(reader, 'kr-config')
    if cfg.get('schema') != SCHEMA or not cfg.get('bookId'):
        raise ValueError('需要原版整本读本')
    pages = cfg['pages']
    identity = [{k: v for k,v in p.items() if k not in ('asset', 'cues')} for p in pages]
    revision = sha256(compact([cfg['bookId'], identity]).encode()).hexdigest()[:24]
    if revision != cfg.get('revision'):
        raise ValueError('读本版本与页表不符')
    ids = set()
    for n, p in enumerate(pages, 1):
        uid = p.get('pageId')
        if not isinstance(uid, str) or not uid.strip() or uid in ids:
            raise ValueError(f'第 {n} 页缺失或重复页 ID')
        if p['view'] != [0, 0, *p['size']] or p['page'] != n:
            raise ValueError('只处理按阅读顺序生成的整本读本，局部校样须另核')
        ids.add(uid)
    root = reader.parent
    inspect_pages(inventory(root, len(pages)), reader=reader)
    art = root / '工程' / '原稿'
    if not art.exists():
        art = root / '工程' / '原图'
    return cfg, art


def trace(feedback, reader, current, insert_before=()):
    data = read_feedback(feedback, reader)
    old, a = checked(reader)
    new, b = checked(current)
    # By default bookId is the displayed title, which often includes the revision.
    if (old['bookId'] != new['bookId'] and
            (old['bookId'] != old['title'] or new['bookId'] != new['title'])):
        raise ValueError('两版指定的书籍标识不同')
    gaps = {}
    for value in insert_before:
        n, count = map(int, value.split(','))
        if not 1 <= n <= len(old['pages'])+1 or count < 1 or n in gaps:
            raise ValueError('插入位置按旧版页码指定，数量须为正，同一位置合列一次')
        gaps[n] = count
    if len(old['pages']) + sum(gaps.values()) != len(new['pages']):
        raise ValueError('新版页数不符合插页计划')
    index, inserted, pos = {}, [], 0
    for n in range(1, len(old['pages'])+2):
        for _ in range(gaps.get(n, 0)):
            p = new['pages'][pos]
            inserted.append(dict(page=pos+1, pageId=p['pageId'], source=p['source']))
            pos += 1
        if n > len(old['pages']):
            break
        before, after = old['pages'][n-1], new['pages'][pos]
        if (any(before[k] != after[k] for k in ('pageId','source','size')) or
                file_digest(a/before['source']) != file_digest(b/after['source'])):
            raise ValueError(f'旧第 {n} 页和新第 {pos+1} 页的 ID、原图或尺寸不符')
        index[before['pageId']] = dict(pageId=before['pageId'], source=before['source'],
                                      oldPage=n, newPage=pos+1, oldFinal=before['final'],
                                      newFinal=after['final'], changed=before['imageId'] != after['imageId'])
        pos += 1
    locations, numbers = [], set()
    for m in data['marks']:
        if 'number' in m:
            value = m['number']
            if type(value) is not int or value < 1 or value in numbers:
                raise ValueError('反馈编号须为不重复的正整数')
            numbers.add(value)
        fields = {k:m[k] for k in ('number','id','side','kind','points','box','tip','note') if k in m}
        locations.append({**index[m['pageId']], **fields})
    # This is a cross-reference only. It must never be accepted as feedback for the new book.
    return dict(schema='koharu-mark-locations-1', oldRevision=old['revision'],
                newRevision=new['revision'], inserted=inserted, pages=list(index.values()),
                locations=locations)


def main(argv=None):
    parser = argparse.ArgumentParser(description="核对插页后的批注位置，仅读取归档中的整本读本和本地图，不产生可导入批注")
    parser.add_argument("feedback", type=Path)
    parser.add_argument("--reader", type=Path, required=True, help="反馈原来对应的整本读本")
    parser.add_argument("--current", type=Path, required=True, help="要复核的新版整本读本")
    parser.add_argument("--insert-before", action="append", default=[], metavar="N,COUNT",
                        help="旧阅读页 N 前新增几页，可重复。末尾追加时 N 为旧页数加一")
    args = parser.parse_args(argv)
    try:
        report = trace(args.feedback, args.reader, args.current, args.insert_before)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, OSError) as exc:
        print(f'无法按页追溯批注。{exc}', file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
