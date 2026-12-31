"""只在临时目录用色块测试分段、派工和合稿。"""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import segments as seg


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


class Workflow(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(redirect_stdout(StringIO()))
        root = Path(tmp.name)
        self.src = root / "原稿"
        self.src.mkdir()
        self.plan = root / "分段.json"
        self.dest = root / "初译"
        self.out = root / "合稿.json"
        for number in (10, 2, 1):
            im = Image.new("RGB", (12, 18), "white")
            im.paste("blue", (0, 6, 12, 18))
            im.save(self.src / f"{number}.png")
        seg.init(self.src, self.plan)
        self.data = seg.read(self.plan)
        pages = self.data["pages"]
        self.assertEqual([p["source"] for p in pages], ["1.png", "2.png", "10.png"])
        self.data.update(editor_notes="私注甲", shared="称呼表",
                         facts=[dict(who="澪", when="正篇", detail="店员",
                                     source="扉页名牌", memo="私注乙")])
        pages[0]["parts"] = [dict(role="日常", spots=["右泡", "左泡"], context="接下页 Q1")]
        pages[1]["parts"] = [
            dict(role="日常", box=[0, 0, 12, 6], spots=["1格"], context="接上页 Q1"),
            dict(role="色情", box=[0, 6, 12, 18], spots=["2格"], context="单岗提示", memo="私注丙")]
        pages[2]["parts"] = [dict(role="日常", spots=[])]
        write(self.plan, self.data)

    def returned(self):
        seg.prepare(self.plan, self.dest)
        for role in seg.ROLES:
            path = self.dest / role / "回稿.json"
            data = seg.read(path)
            data["rows"].reverse()
            for row in data["rows"]:
                if row["loc"] == "无字核对":
                    row.update(state="无字", note="双色块")
                else:
                    row.update(state="已译", speaker="澪", ja="はい", zh="嗯")
            write(path, data)

    def test_dispatch(self):
        self.returned()
        for role in seg.ROLES:
            target = self.dest / role
            task = seg.read(target / "任务.json")
            message = (target / "派工.txt").read_text(encoding="utf-8")
            self.assertIn("尊重作者设定", message)
            self.assertIn("按本篇出处和本段时间线核对人物信息", message)
            self.assertIn("只采用有据可查的设定", message)
            self.assertIn(str(seg.SKILL / "references/translation.md"), message)
            self.assertEqual(task["facts"], [dict(who="澪", when="正篇", detail="店员", source="扉页名牌")])
            for p in target.iterdir():
                if p.suffix != ".png":
                    text = p.read_text(encoding="utf-8")
                    self.assertNotIn("私注", text)
                    self.assertNotIn(str(self.src), text)
                    if role == "日常":
                        self.assertNotIn("单岗提示", text)
            self.assertEqual([u["segment"] for u in task["units"]],
                             [1, 1, 3] if role == "日常" else [2])
        with Image.open(self.dest / "日常/P002-01.png") as im:
            self.assertEqual(im.size, (12, 6))
            self.assertEqual(im.getpixel((0, 5)), (255, 255, 255, 255))
        with Image.open(self.dest / "色情/P002-02.png") as im:
            self.assertEqual(im.size, (12, 12))
            self.assertEqual(im.getpixel((0, 0)), (0, 0, 255, 255))

    def test_character_facts_keep_source_and_timeline(self):
        facts = [dict(who="澪", when="回忆", detail="大学生", source="第1页介绍"),
                 dict(who="澪", when="现在", detail="25岁", source="第2页介绍")]
        self.data["facts"] = facts
        write(self.plan, self.data)
        seg.prepare(self.plan, self.dest)
        for role in seg.ROLES:
            self.assertEqual(seg.read(self.dest / role / "任务.json")["facts"], facts)

    def test_merge(self):
        self.returned()
        path = self.dest / "色情/回稿.json"
        data = seg.read(path)
        data["rows"][0].update(state="待核", note="原笔不清")
        write(path, data)
        seg.merge(self.dest, self.out)
        result = seg.read(self.out)
        self.assertEqual(result["pending"], ["P002-02-01"])
        self.assertEqual([r["loc"] for u in result["units"] for r in u["rows"]],
                         ["右泡", "左泡", "1格", "2格", "无字核对"])
        with self.assertRaises(FileExistsError):
            seg.merge(self.dest, self.out)

    def test_invalid_returns(self):
        self.returned()
        path = self.dest / "日常/回稿.json"
        initial = path.read_text(encoding="utf-8")
        for change in (lambda d: d.update(run="旧批次"), lambda d: d.update(role="色情"),
                       lambda d: d["rows"].pop(),
                       lambda d: d["rows"].append(d["rows"][-1]),
                       lambda d: d["rows"][-1].update(id="P002-02-01"),
                       lambda d: d["rows"][-1].update(zh=""),
                       lambda d: d["rows"][-1].update(loc="改位置")):
            data = json.loads(initial)
            change(data)
            write(path, data)
            with self.assertRaises(ValueError):
                seg.merge(self.dest, self.out)
            self.assertFalse(self.out.exists())

    def test_incomplete_plan(self):
        for change in (lambda p: p["pages"].pop(),
                       lambda p: p["pages"][1]["parts"][0].pop("box"),
                       lambda p: p["pages"][1]["parts"][0].update(box=[0, 0, 14, 6]),
                       lambda p: p["pages"][1]["parts"][0].update(spots=["2格"]),
                       lambda p: p["pages"][0]["parts"][0].update(role=""),
                       lambda p: p["facts"][0].update(source="")):
            data = seg.read(self.plan)
            change(data)
            with self.assertRaises(ValueError):
                seg.layout(data)

    def test_single_role(self):
        self.data["pages"][1]["parts"][1].update(role="日常", new=True)
        self.data["facts"] = []
        write(self.plan, self.data)
        seg.prepare(self.plan, self.dest)
        self.assertFalse((self.dest / "色情").exists())
        task = seg.read(self.dest / "日常/任务.json")
        self.assertEqual([u["segment"] for u in task["units"]], [1, 1, 2, 2])
        self.assertEqual(task["facts"], [])


if __name__ == "__main__":
    unittest.main()
