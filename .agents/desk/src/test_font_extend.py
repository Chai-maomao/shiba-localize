"""No installed fonts or book data. Run with the skills directory as the first argument."""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont

if __name__ == "__main__" and len(sys.argv) > 1 and Path(sys.argv[1]).is_dir():
    skills = Path(sys.argv.pop(1)).resolve()
else:
    skills = Path(__file__).parent / "fixtures" / "skills"
    if not skills.is_dir():
        skills = Path(__file__).parents[2] / "skills"
sys.path.insert(0, str(skills / "koharu-lettering-zh" / "scripts"))
import font_extend as ext
import workspace_fonts as wf


def simple_font(file):
    b = FontBuilder(1000, isTTF=True)
    b.setupGlyphOrder([".notdef", "one"])
    pen = TTGlyphPen(None)
    pen.moveTo((100, 400))
    for pt in [(100, 480), (900, 480), (900, 400)]:
        pen.lineTo(pt)
    pen.closePath()
    b.setupGlyf({".notdef": TTGlyphPen(None).glyph(), "one": pen.glyph()})
    b.setupCharacterMap({ord("一"): "one"})
    b.setupHorizontalMetrics({".notdef": (1000, 0), "one": (1000, 100)})
    b.setupHorizontalHeader(ascent=880, descent=-120)
    b.setupNameTable({"familyName": "Test strokes", "styleName": "Regular",
                      "fullName": "Test strokes", "psName": "TestStrokes-Regular"})
    b.setupOS2(sTypoAscender=880, sTypoDescender=-120, usWinAscent=880, usWinDescent=120)
    b.setupPost()
    b.setupMaxp()
    b.save(file)


class Extension(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.library = self.root / wf.FONT.parents[2]
        self.font = self.library / "书写" / "练习.ttf"
        self.font.parent.mkdir(parents=True)
        simple_font(self.font)
        self.old = self.font.read_bytes()
        self.sha = hashlib.sha256(self.old).hexdigest()

    @staticmethod
    def plan(ch, shifts):
        parts = [{"from": "一", "contours": [0], "matrix": [1, 0, 0, 1, 0, y]} for y in shifts]
        return dict(glyphs={ch: dict(parts=parts)})

    def test_preview_append_and_reuse_old_receipt(self):
        query = dict(text="一二三", inspect="一")
        self.assertEqual(ext.operate(self.font, self.library, query)["missing"], "二三")
        two = self.plan("二", [-160, 160])
        preview = ext.operate(self.font, self.library, {**two, "inspect": "二"})
        self.assertEqual(len(preview["outlines"]["二"]["boxes"]), 2)
        self.assertEqual(self.font.read_bytes(), self.old)
        self.assertFalse(ext.archive(self.font).exists())
        first = ext.operate(self.font, self.library, two, apply=True)
        duplicate = ext.operate(self.font, self.library, two, apply=True)
        self.assertEqual(duplicate["added"], "")
        self.assertEqual(duplicate["after"], first["after"])
        last = ext.operate(self.font, self.library, self.plan("三", [-280, 0, 280]), apply=True)
        self.assertEqual(ext.operate(self.font, self.library, query)["missing"], "")
        self.assertEqual((ext.archive(self.font)/(self.sha+".bak")).read_bytes(), self.old)
        self.assertEqual(ext.lineage(self.font, last["after"]), [last["after"], first["after"], self.sha])
        effective = wf.resolve_face({"name": "Test strokes", "sha256": self.sha}, root=self.root)
        self.assertEqual(effective["sha256"], last["after"])
        self.assertEqual(Path(effective["path"]), self.font)
        self.assertEqual(list(self.font.parent.glob("*.ttf")), [self.font])

    def test_reject_bad_outline_and_unmanaged_path(self):
        with self.assertRaises(ValueError):
            ext.operate(self.font, self.library, dict(glyphs={"二": {"path": "M 0,0 Z"}}), apply=True)
        self.assertEqual(self.font.read_bytes(), self.old)
        external = self.root / "external.ttf"
        external.write_bytes(self.old)
        with self.assertRaises(ValueError):
            ext.operate(external, self.library, self.plan("二", [-160, 160]), apply=True)
        self.assertEqual(external.read_bytes(), self.old)

    def test_preserve_bmp_and_supplementary_mapping(self):
        symbol = "\U000F1001"
        ext.operate(self.font, self.library, dict(glyphs={symbol: {"path": "M100 0L500 750L900 0Z"}}), apply=True)
        with TTFont(self.font) as f:
            self.assertEqual(f.getBestCmap()[ord("一")], "one")
            self.assertIn(ord(symbol), f.getBestCmap())
            self.assertEqual(f["hmtx"]["one"], (1000, 100))


if __name__ == "__main__":
    unittest.main()
