"""Synthetic write masks and disconnected strokes. No imported page images."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_plates import inspect, manifest
from check_edges import main, scan

deps = all(importlib.util.find_spec(s) for s in ("numpy", "cv2"))


@unittest.skipUnless(deps, "optional offline libraries numpy and cv2")
class Edges(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d = Path(d.name)
        self.index = self.d/'index.json'
        self.record = dict(pageId='mock', source='original.png', final='plate.png', mask='write.png')
        self.index.write_text(json.dumps([self.record]), 'utf8')

    def draw(self, ink='white', paper='#515363', keep=True, near=None, offset=0):
        self.src = Image.new('RGBA', (120, 118), paper)
        self.clean = self.src.copy()
        self.mask = Image.new('L', self.src.size, 0)
        self.src.paste(ink, (33, offset, 57, offset+4))
        self.mask.paste(128, (33, offset, 53 if keep else 57, offset+4))
        if keep:
            for img in (self.src, self.clean):
                img.paste(near or ink, (53, offset, 57, offset+4))
        self.write()

    def write(self):
        self.src.save(self.d/self.record['source'])
        self.clean.save(self.d/self.record['final'])
        self.mask.save(self.d/self.record['mask'])

    def run_scan(self):
        return scan(manifest(self.index, self.d))

    def test_unchanged_tips_are_not_detected_by_diff_alone(self):
        for fg, bg, kind in [('white','#363540','白'),('black','#ddddee','黑'),
                             ('#f7549d','#343336','粉')]:
            with self.subTest(kind=kind):
                self.draw(fg, bg, offset=61)
                self.assertEqual(inspect(self.index)['outside'], 0)
                hit, = self.run_scan()
                self.assertEqual((hit['color'], hit['box'], hit['pageId']), (kind,[53,61,4,4],'mock'))
                self.assertGreater(hit['contact'], 0)
                self.draw(fg, bg, keep=False, offset=61)
                self.assertEqual(self.run_scan(), [])

    def test_unrelated_highlight_and_hidden_rgb(self):
        self.draw(ink='black', paper='#868080', near='white')
        self.assertEqual(self.run_scan(), [])
        self.draw(ink=(255,255,255,0))
        self.assertEqual(self.run_scan(), [])
        self.draw(keep=False)
        for im in (self.src, self.clean):
            im.paste('white',(62,0,66,4))
        self.write()
        self.assertEqual(self.run_scan(), [])

    def test_no_overwrite_preview_crop_and_complete_json(self):
        self.draw()
        # Identical pages with different IDs must retain both coordinates.
        self.index.write_text(json.dumps([self.record, dict(self.record, pageId="q")]), "utf8")
        out = self.d/'near.html'
        before = {p: p.read_bytes() for p in self.d.iterdir()}
        cmd = [str(self.index),'--top','1','--html',str(out),'--json']
        log = io.StringIO()
        with contextlib.redirect_stdout(log):
            self.assertEqual(main(cmd),0)
        self.assertEqual([r['pageId'] for r in json.loads(log.getvalue())['candidates']],['mock','q'])
        self.assertEqual(out.read_text("utf8").count('data:image/png;base64,'),2)
        stored = out.read_bytes()
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(cmd),2)
        self.assertEqual(out.read_bytes(),stored)
        for p,v in before.items():
            self.assertEqual(p.read_bytes(),v)

    def test_invalid_plate_mask_mismatch_and_changed_exterior(self):
        self.draw()
        self.clean.putpixel((90,30), (2,3,4,255))
        self.write()
        with self.assertRaises(ValueError):
            self.run_scan()
        self.draw()
        self.mask.paste(255, (0,0,120,118))
        self.write()
        with self.assertRaises(ValueError):
            self.run_scan()
        self.mask = Image.new('L', (1,1), 0)
        self.write()
        with self.assertRaises(ValueError):
            self.run_scan()

    def test_component_at_the_bottom_edge(self):
        self.draw(offset=114)
        hit, = self.run_scan()
        self.assertEqual(hit['box'], [53,114,4,4])
        self.assertEqual(hit['area'],16)

    def test_blank_page_and_small_image(self):
        self.draw()
        self.src = self.clean = Image.new('RGB',(8,5),'white')
        self.mask = Image.new('L', (8, 5), 0)
        self.write()
        self.assertEqual(self.run_scan(), [])


if __name__ == '__main__':
    unittest.main()
