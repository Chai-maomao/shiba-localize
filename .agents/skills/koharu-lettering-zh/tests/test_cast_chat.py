"""Standalone Codex entry, normal project permissions, generated fixtures only."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import cast_flow as flow
import cast_chat as chat
from package_book import package


class DirectChat(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.src = self.root / "do not leak"
        self.src.mkdir()
        for i in (1,2,3):
            Image.new("RGB",(120,175),(84,40*i,57)).save(self.src / f"{i}.jpg")
        self.job = self.root / "J 01"
        self.work = self.job / "v001/C/临时/汉化工作区"

    def cmd(self, action, *args, code=0):
        done = subprocess.run([sys.executable, "-B", "-X", "utf8", str(SCRIPTS / "cast_flow.py"),
                               action, str(self.job), *args], capture_output=True, encoding="utf8")
        self.assertEqual(done.returncode,code,done.stdout + done.stderr)
        return done.stdout.strip()

    def check_handoff(self, text):
        self.assertIn("禁止联网搜索",text)
        self.assertIn("按需对照工作流内的规范", text)
        self.assertIn("codex-native-c.md",text)
        card = (SCRIPTS.parent / "references" / "codex-native-c.md").read_text("utf-8-sig")
        self.assertIn("开工先通读手册全文一次",card)
        self.assertIn("同一会话续做或返修按需回查",card)
        self.assertIn("(koharu.md)",card)
        self.assertIn("首条任务附本岗规范的绝对路径", card)
        for guide in ("汉化要点.md", "voice.md"):
            self.assertIn(f"({guide})", card)
            self.assertTrue((SCRIPTS.parent / "references" / guide).is_file())
        self.assertTrue((SCRIPTS.parent / "references" / "koharu.md").is_file())
        self.assertIn("cast_visual.py",text)
        self.assertIn("选字页", text)
        self.assertIn("specimen.py", text)
        self.assertIn("--book", text)
        self.assertNotIn("工作台",text)
        self.assertNotIn(self.src.name,text)
        self.assertNotIn("cast.md",text)
        self.assertNotIn("dispatch",text)
        self.assertIn(str(self.work),text)
        self.assertIn("finish --version 1",text)

    def deliver(self):
        out = self.work / "交付/zh-cn"
        out.mkdir(parents=True)
        for i in (1,2,3):
            shutil.copyfile(self.src / f"{i}.jpg",out / f"{i:03}.jpg")
        package(out.parent,"見本",3)
        (self.work / "验收.txt").write_text("CHECKED",encoding="utf8")

    def test_thread_title_uses_role_and_work_name_only(self):
        expected={"READ":"人物整理","DESIGN":"日文制页","LOCALIZE":"汉化主编"}
        self.job.mkdir()
        for name in ("春日来信.zip","春日来信/1","春日来信/原稿","春日来信","春日来信.pdf"):
            (self.job/"source.txt").write_text(str(self.root/name),encoding="utf8")
            for phase,role in expected.items():
                self.assertEqual(flow.thread_title(self.job,dict(phase=phase)),role+" · 春日来信")
        (self.job/".desk-name").write_text("春日来信.pdf",encoding="utf8")
        self.assertEqual(flow.thread_title(self.job,dict(phase="LOCALIZE")),"汉化主编 · 春日来信")
        (self.job/".desk-name").write_text("春日来信\n修订版\u202e",encoding="utf8")
        self.assertEqual(flow.thread_title(self.job,dict(phase="READ")),"人物整理 · 春日来信 修订版")
        with self.assertRaisesRegex(flow.Fault,"NO_TASK"):
            flow.thread_title(self.job,dict(phase="REVIEW"))

    def test_chat_localize_stays_in_codex(self):
        flow.start(self.job,self.src,"localize",translate_cover=True,chat=True)  # Pre-existing single-editor book.
        self.assertEqual(self.cmd("declared","--version","0"),"LOCALIZE")
        text = self.cmd("ticket")
        self.assertEqual(self.cmd("title"),"汉化主编 · do not leak")
        self.check_handoff(text)
        self.assertIn("翻译封面，翻译拟声词",text)
        self.assertTrue(text.startswith("你可以帮我汉化这个本子吗？\n图包地址：原稿/"))
        (self.work / "开工说明.txt").write_text("ok",encoding="utf8")
        self.assertTrue(self.cmd("ticket","--chat").startswith("请接着上次的进度继续。"))
        with self.assertRaisesRegex(flow.Fault,"CHECK_C"):
            chat.finish(self.work,1)
        self.deliver()
        with self.assertRaisesRegex(flow.Fault,"OLD_VERSION"):
            chat.finish(self.work,2)
        done = subprocess.run([sys.executable,"-I","-B","-X","utf8",str(SCRIPTS / "cast_chat.py"),
                               "finish","--version","1"],cwd=self.work,capture_output=True)
        self.assertEqual((done.returncode,done.stdout.strip()),(0,b"DONE"),done.stderr)
        self.assertEqual(self.cmd("status"),"DONE localize v001")
        import json
        self.assertEqual(json.loads(self.cmd("status","--next"))["files"],{"汉化交付":str(self.work/"交付")})
        self.assertEqual(len(list((self.work/"原稿").iterdir())),3)

    def test_chief_accepts_in_one_command_only_after_validating_files(self):
        flow.start(self.job,self.src,"localize",chat=True)
        self.cmd("declared","--version","0")
        self.assertIn("finish --version 1 --checked", self.cmd("ticket"))
        self.deliver()
        stamp=self.work/"验收.txt"
        stamp.write_text("请核对",encoding="utf8")
        with self.assertRaisesRegex(flow.Fault,"CHECK_C"):
            chat.finish(self.work,1,checked=True)
        self.assertEqual(stamp.read_text("utf-8"),"请核对")
        stamp.unlink()
        with self.assertRaisesRegex(flow.Fault,"CHECK_C"):
            chat.finish(self.work,1)
        with self.assertRaisesRegex(flow.Fault,"OLD_VERSION"):
            chat.finish(self.work,2,checked=True)
        archive=next((self.work/"交付").glob("*.zip"))
        data=archive.read_bytes()
        archive.write_bytes(b"invalid")
        with self.assertRaises(flow.Fault):
            chat.finish(self.work,1,checked=True)
        self.assertFalse(stamp.exists())
        archive.write_bytes(data)
        done=subprocess.check_output([sys.executable,"-I","-B","-X","utf8",str(SCRIPTS/"cast_chat.py"),
                                      "finish","--version","1","--checked"],cwd=self.work)
        self.assertEqual(done.strip(),b"DONE")
        self.assertEqual(stamp.read_text("utf-8"),"CHECKED")

    def test_localized_book_is_pinned_to_the_handoff(self):
        flow.start(self.job, self.src, "localize", chat=True)
        flow.step(self.job, "declared", 0)
        self.deliver()
        root = self.work / "原稿"
        raw = root / "002.jpg"
        saved = raw.read_bytes()
        raw.write_bytes((root / "001.jpg").read_bytes())
        with self.assertRaisesRegex(flow.Fault, "SOURCE_CHANGED"):
            chat.finish(self.work, 1)
        raw.unlink()
        with self.assertRaisesRegex(flow.Fault, "SOURCE_CHANGED"):
            flow.step(self.job, "submit-c", 1)
        self.assertEqual(flow.load(self.job)["phase"], "LOCALIZE")
        raw.write_bytes(saved)
        (root / "desktop.ini").write_text("ignored",encoding="utf8")
        self.assertEqual(chat.finish(self.work, 1), "DONE")

    def test_missing_zip_can_be_built_after_signoff_but_not_replaced(self):
        flow.start(self.job, self.src, "localize", chat=True)
        flow.step(self.job, "declared", 0)
        self.deliver()
        entry = self.work / "交付"
        package_path = next(entry.glob("*.zip"))
        package_path.unlink()
        with self.assertRaises(flow.Fault) as missing:
            chat.finish(self.work, 1)
        self.assertIn("--title", chat.explain(missing.exception))
        bad = entry / "zh-cn/002.jpg"
        expected = bad.read_bytes()
        bad.unlink()
        with self.assertRaises(flow.Fault) as incomplete:
            chat.finish(self.work, 1, approved_title="見本")
        self.assertIn("002.jpg", chat.explain(incomplete.exception))
        self.assertFalse(package_path.exists())
        bad.write_bytes(expected)
        package_path.write_bytes(b"earlier package, preserve me")
        with self.assertRaisesRegex(flow.Fault, "BODY_EXPORT"):
            chat.finish(self.work, 1, approved_title="見本")
        self.assertEqual(package_path.read_bytes(), b"earlier package, preserve me")
        self.assertFalse(list(entry.glob("*.tmp")))
        package_path.unlink()
        self.assertEqual(chat.finish(self.work, 1, approved_title="見本"), "DONE")
        self.assertTrue(package_path.is_file())
        self.assertEqual(package(entry, "見本", 3, verify_only=True), (package_path,False))

    def test_direct_zip_mismatch_cannot_pass_raw_submit(self):
        flow.start(self.job, self.src, "localize", chat=True)
        flow.step(self.job, "declared", 0)
        self.deliver()
        folder = self.work / "交付/zh-cn"
        left, right = folder / "001.jpg", folder / "002.jpg"
        left.write_bytes(right.read_bytes())
        archive = next(folder.parent.glob("*.zip"))
        original = archive.read_bytes()
        with self.assertRaisesRegex(flow.Fault, "BODY_EXPORT"):
            flow.step(self.job, "submit-c", 1)
        result = subprocess.run([sys.executable,"-I","-B","-X","utf8",str(SCRIPTS / "cast_chat.py"),
                                 "finish","--version","1"],cwd=self.work,capture_output=True,encoding="utf8")
        self.assertEqual(result.returncode,2)
        self.assertIn("NEEDS_EDIT BODY_EXPORT",result.stdout)
        self.assertIn("001.jpg",result.stdout)
        self.assertEqual(original, archive.read_bytes())
        self.assertEqual(flow.load(self.job)["phase"],"LOCALIZE")

    def test_sound_default_and_option(self):
        for flags, wording in (((), "翻译拟声词"), (("--no-translate-sfx",), "保留拟声词")):
            with self.subTest(flags=flags):
                self.job=self.root / wording
                self.cmd("start","--source",str(self.src),"--mode","localize","--chat",*flags)
                self.assertEqual(self.cmd("declared","--version","0"),"SPLIT")
                self.cmd("submit-s1","--version","1")
                self.assertIn("保留封面，"+wording,self.cmd("ticket"))

    def test_existing_codex_job_gets_handoff_without_restarting(self):
        flow.start(self.job,self.src,"localize",translate_sfx=False)
        flow.step(self.job,"declared",0)
        before = (self.job / "status.json").read_bytes()
        text = self.cmd("ticket","--chat")
        self.check_handoff(text)
        self.assertIn("保留封面，保留拟声词",text)
        self.assertEqual(before,(self.job / "status.json").read_bytes())

    def test_direct_handoff_in_one_call_preserves_entry_and_choices(self):
        import json
        row=json.loads(self.cmd("start","--source",str(self.src),"--mode","localize","--next","--no-translate-sfx"))
        self.assertEqual((row["action"],row["phase"]),("create_thread","SPLIT"))
        self.assertNotIn("拟声词",row["prompt"])
        self.assertNotIn("按需对照工作流内的规范", row["prompt"])
        self.assertNotIn("do not leak",row["title"])
        self.assertFalse((self.job / "A").exists())
        self.assertEqual(row,json.loads(self.cmd("status","--next")))
        self.assertEqual(row["prompt"],self.cmd("ticket","--chat"))
        self.cmd("submit-s","--version","1")
        pair=json.loads(self.cmd("status","--next"))
        self.assertEqual(pair["action"],"create_threads")
        self.assertEqual([t["title"] for t in pair["tickets"]], ["汉化主编 · 对象一","汉化主编 · 对象二"])
        for ticket in pair["tickets"]:
            self.assertIn("保留封面，保留拟声词",ticket["prompt"])
            self.assertIn("按需对照工作流内的规范", ticket["prompt"])
            self.assertNotIn("do not leak",str(ticket))

    def test_combined_dispatch_keeps_author_approval_and_uses_real_version(self):
        import json
        self.job=self.root/"case 'space' [新书]"
        first=json.loads(self.cmd("start","--source",str(self.src),"--next"))
        self.assertEqual((first["action"],first["phase"],first["title"]),("create_thread","READ","人物整理 · 任务 "+self.job.name[:8]))
        self.assertIn("submit-a",first["prompt"])
        self.assertIn("case ''space''",first["prompt"])
        self.assertEqual(first["job"],str(self.job))
        self.assertTrue(first["status"].endswith(" status "+chat.ps_path(self.job)))
        self.assertNotIn("工作台",first["prompt"])
        self.assertNotIn("do not leak",first["prompt"])
        self.assertEqual(first,json.loads(self.cmd("status","--next")))
        self.assertFalse((self.job/"v001").exists())
        md="# 登场人物\n- 尺寸：1280x1780\n## P01 测试\n- 日文名：テスト\n- 简介：读书。\n- 依据：p.01\n"
        (self.job/"A"/flow.MD).write_text(md,encoding="utf8")
        self.assertEqual(self.cmd("submit-a","--version","0"),"REVIEW")
        review=json.loads(self.cmd("status","--next"))
        self.assertEqual(review["action"],"review")
        self.assertNotIn("prompt",review)
        self.assertEqual(review["file"],str(self.job/"A"/flow.MD))
        self.assertTrue(review["after_approval"].endswith(" approve "+chat.ps_path(self.job)+" --version 0 --next"))
        self.assertFalse((self.job/"v001").exists())
        second=json.loads(self.cmd("approve","--version","0","--next"))
        self.assertEqual((second["phase"],second["title"],second["version"]),("DESIGN","日文制页 · 任务 "+self.job.name[:8],1))
        self.assertIn("cast_pages.py",second["prompt"])
        self.assertIn("submit-b",second["prompt"])
        self.assertNotIn("テスト",second["prompt"])
        self.assertIn("--version 1",second["prompt"])
        self.assertEqual(self.cmd("approve","--version","0","--next",code=2),"BLOCKED OLD_VERSION")
        self.assertEqual(self.cmd("reopen","--version","1"),"REVIEW")
        self.assertIn("--version 1 --next",json.loads(self.cmd("status","--next"))["after_approval"])
        again=json.loads(self.cmd("approve","--version","1","--next"))
        self.assertIn("--version 2",again["prompt"])
        self.assertEqual(again["version"],2)

    def test_pdf_source_uses_locally_installed_reader(self):
        import json
        pdf=self.root/"雨天.pdf"
        Image.new("RGB",(120,175),"blue").save(pdf)
        first=json.loads(self.cmd("start","--source",str(pdf),"--next"))
        self.assertEqual(first["title"],"人物整理 · 任务 "+self.job.name[:8])
        self.assertEqual(len(list((self.job/"A/原稿").iterdir())),1)

    def test_md_and_japanese_flows_return_only_their_own_links(self):
        import json
        for mode in ("md","ja"):
            if mode=="ja" and not os.environ.get("CAST_RENDER"):
                continue
            self.job=self.root/("单独制作 "+mode)
            first=json.loads(self.cmd("start","--source",str(self.src),"--mode",mode,"--next"))
            self.assertEqual(first["phase"],"READ")
            draft=self.job/"A"/flow.MD
            draft.write_text("- 尺寸：1240×1754\n## P01 葵\n- 日文名：葵\n- 简介：花が好き。\n- 依据：p.01\n",encoding="utf8")
            self.cmd("submit-a","--version","0")
            if mode=="md":
                expected={"人物稿":str(draft)}
            else:
                import cast_pages as pages
                b=self.job/"v001/B"
                self.cmd("approve","--version","0","--next")
                from cast_relay import design_tool
                design_tool("layout",b)
                layout=json.loads((b/"layout.json").read_bytes())
                layout["notes"]=["登場人物は葵ひとり。"]
                flow.write(b/"layout.json",layout)
                pages.render(b)
                design_tool("album",b)
                self.assertEqual(self.cmd("submit-b","--version","1"),"DONE")
                expected={"日文附页":str(b/"pages"),"日文合刊":str(b.parent/"日文合刊")}
            done=json.loads(self.cmd("status","--next"))
            self.assertEqual(done["files"],expected)
            self.assertTrue(all(Path(p).exists() for p in expected.values()))
            self.assertNotIn("prompt",done)
            self.assertFalse((self.job/"v001"/"C").exists())

    def test_desk_ticket_unchanged(self):
        self.cmd("start","--source",str(self.src),"--mode","localize","--desk-tools")
        self.assertFalse(flow.load(self.job)["translate_sfx"])  # Older running desktop, unchecked.
        self.cmd("declared","--version","0")
        self.assertEqual(self.cmd("ticket"),flow.step(self.job,"ticket"))
        self.assertEqual(self.cmd("ticket","--chat",code=2),"BLOCKED OTHER_ENTRY")
        self.assertEqual(self.cmd("status","--next",code=2),"BLOCKED OTHER_ENTRY")
        self.assertEqual(self.cmd("status"),"LOCALIZE localize v001")

    @unittest.skipUnless(os.environ.get("CAST_RENDER"), "local Chrome + PyMuPDF")
    def test_full_chat_flow(self):
        import json
        flow.start(self.job,self.src,"full",chat=True)  # Old books keep their original acceptance contract.
        flow.step(self.job,"declared",0)
        first=json.loads(self.cmd("status","--next"))
        self.assertEqual(first["title"],"人物整理 · do not leak")
        self.assertIn("cast-a.md",first["prompt"])
        a = self.job / "A"
        md = "# 角色\n- 尺寸：1254x1771\n"
        for n in (1,2):
            name=f"P{n:02}"
            Image.new("RGB",(50,50),"green").save(a / f"avatars/{name}.jpg")
            md += (f"## {name} 役{n}\n![p.0{n}](avatars/{name}.jpg)\n- 日文名：人物{n}\n"
                   f"- 一句话：一言\n- 简介：小さな庭で花を育てる。\n- 依据：p.0{n}\n")
        (a / flow.MD).write_text(md+"## 关系\n- P01 <-> P02 | 幼なじみ\n",encoding="utf8")
        self.assertEqual(self.cmd("submit-a","--version","0"),"REVIEW")
        second=json.loads(self.cmd("approve","--version","0","--next"))
        self.assertEqual(second["title"],"日文制页 · do not leak")
        self.assertIn("cast-b.md",second["prompt"])
        b=self.job/"v001/B"
        layout=b/"layout.json"
        def render():
            return subprocess.run([sys.executable,"-B","-X","utf8",str(SCRIPTS/"cast_pages.py"),str(b)],
                                  cwd=b, capture_output=True, encoding="utf8")
        draft=json.loads(layout.read_bytes())
        bad=json.loads(layout.read_bytes())
        bad["people"][1]["captions"]=[]
        flow.write(layout,bad)
        broken=render()
        self.assertNotEqual(broken.returncode,0)
        self.assertIn("P02",broken.stderr)
        self.assertIn("CAPTIONS",broken.stderr)
        self.assertTrue(Path(broken.stderr.strip().splitlines()[-1]).is_file())
        self.assertEqual(self.cmd("status"),"DESIGN full v001")
        for k in ("lead","warning","notes"):
            draft.pop(k)
        draft["people"][1].pop("meta")
        layout.write_text(json.dumps(draft,ensure_ascii=False),encoding="utf8")
        before=layout.read_bytes()
        ok=render()
        self.assertEqual((ok.returncode,ok.stdout.strip()),(0,"PROOF_READY"),ok.stderr)
        self.assertEqual(layout.read_bytes(),before)
        self.assertEqual(self.cmd("submit-b","--version","1"),"LOCALIZE")
        third=json.loads(self.cmd("status","--next"))
        self.assertEqual(third["title"],"汉化主编 · do not leak")
        self.assertEqual([x["action"] for x in (first,second,third)],["create_thread"]*3)
        for handoff in (first,second,third):
            self.assertIn("原样使用 title 和 prompt",handoff["sender_note"])
            self.assertNotIn(handoff["sender_note"],handoff["prompt"])
            self.assertNotIn("仅供派工者",handoff["prompt"])
        self.assertEqual(third["prompt"],self.cmd("ticket","--chat"))
        self.assertTrue(third["prompt"].endswith("finish --version 1 --checked"))
        line=third["prompt"]
        self.assertIn("保留封面，翻译拟声词",line)
        self.check_handoff(line)
        self.assertIn("002.jpg、005.jpg",line)
        self.assertNotIn("cast_visual", first["prompt"])
        self.assertNotIn("cast_visual", second["prompt"])
        from cast_visual import body_page
        self.assertEqual([body_page(self.work, n).name for n in (1,2,3)], ["001.jpg","003.jpg","004.jpg"])
        (self.work / "验收.txt").write_text("CHECKED",encoding="utf8")
        (self.work / "交付").mkdir()
        with self.assertRaisesRegex(flow.Fault,"BODY_EXPORT"):
            chat.finish(self.work,1)
        self.assertEqual(len(list((self.work/"原稿").iterdir())),5)
        self.deliver()
        (self.work/"验收.txt").unlink()
        finished=subprocess.run([sys.executable,"-B","-X","utf8",str(SCRIPTS/"cast_chat.py"),
                                 "finish","--version","1","--checked"],cwd=self.work,capture_output=True,encoding="utf8")
        self.assertEqual((finished.returncode,finished.stdout.strip()),(0,"DONE"),finished.stderr)
        done=json.loads(self.cmd("status","--next"))
        self.assertEqual(done["action"],"done")
        self.assertEqual(done["files"],{"日文附页":str(b/"pages"),"日文合刊":str(b.parent/"日文合刊"),
                                        "汉化交付":str(self.work/"交付")})
        self.assertTrue(all(Path(p).is_dir() for p in done["files"].values()))
        self.assertEqual(len(list((self.work/"原稿").iterdir())),3)
        self.assertEqual(len(list((self.job/"v001/日文合刊").iterdir())),5)
        self.assertEqual(len(list(self.src.iterdir())),3)

if __name__ == "__main__":
    unittest.main()
