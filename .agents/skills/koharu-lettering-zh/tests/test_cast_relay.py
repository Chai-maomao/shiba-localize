"""Generated markers stand in for S, the two editors and the independent binder."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import json, shutil, sys, unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import cast_flow as flow
import cast_chat as chat
import cast_visual as visual
import cast_rollback as rollback
from cast_relay import NAMES
from package_book import package


class ModelRelay(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.src = self.home / "合本の原題"
        self.src.mkdir()
        for n in range(1,6):
            Image.new("RGB", (100,150), (n*42,51,32)).save(self.src / f"{n}.jpg")
        self.job = self.home / ".cast-jobs" / ("e"*32)
        self.ver = self.job / "v001"

    def start(self, mode="full", direct=False):
        flow.start(self.job, self.src, mode, desk_tools=not direct, chat=direct, model_led=True)
        return flow.step(self.job, "declared", 0)

    def next(self):
        return chat.ticket(self.job, next_step=True)

    def submit(self, cmd):
        return flow.step(self.job, cmd, flow.load(self.job)["version"])

    def change(self, op):
        s=flow.load(self.job)
        return rollback.change(self.job,op,s["phase"],s["version"],s.get("epoch",""))

    def prepare(self):
        self.assertEqual(self.start(),"READ")
        self.assertEqual(self.next()["action"],"native_task")
        draft = self.job / "A" / flow.MD
        draft.write_text("稿一",encoding="utf8")
        self.assertEqual(self.submit("submit-a"),"REVIEW")
        self.assertEqual(self.next()["action"],"review")
        draft.write_text("作者修改",encoding="utf8")
        self.assertEqual(self.submit("approve"),"DESIGN")
        self.assertEqual((self.ver / "B/input" / flow.MD).read_text(encoding="utf8"), "作者修改")
        self.assertNotIn(str(self.job / "A"),self.next()["prompt"])
        self.assertEqual(self.submit("submit-b"),"SPLIT")
        self.assertIn("cast-s.md",self.next()["prompt"])

    def anonymous(self):
        for part, ids in zip(NAMES, ((1,3,5),(2,4))):
            work = self.ver / part / "C/临时/汉化工作区"
            root = work / "原稿"
            root.mkdir(parents=True)
            Image.new("RGB",(100,150),"white").save(root / "002.jpg")
            (work / "附页.txt").write_text("002.jpg\n",encoding="utf8")
            for index,n in enumerate(ids,1):
                shutil.copyfile(self.src / f"{n}.jpg", root / f"{index+(index>1):03}.jpg")
                page = visual.body_page(work,index)
                self.assertEqual(page.read_bytes(), (self.src / f"{n}.jpg").read_bytes())
                dest = work / "交付/zh-cn"
                dest.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(page, dest/f"{index:03}.jpg")
        (self.ver / "收尾").mkdir()
        (self.ver / "收尾/合稿清单.txt").write_text("private-join-index",encoding="utf8")
        self.assertEqual(self.submit("submit-s"),"LOCALIZE")
        tasks = self.next()
        self.assertNotIn("private-join-index",str(tasks))
        self.assertEqual(tasks["action"],"native_tasks")
        self.assertEqual([t["key"] for t in tasks["tickets"]], list(NAMES))
        for i,t in enumerate(tasks["tickets"]):
            self.assertEqual(t["title"],"汉化主编 · "+NAMES[i])
            self.assertIn(f"submit-c{i+1}",t["prompt"])
            self.assertEqual(t["prompt"].count("按需对照工作流内的规范"), 1)
            self.assertIn("首条消息各附对应规范路径", t["prompt"])
            for private in (self.src.name,"收尾","合稿清单","source.txt",NAMES[1-i],"原页码","cast-s.md"):
                self.assertNotIn(private,str(t))
        self.assertFalse((self.ver / "C").exists())

    def test_same_native_editor_brief_and_optional_tools_in_both_clients(self):
        from argparse import Namespace
        self.prepare()
        self.anonymous()
        tickets = self.next()["tickets"]
        state = flow.load(self.job)
        direct = dict(state, entrypoint="codex", desk_tools=False)
        from cast_relay import brief
        for entry in tickets:
            item = dict(direct, active_part=entry["key"])
            self.assertEqual(entry["prompt"], brief(self.job, item))
            self.assertIn("可由同一位独立校对兼看", entry["prompt"])
            self.assertIn("sheets", entry["prompt"])
            self.assertIn("changes", entry["prompt"])
            work = self.ver / entry["key"] / "C/临时/汉化工作区"
            self.assertFalse((work / "临时").exists())
            args = Namespace(pages=[], clean="工程/{页}-clean.png", final="交付/zh-cn/{页}.jpg")
            report = visual.sheets(work, args)
            self.assertEqual(report["review"], [])
            self.assertEqual([r["source"] for r in report["sheets"]],
                             ["001.jpg", "003.jpg"] + (["004.jpg"] if entry["key"]==NAMES[0] else []))
            self.assertTrue(Path(report["folder"]).is_relative_to(work / "临时"))
        self.assertEqual(flow.load(self.job), state)

    def test_reverse_handoff_model_finishes_zero_based(self):
        self.prepare()
        self.anonymous()
        self.assertEqual(self.submit("submit-c2"),"LOCALIZE")
        self.assertEqual(self.submit("submit-c2"),"LOCALIZE")
        self.assertEqual([t["key"] for t in self.next()["tickets"]],["对象一"])
        self.assertEqual(self.submit("submit-c1"),"MERGE")
        marks=flow.load(self.job)["milestones"]
        self.assertEqual([m["completed"] for m in marks if m["completed"]],["对象二","对象一"])
        self.assertNotIn("private-join-index",json.dumps(marks,ensure_ascii=False))
        self.assertFalse((self.ver/"C").exists())
        self.assertIn("cast-m.md",self.next()["prompt"])
        self.assertIn(self.src.name,self.next()["title"])
        dest=self.ver / "C/临时/汉化工作区/交付"
        (dest / "zh-cn").mkdir(parents=True)
        for i in range(5):
            work=self.ver/NAMES[i%2]/"C/临时/汉化工作区"
            shutil.copyfile(work/f"交付/zh-cn/{i//2+1:03}.jpg", dest/f"zh-cn/{i:03}.jpg")
        book,_=package(dest,self.src.name,5,first=0)
        with ZipFile(book) as archive:
            self.assertEqual(archive.namelist(),["zh-cn/"]+[f"zh-cn/{i:03}.jpg" for i in range(5)])
            for i in range(5):
                self.assertEqual(archive.read(f"zh-cn/{i:03}.jpg"), (self.src/f"{i+1}.jpg").read_bytes())
        self.assertEqual(self.submit("submit-m"),"DONE")
        self.assertEqual(self.next()["files"]["汉化交付"],str(dest))
        self.assertEqual(self.change("to-LOCALIZE"),"LOCALIZE")
        self.assertFalse(dest.exists())
        self.assertTrue((self.ver/"收尾/合稿清单.txt").exists())
        self.assertEqual(self.change("continue"),"MERGE")
        self.assertEqual(self.change("to-SPLIT"),"SPLIT")
        self.assertEqual(self.change("continue"),"LOCALIZE")
        self.assertEqual(len(self.next()["tickets"]),2)
        for part in NAMES:
            root=self.ver/part/"C/临时/汉化工作区"
            self.assertTrue((root/"附页.txt").is_file())
            self.assertTrue((root/"原稿/001.jpg").is_file())
            self.assertFalse((root/"交付").exists())
        self.assertEqual(self.change("to-READ"),"READ")
        self.assertEqual((self.job/"A"/flow.MD).read_text(encoding="utf8"),"稿一")

    def test_simultaneous_reports_no_host_acceptance(self):
        self.start("localize")
        self.submit("submit-s")
        with ThreadPoolExecutor(max_workers=2) as pool:
            result=list(pool.map(self.submit, ("submit-c1","submit-c2")))
        self.assertCountEqual(result,["LOCALIZE","MERGE"])
        self.assertEqual(self.submit("submit-m"),"DONE")
        self.assertEqual(self.next()["action"],"done")
        self.assertFalse((self.ver/"C").exists())

    def test_only_second_group_and_direct_rewind(self):
        self.assertEqual(self.start("localize",True),"SPLIT")
        self.assertEqual(self.next()["action"],"create_thread")
        self.submit("submit-s2")
        self.assertEqual(self.next()["action"],"create_threads")
        self.assertEqual([t["key"] for t in self.next()["tickets"]],["对象二"])
        self.assertEqual(self.submit("submit-c2"),"MERGE")
        self.assertEqual(self.change("to-SCOPE"),"SCOPE")
        self.assertEqual(self.change("continue"),"SPLIT")
        self.assertEqual(len(list((self.ver/"S/原稿").glob("*.jpg"))),5)
        self.assertEqual(self.submit("submit-s1"),"LOCALIZE")
        self.assertEqual(self.submit("submit-c1"),"MERGE")

    def test_unrelated_modes_stop_early(self):
        self.start("md")
        self.assertEqual(self.submit("submit-a"),"DONE")
        self.assertNotIn("split_editors",flow.load(self.job))
        self.assertEqual(self.next()["action"],"done")
