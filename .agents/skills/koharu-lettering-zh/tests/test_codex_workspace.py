"""Exercise the Codex route with locally generated, solid colour test pages."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import cast_flow as flow
import cast_pages
import codex_workspace as chat
from desk_review import ReviewError


class Chat(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.job = base / "模拟任务"
        self.source = base / "不出现在派工票的路径"
        self.source.mkdir()
        Image.new("RGB", (480, 640), "#338855").save(self.source / "01.jpg")
        self.home = self.job / "v001/C/临时/汉化工作区"

    def start(self, mode):
        args = [sys.executable, "-B", "-X", "utf8", flow.__file__, "start", str(self.job),
                "--source", str(self.source), "--mode", mode, "--codex"]
        self.assertEqual(subprocess.check_output(args).strip(), b"SCOPE")
        self.assertTrue(flow.load(self.job)["desk_tools"])
        flow.step(self.job, "declared", 0)

    def call(self, op, path="", body="", token=None):
        return chat.run(self.home, dict(op=op, path=path, body=body), token)

    def assign(self, role, data):
        tickets = json.loads(self.call("dispatch", role, data))
        for t in tickets:
            self.assertNotIn(str(self.source), t)
            self.assertIn("禁止联网搜索", t)
            self.assertEqual("开工先通读 流程/references/清底与嵌字.md" in t, role == "嵌字")
        return [re.search("--worker ([0-9a-f]{32})", t)[1] for t in tickets]

    def finish(self):
        self.call("keep", "原稿/001.jpg", {"page": 1})
        with self.assertRaises(ReviewError):
            self.call("write", "验收.txt", "CHECKED")
        grants = self.assign("双岗校对", {"pages": [1]})
        self.assertEqual(len(set(grants)), 2)
        for worker in grants:
            with self.assertRaises(ReviewError):
                self.call("submit", token=worker)
            with self.assertRaises(ReviewError):
                self.call("view", "001", token=worker)
            for op, txt in [("blind", ""), ("compare", "整张测试图铺满绿色无文字")]:
                im = Path(self.call(op, "001", txt, worker))
                self.assertTrue(im.is_relative_to(self.home / "临时" / "Codex" / worker))
                with Image.open(im) as preview:
                    self.assertEqual(preview.size, (480, 640))
            self.call("record", "001", dict(checked="保留页四边完整颜色和原图一致", issues=[]), worker)
        self.assertEqual(self.assign("双岗校对", {"pages": [1]}), [])
        self.call("package", body={"title": "緑", "count": 1})
        self.assertFalse((self.home/"验收.txt").exists())
        self.assertEqual(self.call("submit"), "DONE")
        self.assertEqual((self.home/"验收.txt").read_text("utf-8"), "CHECKED")
        with self.assertRaises(ReviewError):
            self.call("init")

    def test_editor_takes_over_without_review_authority(self):
        self.start("localize")
        self.call("init")
        src = "原稿/001.jpg"
        plan = dict(page=1, erase=[], layers=[])
        self.call("letter", src, plan)
        state = json.loads(self.call("measure", src, dict(page=1, inspect=True)))
        edit = dict(page=1, base=state["base"], patch={"protect":{"+":[[12,12,20,12]]}})
        self.assertIn("未写入", self.call("measure", src, edit))
        self.assertIn("交付/zh-cn/001.jpg", self.call("letter", src, edit))
        with self.assertRaises(ReviewError):
            self.call("record","001",dict(checked="自签",issues=[]))
        with self.assertRaises(ReviewError):
            self.call("write","验收.txt","CHECKED")

    def test_direct(self):
        self.start("localize")
        self.assertEqual(flow.step(self.job, "ticket"), "请帮我汉化这本漫画。")
        ticket = flow.step(self.job, "ticket", codex=True)
        self.assertIn("codex-c.md", ticket)
        self.assertIn(str(self.home), ticket)
        self.assertNotIn(str(self.source), ticket)
        cmd = [sys.executable, "-B", "-I", "-X", "utf8", chat.__file__]
        self.assertIn("keep", subprocess.check_output(cmd, cwd=self.home, input=b'{"op":"init"}').decode())
        self.assertIn("001 原稿/001.jpg", self.call("pages"))
        token, = self.assign("初译", {"files": ["原稿/001.jpg"], "task": "检查绿色样页"})
        self.assertIn("初译", self.call("read", "流程/初译入口.md", token=token))
        self.assertEqual(self.call("size", "原稿/001.jpg", token=token), "480x640")
        with self.assertRaises(ReviewError):
            self.call("read", "译稿/未授权.md", token=token)
        with self.assertRaises(ReviewError):
            self.call("dispatch", "嵌字", {"files": ["原稿/001.jpg"], "task": "模拟"})
        self.call("write", "译稿/定稿.md", "示例译文")
        worker, = self.assign("嵌字", {"files": ["原稿/001.jpg","译稿/定稿.md"], "task": "核对模拟页"})
        key = "流程/references/清底与嵌字.md"
        self.assertEqual(self.call("read", key, token=worker), (self.home / key).read_text("utf-8-sig"))
        self.finish()

    def test_full_from_existing_desk_job(self):
        flow.start(self.job, self.source, "full", desk_tools=True)
        flow.step(self.job, "declared", 0)
        self.assertIn("cast-a.md", flow.step(self.job, "ticket", codex=True))
        (self.job / "A/人物.md").write_text(
            "- 尺寸：480x640\n## P01 花子\n- 日文名：花子\n- 简介：她种花。\n- 依据：第1页\n", encoding="utf8")
        self.assertEqual(flow.step(self.job, "submit-a", 0), "REVIEW")
        with self.assertRaises(flow.Fault):
            flow.step(self.job, "ticket", codex=True)
        flow.step(self.job, "approve", 0)
        self.assertIn("cast-b.md", flow.step(self.job, "ticket", codex=True))
        b = self.job / "v001/B"
        layout = json.loads((b / "layout.json").read_bytes())
        layout["notes"] = ["一人で花を育てている。"]
        flow.write(b / "layout.json", layout)
        data, _, sha = flow.snapshot(b / "input")
        pages = b / "pages"
        pages.mkdir()
        order = cast_pages.plan(b, data, "ja")[1]
        names = [f"{i+1:03}.jpg" for i in range(len(order))]
        for i, name in enumerate(names):
            Image.new("RGB", (480, 640), (255, 255, 245-i)).save(pages / name)
        flow.write(pages / "manifest.json", dict(input=sha, copy=flow.digest(b, ["layout.json"]),
                   output=flow.digest(pages, names), placement=cast_pages.order(order, data["anchors"])))
        self.assertEqual(flow.step(self.job, "submit-b", 1), "LOCALIZE")
        self.assertIn("reading", self.call("init"))
        self.assertEqual(self.call("pages"), "001 原稿/001.jpg")
        self.assertIn("S001", self.call("sheets"))
        with self.assertRaises(ReviewError):
            self.call("keep", "原稿/001.jpg", {"page": 1})
        for row in self.call("reading").splitlines():
            self.call("view", row.split()[1])
        sheets = [row.split()[0] for row in self.call("sheets").splitlines()]
        self.assertTrue(sheets)
        for code in sheets:
            self.call("sheet_text", code, {"blocks": ["绿"]})
        worker, = self.assign("嵌字", {"sheets": sheets})
        for code in sheets:
            self.call("sheet_letter", code, {"boxes": [[30, 40, 120, 80]]}, worker)
        self.assertEqual(self.call("pages"), "001 原稿/001.jpg")
        self.finish()
        self.assertFalse((self.home / "临时/资料附页").exists())
        self.assertEqual(len(list((self.home / "原稿").iterdir())), 1)
        self.assertEqual(len(list((b.parent / "日文合刊").iterdir())), 1 + len(sheets))
