"""Generated markers stand in for S, the two editors and the independent binder."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import json, os, shutil, subprocess, sys, unittest
from unittest.mock import patch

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
        self.assertIn("本稿协作", self.next()["sender_note"])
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

    def test_cli_start_returns_the_first_ticket_in_one_request(self):
        flow.start(self.job, self.src, "localize", desk_tools=True, model_led=True)
        got = subprocess.run([sys.executable, "-B", "-X", "utf8", flow.__file__, "declared",
                              str(self.job), "--version", "0", "--next"],
                             capture_output=True, encoding="utf8", timeout=20, check=True)
        envelope = json.loads(got.stdout)
        self.assertEqual(envelope, self.next())
        self.assertEqual(envelope["action"], "native_task")
        self.assertEqual(envelope["phase"], "SPLIT")
        self.assertEqual(len(flow.load(self.job)["milestones"]), 1)

    def test_app_handoff_matches_direct_and_does_not_run_until_sent(self):
        cli = [sys.executable, "-B", "-X", "utf8", flow.__file__]
        def call(command, *args):
            return subprocess.run(cli+[command, str(self.job), *args], capture_output=True,
                                  encoding="utf8", timeout=20, check=True).stdout.strip()
        self.assertEqual(call("start", "--chat", "--desk-app", "--source", str(self.src),
                              "--mode", "full", "--translate-cover", "--no-translate-sfx"), "SCOPE")
        self.assertFalse((self.job / "A").exists())
        state = flow.load(self.job)
        self.assertEqual(state["entrypoint"], "codex")
        self.assertTrue(state["desk_app"] and state["model_led"] and state["translate_cover"])
        self.assertFalse(state["translate_sfx"] or state.get("native_cli") or state.get("desk_tools"))
        thread = "12345678-0000-4000-a000-123456789abc"
        with patch.dict(os.environ, CODEX_THREAD_ID=thread):
            initial = json.loads(call("app", "--next"))
            self.assertEqual(initial, self.next())
            self.assertEqual(initial["action"], "create_thread")
            self.assertNotIn(thread, str(initial))
            self.assertEqual(flow.load(self.job)["app_thread"], thread)
            self.assertEqual(chat.receive_app(self.job)["action"], "resume")
        with patch.dict(os.environ, CODEX_THREAD_ID="12345678-0000-4000-a000-123456789def"):
            occupied = chat.receive_app(self.job)
            self.assertEqual(occupied["action"], "open_thread")
            self.assertEqual(occupied["thread"], thread)
            self.assertNotIn("prompt", occupied)
        (self.job / "A" / flow.MD).write_text("模拟人物", encoding="utf8")
        for command, action in [("submit-a", "review"), ("approve", "create_thread"),
                                ("submit-b", "create_thread"), ("submit-s", "create_threads"),
                                ("submit-c2", "create_threads"), ("submit-c1", "create_thread"),
                                ("submit-m", "done")]:
            self.submit(command)
            reply = self.next()
            self.assertEqual(reply["action"], action)
            self.assertEqual(flow.load(self.job)["app_thread"], thread)
            self.assertNotIn(thread, str(reply))
            if command == "submit-s":
                self.assertEqual([t["key"] for t in reply["tickets"]], list(NAMES))
        self.assertIn("汉化交付", reply["files"])

    def test_app_id_is_optional_and_held_apart_from_other_jobs(self):
        with patch.dict(os.environ, CODEX_THREAD_ID="not-a-thread?prompt=untrusted"):
            for mode in ("ja", "md", "localize"):
                folder = self.home / mode
                flow.start(folder, self.src, mode, chat=True, model_led=True, desk_app=True)
                result = chat.receive_app(folder)
                self.assertEqual(result["phase"], "SPLIT" if mode == "localize" else "READ")
                self.assertEqual(result["action"], "create_thread")
                self.assertNotIn("app_thread", flow.load(folder))
                self.assertEqual(chat.receive_app(folder)["action"], "resume")
        for mode in ("cli", "direct", "api"):
            folder = self.home / mode
            flow.start(folder, self.src, "md", desk_tools=mode!="direct", chat=mode=="direct", model_led=mode!="api")
            with self.assertRaisesRegex(flow.Fault, "OTHER_ENTRY"):
                chat.receive_app(folder)
            self.assertEqual(flow.load(folder)["phase"], "SCOPE")

    def test_app_duplicate_launch_only_issues_one_first_ticket(self):
        flow.start(self.job, self.src, "localize", chat=True, model_led=True, desk_app=True)
        with patch.dict(os.environ, CODEX_THREAD_ID=""), ThreadPoolExecutor(max_workers=2) as pool:
            attempts = list(pool.map(chat.receive_app, [self.job, self.job]))
        self.assertEqual(sorted(t["action"] for t in attempts), ["create_thread", "resume"])
        self.assertEqual(flow.load(self.job)["version"], 1)

    def test_concurrent_editors_have_separate_full_page_proofs_and_local_page_numbers(self):
        from argparse import Namespace
        self.prepare()
        self.anonymous()
        state = flow.load(self.job)
        folders = [self.ver / part / "C/临时/汉化工作区" for part in NAMES]
        def run(root):
            return visual.sheets(root, Namespace(pages=[], clean="工程/{页}-clean.png",
                                final="交付/zh-cn/{页}.jpg"))
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.map(run, folders)
        self.assertNotEqual(first["folder"], second["folder"])
        for root, result in zip(folders, (first, second)):
            self.assertTrue(Path(result["folder"]).is_relative_to(root))
            self.assertEqual(result["sheets"][1]["source"], "003.jpg")
            self.assertEqual(result["review"], [])
            with Image.open(Path(result["folder"]) / "002.png") as sheet:
                self.assertEqual(sheet.size, (205,150))
                with Image.open(root / "原稿/003.jpg") as original:
                    self.assertEqual(sheet.getpixel((99,149)), original.getpixel((99,149)))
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

    def test_direct_localize_surfaces_font_choice_before_lettering(self):
        self.assertEqual(self.start("localize", True), "SPLIT")
        self.assertNotIn("specimen.py", self.next()["prompt"])
        self.submit("submit-s2")
        packet = self.next()
        self.assertIn("选字链接", packet["sender_note"])
        ticket, = packet["tickets"]
        self.assertEqual(ticket["key"], "对象二")
        prompt = ticket["prompt"]
        self.assertIn("直接汉化", prompt)
        self.assertIn("代选", prompt)
        self.assertLess(prompt.index("选字页"), prompt.index("可亲自翻嵌"))
        self.assertIn("确认后", prompt)
        self.assertIn("specimen.py", prompt)
        self.assertIn("--book", prompt)
        self.assertNotIn("对象一", prompt)
        self.assertNotIn(self.src.name, prompt)
        self.assertEqual(self.next(), packet)
        self.assertNotIn("font_proofs", packet)
        # Run the actual dispatched command, without a GUI, renderer or paid model.
        root = self.ver / "对象二/C/临时/汉化工作区"
        (root / "原稿").mkdir(parents=True)
        (root / "临时").mkdir()
        shutil.copyfile(self.src / "1.jpg", root / "原稿/001.jpg")
        sample = dict(file="001.jpg", page=1, box=[0,0,50,50], caption="春")
        cfg = dict(title="样张", fonts=["测试"],
                   groups=[dict(name="对白", cue="横画", demo="春", samples=[sample])])
        (root / "临时/字样选区.json").write_text(json.dumps(cfg), encoding="utf8")
        command, = [line for line in prompt.splitlines() if "specimen.py" in line]
        import shlex
        argv = shlex.split(command)
        link = subprocess.check_output([sys.executable, *argv[1:]], cwd=root, encoding="utf8").splitlines()[-1]
        self.assertEqual(self.next()["font_proofs"], {"对象二":link})
        self.assertIn("对象二 · " + link, flow.step(self.job, "status"))
        self.assertNotIn("对象一", str(self.next()))
        self.assertEqual(self.next()["tickets"], packet["tickets"])
        self.submit("submit-c2")
        self.assertNotIn("font_proofs", self.next())
        self.assertNotIn("选字页", flow.step(self.job, "status"))

    def test_only_current_published_proof_links_are_relayed(self):
        from specimen import publish_book_proof, proof_link
        self.start("localize", True)
        self.submit("submit-s")
        for part in NAMES:
            work = self.ver / part / "C/临时/汉化工作区"
            (work / "临时").mkdir(parents=True)
            (work / "工作台校样").mkdir()
            target = work / "工作台校样/选字01.html"
            target.write_bytes(b"test")
            publish_book_proof(target)
        self.assertEqual(set(self.next()["font_proofs"]), set(NAMES))
        self.submit("submit-c1")
        self.assertEqual(self.next()["font_proofs"], {"对象二":proof_link(target)})
        target.unlink()
        self.assertNotIn("font_proofs", self.next())
        (work / "临时/.shiba-font-proof").write_text("../原稿/001.jpg", encoding="utf8")
        self.assertNotIn("font_proofs", self.next())
        self.assertEqual(self.submit("submit-c2"), "MERGE")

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
