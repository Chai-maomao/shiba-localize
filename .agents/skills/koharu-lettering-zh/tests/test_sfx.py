"""Synthetic catalogue tests and temporary export/selection fixtures."""
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import sfx


class Preferences(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sources, entries = {}, []
        for n,(key,ja,scene,count) in enumerate([
            ('s-ちゅく','ちゅくっ','带收音',5), ('s-ちゅ','ちゅっ','短音',1),
            ('s-hug','ぎゅう','拥抱',1), ('s-くちゅ','くちゅ','首音',1),
            ('s-びく','ビクッ','短颤',1), ('s-びくん','ビクンッ','回弹',1)
        ],1):
            refs = []
            for j in range(1,count+1):
                uid = f'a{n}.{j}'
                sources[uid] = dict(book='a', page=n, file=f'{n}.png', ja=ja, loc='右上',
                                    ids=[f'P{n:03}-01-{j:02}'])
                refs.append([uid])
            entries.append(dict(id=key, ja=ja, scene=scene, cat='示例', hint='试译', refs=refs,
                                kind='single', parts=[], options=list('甲乙丙丁戊'[:5 if count>=5 else 3])))
        entries.append(dict(id='g-peck', ja='ちゅ ＋ ちゅく', scene='短长相接', cat='示例',
                            hint='试译', refs=[['a2.1','a1.1']], kind='cluster',
                            parts=['s-ちゅ','s-ちゅく'], options=['甲·乙','乙·丙','丙·甲']))
        data = dict(version=1,revision='synthetic',threshold=5,books={'a':{'pages':6}},
                    entries=entries,sources=sources)
        with tempfile.TemporaryDirectory() as work:
            file = Path(work)/'sample.html'
            file.write_text('<script type="application/json" id="catalog">'+json.dumps(data)+'</script>',encoding='utf-8')
            cls.db = sfx.read_catalog(file)
        cls.by = {e['id']: e for e in cls.db['entries']}

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = Path(d.name)
        self.path = self.d / '拟声偏好.json'

    def entry(self, k, selected, custom='', note=''):
        item = self.by[k]
        return {**{f: item[f] for f in ('id','kind','ja','scene')},
                'selected': selected, 'custom': custom, 'note': note}

    def save(self, rows, **kw):
        content = dict(format=sfx.FORMAT, revision=self.db['revision'], choices=rows)
        content.update(kw)
        self.path.write_text(json.dumps(content, ensure_ascii=False), encoding='utf-8-sig')
        return sfx.read_choices(self.path, self.db)

    def test_choices_and_note_only(self):
        single, group = self.by['s-ちゅく'], self.by['g-peck']
        a = self.entry(single['id'], single['options'][:2], '补甲 / 补乙', '只在末尾有く时')
        b = self.entry(group['id'], group['options'][:1])
        c = self.entry('s-hug', [], note='限抱人')
        chosen = self.save([a,b,c])
        self.assertEqual(chosen[a['id']][0], single['options'][:2] + ['补甲','补乙'])
        self.assertEqual(chosen[b['id']][0], group['options'][:1])
        self.assertEqual(chosen[c['id']], ([], '限抱人'))
        self.assertNotIn('s-ちゅ', chosen)

    def test_reject_confusion_or_bad_candidates(self):
        a = self.entry('g-peck', self.by['g-peck']['options'][:1])
        for rows in ([a,a], [dict(a, selected=['随意替换'])], [dict(a, id='unknown')],
                     [dict(a, scene='其他场景')], [dict(a, note='换\n行')], [dict(a, selected=[])]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.save(rows)
        with self.assertRaises(ValueError):
            self.save([a], revision='另一版')

    def test_sound_endings(self):
        ids = lambda *x: {e['id'] for e in sfx.lookup(self.db, x)}
        self.assertIn('s-ちゅく', ids('チュクッ♡'))
        self.assertNotIn('s-ちゅく', ids('ちゅ'))
        self.assertNotIn('s-くちゅ', ids('ちゅく'))
        self.assertIn('g-peck', ids('ちゅ', 'ちゅくッ'))
        self.assertNotIn('s-びく', ids('ビクンッ'))
        self.assertNotIn('s-びく', ids('ピクッ'))
        self.assertIn('s-びくん', ids('ﾋﾞｸﾝｯ'))
        self.assertFalse(ids('…♡'))

    def test_fragments_and_overlays_count_once(self):
        db = deepcopy(self.db)
        db['sources']['a1.1']['ids'].append('P001-01-06')
        db['sources']['a1.1']['overlay'] = True
        page = self.d/'overlay.html'
        def parse():
            page.write_text('<script type="application/json" id="catalog">'+json.dumps(db)+'</script>',encoding='utf-8')
            return sfx.read_catalog(page)
        self.assertEqual(len(parse()['entries'][0]['refs']), 5)
        db['sources']['a1.2']['ids'].append('P001-01-06')
        with self.assertRaises(ValueError):
            parse()

    def test_detect_repeated_source_and_options(self):
        for key in ('refs','options'):
            db = deepcopy(self.db)
            row = next(e for e in db['entries'] if e['kind']=='single' and len(e['refs'])>=5)
            row[key][1] = row[key][0]
            page = self.d/'bad.html'
            page.write_text('<script type="application/json" id="catalog">'+json.dumps(db)+'</script>', encoding='utf-8')
            with self.assertRaises(ValueError):
                sfx.read_catalog(page)

    def test_discovery_uses_only_export_names_and_avoids_ties(self):
        downloads = self.d/'downloads'
        downloads.mkdir()
        unrelated = downloads/'拟声偏好草稿.json'
        unrelated.touch()
        self.assertIsNone(sfx.discover(self.d, downloads))
        self.path.touch()
        newer = downloads/'拟声偏好 (2).json'
        newer.touch()
        os.utime(self.path,(1000,1000))
        self.assertEqual(sfx.discover(self.d, downloads), newer)
        os.utime(newer,(1000,1000))
        with self.assertRaises(ValueError):
            sfx.discover(self.d, downloads)


if __name__ == '__main__':
    unittest.main()
