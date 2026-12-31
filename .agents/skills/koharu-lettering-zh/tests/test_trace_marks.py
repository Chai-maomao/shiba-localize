"""Full synthetic readers, two consecutive intentional duplicate pictures and a marked end page."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from reader import build
from review import data_block, read_feedback
from trace_marks import main, trace


class Trace(unittest.TestCase):
    def make(self, name, seq, *, art=None, book=None):
        d = self.root/name
        orig, zh = d/'工程'/'原稿', d/'zh-cn'
        orig.mkdir(parents=True)
        zh.mkdir()
        entries = []
        for i, uid in enumerate(seq, 1):
            shade = {'a':23, 'b':45, 'c':63, 'w1':255, 'w2':255}[uid]
            if art and uid in art:
                shade = art[uid]
            source, final = orig/(uid+'.png'), zh/f'{i:03}.jpg'
            Image.new('RGB', (22, 18), (shade,shade,shade)).save(source)
            v = 135 if uid=='b' and name!='old' else shade
            Image.new('RGB', (22, 18), (v,v,v)).save(final)
            entries.append(dict(pageId=uid, source=source, final=final))
        out = d/'read.html'
        out.write_text(build(dict(title='模拟 '+name,bookId=book,pages=entries), d, out), 'utf8')
        return out

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.old = self.make('old', ['a','b','c'])
        self.now = self.make('new', ['a','w1','w2','b','c'])
        cfg = data_block(self.old,'kr-config')
        self.data = {k:cfg[k] for k in ('schema','title','revision','bookId')}
        def mark(n):
            return {k:cfg['pages'][n-1][k] for k in ('source','final','imageId','size','viewId','pageId','page')}
        self.data['marks'] = [
            dict(mark(2), number=1, id='m1', kind='dashed', side='final', note='',
                 points=[3,5,9,14],box=[3,5,6,9]),
            dict(mark(3), number=2, id='m2', kind='arrow', side='source', note='保留\n原笔',
                 points=[13,12,9,5], tip=[9,5])]
        self.feedback = self.root/'marks.json'
        self.feedback.write_text(json.dumps(self.data),'utf8')

    def test_same_content_insertions_and_untouched_original(self):
        before = {p:p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        r = trace(self.feedback, self.old, self.now, ['2,2'])
        self.assertEqual([p['pageId'] for p in r['inserted']],['w1','w2'])
        self.assertEqual([(p['oldPage'],p['newPage']) for p in r['pages']],[(1,1),(2,4),(3,5)])
        a, b = r['locations']
        self.assertEqual((a['number'],a['box'],a['note'],a['side'],a['changed']),(1,[3,5,6,9],'','final',True))
        self.assertEqual((b['tip'],b['newFinal'],b['note'],b['changed']),([9,5],'005.jpg','保留\n原笔',False))
        self.assertEqual(before,{p:p.read_bytes() for p in self.root.rglob('*') if p.is_file()})
        with self.assertRaises(ValueError):
            read_feedback(self.feedback, self.now)
        indexes = self.root/'index.json'
        indexes.write_text(json.dumps(r),'utf8')
        with self.assertRaises(ValueError):
            read_feedback(indexes, self.now)

    def test_number_and_arrow_integrity(self):
        for bad in (dict(number=1),dict(number=True),dict(tip=[10,5])):
            feedback = dict(self.data, marks=[self.data['marks'][0],dict(self.data['marks'][1],**bad)])
            self.feedback.write_text(json.dumps(feedback),'utf8')
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                trace(self.feedback, self.old, self.now, ['2,2'])

    def test_missing_plan_wrong_side_anchor_count_or_duplicate_gap(self):
        for args in [[],['3,2'],['2,1'],['0,2'],['2,1','2,1'],['5,2'],['2,0']]:
            with self.subTest(plan=args),self.assertRaises(ValueError):
                trace(self.feedback, self.old, self.now, args)

    def test_unmarked_reordered_source_changed_or_id_reused(self):
        for i, (seq, opts) in enumerate([
            (['b','a','c'],{}), (['a','b','b'],{}), (['a','b','c'],dict(art={'a':24})),
            (['a','b','c'], dict(book="other"))]):
            other = self.make('bad'+str(i),seq,**opts)
            with self.subTest(case=i),self.assertRaises(ValueError):
                trace(self.feedback, self.old, other)

    def test_prefix_append_and_bad_final_file(self):
        both = self.make('ends',['w1','a','b','c','w2'])
        rows = trace(self.feedback,self.old,both,['1,1','4,1'])
        self.assertEqual([p['page'] for p in rows['inserted']], [1,5])
        Image.new('RGB',(22,18),'red').save(both.parent/'zh-cn'/'002.jpg')
        with self.assertRaises(ValueError):
            trace(self.feedback,self.old,both,['1,1','4,1'])

    def test_data_only_feedback_and_wrong_revision(self):
        file = self.root/'marks.html'
        file.write_text('<script>throw Error()</script><script type="application/json" id="kr-feedback">'+
                        json.dumps(self.data)+'</script>', 'utf8')
        cmd = [str(file),'--reader',str(self.old),'--current',str(self.now),'--insert-before','2,2']
        buf = StringIO()
        with redirect_stdout(buf):
            self.assertEqual(main(cmd),0)
        self.assertEqual(len(json.loads(buf.getvalue())['locations']),2)
        self.data['revision'] = 'wrong'
        file.write_text(json.dumps(self.data),'utf8')
        with redirect_stderr(StringIO()):
            self.assertEqual(main(cmd),2)


if __name__ == '__main__':
    unittest.main()
