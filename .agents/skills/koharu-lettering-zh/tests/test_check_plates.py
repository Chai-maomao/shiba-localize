"""Tiny synthetic pages. No original files or live projects are required."""
from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_plates import inspect


class Plates(unittest.TestCase):
    def put(self, name, data):
        f = self.root/name
        f.write_text(json.dumps(data), encoding="utf-8")
        return f

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.src = Image.new("RGBA", (10, 8), (110, 32, 29, 255))
        self.src.save(self.root/"source.png")
        self.src.save(self.root/"former.png")
        self.clean = self.src.copy()
        self.clean.putpixel((3,2), (111, 32, 29, 255))
        self.clean.putpixel((4,3), (110, 32, 29, 254))
        self.clean.save(self.root/"clean.png")
        self.mask = Image.new("L",self.src.size)
        self.mask.paste(128, (2,2,6,5))
        self.mask.save(self.root/"mask.png")
        self.row = dict(pageId="p", source="source.png",final="clean.png",mask="mask.png")
        self.new = self.put("clean.json", {"pages":[self.row]})
        self.old = self.put("old.json", {"pages":[dict(self.row, final="former.png")]})
        self.item = dict(id="a", page=1, source="source.png", beforeClean="former.png",
                         clean="clean.png", box=[3,2,1,1])
        self.first = self.put("A.json", {"items":[self.item]})
        self.second = self.put("B.json", {"items":[dict(self.item,id="b",box=[4,3,1,1])]})

    def test_exact_mask_and_coverage(self):
        a = inspect(self.new, before=self.old, proofs=[self.first,self.second], protect=["1,5,4,1,1"])
        self.assertEqual(a["errors"],[])
        self.assertEqual(a["changed"], {1:2})
        self.assertEqual(a["boxes"], 2)
        self.assertEqual(inspect(self.new,before=self.old)["missing"],0)

    def test_protect_inside_mask_and_hole_in_proofs(self):
        a = inspect(self.new,before=self.old,proofs=[self.first],protect=["1,3,2,2,2","1,3,2,1,1"])
        self.assertEqual(a["outside"],0)
        self.assertEqual(a["protected"],2)
        self.assertEqual(a["missing"],1)
        self.assertEqual(len(a["errors"]),2)
        self.assertIn("(4,3)",a["errors"][-1])

    def test_red_and_alpha_only_changes_do_not_hide(self):
        self.mask.paste(0,(0,0,10,8))
        self.mask.save(self.root/"mask.png")
        report = inspect(self.new)
        self.assertEqual(report["outside"],2)
        self.assertIn("(3,2)",report["errors"][0])

    def test_wrong_input_cannot_pass(self):
        for bad in ("1,8,7,3,2","0,0,0,1,1","1,0,0,1,0","1,0.5,0,1,1"):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                inspect(self.new,protect=[bad])
        with self.assertRaises(ValueError):
            inspect(self.new,proofs=[self.first])
        with self.assertRaises(ValueError):
            inspect(self.new,before=self.old,proofs=[self.first,self.first])
        for fields in (dict(clean="former.png"),dict(beforeClean="clean.png"),dict(page=2),
                       dict(box=[0,0,11,1]),dict(box=[True,0,1,1])):
            path=self.put("invalid.json",dict(items=[dict(self.item,**fields)]))
            with self.subTest(fields=fields),self.assertRaises(ValueError):
                inspect(self.new,before=self.old,proofs=[path])

    def test_wrong_source_or_misordered_pages(self):
        for fields in (dict(pageId="other"),dict(source="clean.png")):
            old=self.put("other.json", [dict(self.row,**fields)])
            with self.assertRaises(ValueError):
                inspect(self.new,before=old)
        with self.assertRaises(ValueError):
            inspect(self.put("dup.json", [self.row,self.row]))

    def test_no_jpeg_plate_or_color_mask(self):
        self.clean.convert("RGB").save(self.root/"bad.jpg")
        for fields in (dict(final="bad.jpg"),dict(mask="clean.png")):
            with self.subTest(fields=fields),self.assertRaises(ValueError):
                inspect(self.put("bad.json",[dict(self.row,**fields)]))
        Image.new("L",(1,1)).save(self.root/"mask.png")
        with self.assertRaises(ValueError):
            inspect(self.new)

    def test_text_mask_and_ancestor_move(self):
        word = dict(id="T",kind="text",content="同一声",children=[dict(kind="mask",id="M",file="v1")])
        group = dict(kind="group",id="G",children=[word],opacity=1)
        data = [dict(id="p",size=dict(width=10,height=8),layers=[group])]
        original = self.put("before_text.json",data)
        self.assertFalse(inspect(self.new,before=self.old,text=[original,original])["errors"])
        for scenario in ("word","parent","mask"):
            other=deepcopy(data)
            parent=other[0]["layers"][0]
            child=parent["children"][0]
            if scenario=="parent":
                parent["opacity"]=0.5
            elif scenario=="word":
                child["content"]="另一声"
            else:
                child["children"][0]["file"]="v2"
            changed = self.put("after_text.json",other)
            self.assertTrue(inspect(self.new,before=self.old,text=[original,changed])["errors"])


if __name__=="__main__":
    unittest.main()
