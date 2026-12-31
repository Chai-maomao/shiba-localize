"""Read-only native C proof tools. All inputs are synthetic, never original books."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from PIL import Image, ImageDraw

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import cast_flow as flow
from visual_proof import differences


class NativeProof(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        src = self.root / "测试图"
        src.mkdir()
        image = Image.new("RGB", (240, 340), "white")
        draw = ImageDraw.Draw(image)
        draw.rectangle((50, 45, 190, 290), outline="black", width=2)
        self.clean = image.copy()
        draw.rectangle((100, 120, 126, 168), fill="black")
        draw.rectangle((6, 7, 8, 10), fill="black")
        image.save(src / "1.png")
        self.job = self.root / "example"
        flow.start(self.job, src, "localize", chat=True)
        flow.step(self.job, "declared", 0)
        self.work = self.job / "v001/C/临时/汉化工作区"
        self.project = self.work / "工程"
        self.project.mkdir()
        self.manual = self.project / "手调.psd"
        self.manual.write_bytes(b"do not overwrite the user's work")
        self.clean.save(self.project / "001-clean.png")
        (self.work / "交付/zh-cn").mkdir(parents=True)
        self.clean.save(self.work / "交付/zh-cn/001.jpg")
        self.mask = Image.new("L", image.size)
        self.mask.paste(255, (98, 118, 128, 170))
        self.mask.save(self.project / "实际.png")
        self.cfg = dict(page=1, erase=[[98,118,30,52]], protect=[[50,45,140,2]], layers=[])

    def save(self, cfg):
        (self.project / "001.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")

    def snap(self):
        return {p.relative_to(self.work): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in self.work.rglob("*") if p.is_file() and p.relative_to(self.work).parts[0] != "临时"}

    def inspect(self, *options, status=0, page=1):
        before = self.snap()
        cmd = [sys.executable, "-I", "-B", "-X", "utf8", str(SCRIPTS / "cast_visual.py"),
               str(page), "--json", *options]
        result = subprocess.run(cmd, cwd=self.work, capture_output=True, encoding="utf8", timeout=50)
        self.assertEqual(result.returncode, status, result.stdout[:480] + result.stderr[-650:])
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(self.snap(), before)
        return json.loads(result.stdout)

    def test_exact_signed_channels_and_neutral_gray(self):
        a = Image.new("RGB",(3,257),(35,35,35))
        b = a.copy()
        a.putpixel((0,256), (0,0,0))
        a.putpixel((1,256), (255,255,255))
        b.putpixel((0,256), (255,255,255))
        b.putpixel((1,256), (0,0,0))
        blend = differences(a,b,"blend")
        self.assertEqual(blend.getpixel((2,0)), (128,128,128))
        self.assertEqual(blend.getpixel((0,256)), (255,255,255))
        self.assertEqual(blend.getpixel((1,256)), (0,0,0))
        signs = differences(a,b,"sign")
        self.assertEqual(signs.getpixel((0,256)), (255,0,0))
        self.assertEqual(signs.getpixel((1,256)), (0,0,255))
        self.assertEqual(signs.getpixel((2,0)), (0,0,0))
        a.putpixel((1,3), (190,8,34))
        b.putpixel((1,3), (188,7,37))
        self.assertEqual(differences(a,b,"abs").getpixel((1,3)), (8,4,12))
        self.assertEqual(differences(a,b,"blend").getpixel((1,3)), (127,127,129))

    def test_viewer_is_independent_and_reruns_do_not_replace_results(self):
        self.save(self.cfg)
        status = (self.job / "status.json").read_bytes()
        first = self.inspect()
        self.assertEqual(first["mask"], "planned")
        self.assertEqual(first["change"]["outside"], 12)
        self.assertEqual(first["change"]["changed"], 12 + 27 * 49)
        self.assertEqual(first["errors"], [])
        self.assertIn("outside", [x["code"] for x in first["hints"]])
        self.assertTrue(Path(first["viewer"]).is_relative_to(self.work / "临时"))
        html = Path(first["viewer"]).read_text(encoding="utf8")
        self.assertIn("计划选区", html)
        self.assertNotIn("__REPORT__", html)
        self.assertNotIn("<script src=",html)
        self.assertEqual(len(first["views"]), 9)
        for view in first["views"]:
            with Image.open(Path(first["viewer"]).parent / (view["key"] + ".png")) as im:
                self.assertEqual(im.size, (240,340))
        second = self.inspect("--mask","工程/实际.png","--box","5","6","15","15","--edges")
        self.assertEqual(second["mask"],"actual")
        self.assertNotEqual(first["viewer"],second["viewer"])
        self.assertEqual(second["change"]["changed"],12)
        issue = next(h for h in second["hints"] if h["code"]=="outside")
        self.assertEqual(issue["box"],[6,7,3,4])
        self.assertEqual(Path(first["viewer"]).read_text(encoding="utf8"),html)
        self.assertEqual((self.job / "status.json").read_bytes(), status)
        self.assertFalse((self.work / "验收.txt").exists())
        self.assertFalse((self.work / "校对台账").exists())

    def test_image_only_does_not_require_layout_or_clean_plate(self):
        self.save(dict(unrelated=True))
        (self.project / "001-clean.png").unlink()
        (self.work / "交付/zh-cn/001.jpg").unlink()
        r = self.inspect()
        self.assertEqual([v["key"] for v in r["views"]],["original"])
        self.assertTrue(r["notes"])
        self.assertFalse(r["errors"])
        self.assertNotIn("change",r)
        self.assertFalse(self.inspect("--images-only","--measure")["errors"])

    def test_protected_mask_and_nonrectangular_selection(self):
        self.cfg.update(erase=[dict(box=[82,68,96,150], mode="box",
                        write=[[85,70],[170,70],[170,115],[85,115]])], protect=[[104,80,21,19]])
        self.save(self.cfg)
        result = self.inspect()
        folder = Path(result["viewer"]).parent
        with Image.open(folder/"mask.png") as img:
            self.assertNotEqual(img.getpixel((93,94)),(255,255,255))
            self.assertEqual(img.getpixel((93,200)),(255,255,255))
            r,g,b = img.getpixel((113,92))
            self.assertGreater(r,g)
        self.assertEqual(result["mask"],"planned")

    def test_box_and_page_errors_are_local(self):
        for box in (["-1","0","40","80"], ["30","10","212","150"]):
            self.assertTrue(self.inspect("--box",*box,status=2)["errors"])
        self.assertTrue(self.inspect(page=2,status=2)["errors"])
        self.assertTrue(self.inspect("--clean",str(self.root / "测试图/1.png"),status=2)["errors"])
        bad = self.project / "bad.png"
        Image.new("L",(239,340)).save(bad)
        self.assertIn("尺寸",str(self.inspect("--mask","工程/bad.png",status=2)["errors"]))
        self.save(dict(self.cfg,erase=[[20,330,60,35]]))
        self.assertIn("超出原图",str(self.inspect("--plan","工程/001.json",status=2)["errors"]))
        self.assertEqual(flow.load(self.job)["phase"],"LOCALIZE")

    def test_known_plates_manifest_and_wrong_source(self):
        path = self.project / "清底.json"
        row = dict(pageId="p",source="../原稿/001.png",final="001-clean.png",mask="实际.png")
        path.write_text(json.dumps(dict(pages=[row])),encoding="utf8")
        report = self.inspect("--plates","工程/清底.json")
        self.assertEqual(report["mask"],"actual")
        self.assertEqual(report["change"]["outside"],12)
        row["source"]="001-clean.png"
        path.write_text(json.dumps([row]),encoding="utf8")
        self.assertIn("原稿与本页不同",str(self.inspect("--plates","工程/清底.json",status=2)["errors"]))

    @unittest.skipUnless(os.name == "nt", "Windows glyph renderer")
    def test_native_ink_no_file_outputs_and_visual_advice(self):
        self.cfg["layers"] = [dict(text="示例", font="黑体",size=26,box=[80,94,66,110],safe=[92,128,7,7])]
        self.save(self.cfg)
        result = self.inspect("--measure")
        self.assertFalse(result["errors"])
        self.assertTrue(result["metrics"])
        self.assertTrue(result["ink"])
        self.assertIn("edge",{v["code"] for v in result["hints"]})
        self.assertFalse((self.work / "临时").exists())
        self.cfg["layers"][0].update(box=[113,140,5,5])
        self.save(self.cfg)
        over = self.inspect("--measure")
        self.assertIn("越出文字框",str(over["hints"]))
        self.cfg["layers"][0]["box"]=[0,0,6,9]
        self.save(self.cfg)
        self.assertIn("越出画布",str(self.inspect("--measure",status=2)["errors"]))
        self.cfg["layers"][0].update(box=[80,94,66,110],text="\U000f1001")
        self.save(self.cfg)
        self.assertTrue(self.inspect("--measure",status=2)["errors"])

    def test_standalone_direction_probe(self):
        self.save({"directions":[{"kind":"speech","sourceBox":[90,100,52,98]}]})
        result = self.inspect("--measure")
        self.assertEqual(result["axes"][0]["layer"],1)
        self.assertIn("原图实测", str(result["measurements"]))
        self.assertFalse((self.work / "临时").exists())


if __name__ == "__main__":
    unittest.main()
