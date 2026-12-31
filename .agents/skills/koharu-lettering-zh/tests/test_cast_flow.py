"""仅用临时色块、虚构文案和空目录。无须启动智能体、打开书稿或联网。"""
import shutil
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import cast_flow as flow
import cast_pages as pages


class Run(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.book = self.base / "不应出现在派工票中的原稿"
        self.book.mkdir()
        for n in (1, 10, 2):
            Image.new("RGB", (100, 150), (n*15, 70, 5)).save(self.book / f"{n}.jpg")
        self.job = self.base / "J01"
        flow.start(self.job, self.book, "full")
        flow.step(self.job, "declared", 0)
        self.a = self.job / "A"
        self.b = self.job / "v001/B"
        self.c = self.job / "v001/C/临时/汉化工作区"
        self.md = self.a / flow.MD
        self.fill()

    def fill(self, n=2):
        content = "# 角色\n- 尺寸：1254x1771\n"
        for i in range(1, n+1):
            name = f"P{i:02}"
            file = f"avatars/{name}.jpg"
            Image.new("RGB", (50, 50), (50, i*25, 100)).save(self.a / file)
            content += (f"## {name} 役{i}\n![p.0{i}]({file})\n- 日文名：人物{i}\n- 一句话：一言\n"
                        f"- 简介：小さな庭で花を育てる。\n- 依据：p.0{i}\n- 作者补充：不应出现在状态\n")
        content += "## 关系\n"
        for i in range(2, n+1):
            content += f"- P01 <-> P{i:02} | 幼なじみ\n"
        self.md.write_text(content, encoding="utf8")

    def go(self, action, v=0):
        return flow.step(self.job, action, v)

    def review(self):
        self.assertEqual(self.go("submit-a"), "REVIEW")
        self.assertEqual(self.go("approve"), "DESIGN")

    def test_author_formatting_is_read_without_rewriting_the_draft(self):
        draft = ("# 人物\n* **尺寸**：1254×1771\n+ **人物介绍位置：** 第 2 页后\n"
                 "  - **关系图位置**: 第 3 页前\n##   P01 春\n* **日文名：** はる\n"
                 "• **简介**： 喜欢雨天。\n  -  **依据**：p.02\n"
                 "##  P02 夏\n- 日文名：なつ\n- 简介：喜欢晴天。\n- 依据：p.03\n"
                 "## 关系\n* P01 ↔ P02 ｜ 朋友\n")
        self.md.write_text(draft,encoding='utf-8-sig')
        before=self.md.read_bytes()
        self.review()
        data,_,_=flow.snapshot(self.b/"input")
        self.assertEqual(data['people']['P01']['简介'],'喜欢雨天。')
        self.assertEqual(data['anchors'],dict(people=2,relations=2))
        self.assertEqual(data['notice'],'')
        self.assertTrue(data['edges'][0]['mutual'])
        self.assertEqual(self.md.read_bytes(),before)
        self.assertEqual((self.b/"input"/flow.MD).read_bytes(),before)

    def test_missing_fields_only_exposes_codes(self):
        self.md.write_text(self.md.read_text(encoding="utf8").replace("日文名：人物2","日文名： ").replace("依据：p.01","依据："),encoding="utf8")
        with self.assertRaises(flow.Fault) as err:self.go("submit-a")
        self.assertEqual(err.exception.args,("PERSON_FIELDS","P01.source,P02.name"))
        cmd=[sys.executable,"-B",flow.__file__,"submit-a",str(self.job),"--version","0"]
        self.assertEqual(subprocess.run(cmd,capture_output=True).stdout.strip(),b"BLOCKED PERSON_FIELDS")
        self.assertEqual(subprocess.run(cmd+["--field-hints"],capture_output=True).stdout.strip(),b"BLOCKED PERSON_FIELDS P01.source,P02.name")
        self.assertEqual(flow.load(self.job)["phase"],"READ")

    def remove_portraits(self,*ids):
        raw=self.md.read_text(encoding="utf8")
        for i in ids:
            raw=raw.replace(f"![p.0{i}](avatars/P{i:02}.jpg)","")
        self.md.write_text(raw,encoding="utf8")

    def test_mixed_portraits_keep_people_and_relations(self):
        from cast_design import run
        from cast_trial import validate
        self.remove_portraits(2)
        self.review()
        data,files,_=flow.snapshot(self.b/"input")
        self.assertEqual(files,[flow.MD,"avatars/P01.jpg"])
        self.assertTrue((self.a/"avatars/P02.jpg").is_file())
        self.assertFalse((self.b/"input/avatars/P02.jpg").exists())
        spec=run(self.b,"brief")
        p2=spec["layout"]["people"][1]
        self.assertEqual(p2.pop("captions"),[])
        validate(spec,data)
        self.assertEqual(p2["captions"],[])
        p2["captions"]=["p.02"]
        with self.assertRaisesRegex(flow.Fault,"CAPTIONS"):validate(spec,data)
        html,n=pages.build(self.b,data,"ja")
        self.assertEqual(n,2)
        self.assertEqual(html.count("<img "),2)
        self.assertEqual(html.count('class="person text-only"'),1)
        self.assertIn('<div class="side"><h3>人物2</h3></div>',html)
        self.assertEqual(html.count('class="arrow both"'),1)

    def test_text_only_draft_approval_and_rewind(self):
        self.remove_portraits(1,2)
        shutil.rmtree(self.a/"avatars")
        draft=self.md.read_bytes()
        self.review()
        data,files,_=flow.snapshot(self.b/"input")
        self.assertEqual(files,[flow.MD])
        html,n=pages.build(self.b,data,"ja")
        self.assertEqual(n,2)
        self.assertNotIn("<img ",html)
        self.assertEqual(html.count('class="person text-only"'),2)
        self.assertIn("人物1</h3>",html)
        self.assertIn("人物2</h3>",html)
        self.assertEqual(self.boundary("to-READ"),"READ")
        self.assertEqual(draft,self.md.read_bytes())
        self.assertEqual(list((self.a/"avatars").iterdir()),[])

    def test_reference_checks_and_photo_limit(self):
        original=self.md.read_text(encoding="utf8")
        self.md.write_text(original.replace("P02.jpg","missing.jpg"),encoding="utf8")
        with self.assertRaises(flow.Fault) as error:self.go("submit-a")
        self.assertEqual(error.exception.args,("PORTRAIT_MISSING","P02.missing"))
        ref="![p.01](avatars/P01.jpg)\n"
        self.md.write_text(original.replace(ref,ref*3),encoding="utf8")
        with self.assertRaises(flow.Fault) as error:self.go("submit-a")
        self.assertEqual(error.exception.args,("PORTRAIT_COUNT","P01.excess"))
        self.md.write_text(original.replace(ref,ref*2),encoding="utf8")
        self.assertEqual(self.go("submit-a"),"REVIEW")

    @unittest.skipUnless(os.environ.get("CAST_RENDER"),"local browser")
    def test_text_only_proof_and_handoff(self):
        import cast_trial,cast_design
        self.remove_portraits(1,2)
        self.review()
        data,_,_=flow.snapshot(self.b/"input")
        spec=cast_design.run(self.b,"brief")
        for row in spec["layout"]["people"]:del row["captions"]
        result=cast_trial.attempt(self.b,data,self.b/"layout.json",json.dumps(spec))
        self.assertEqual(result["code"],"OK")
        self.assertEqual(len(cast_design.run(self.b,"proof")),2)
        self.assertEqual(self.go("submit-b",1),"LOCALIZE")
        self.assertEqual(len(list((self.c/"原稿").iterdir())),5)
        self.assertEqual(len(list((self.b.parent/"日文合刊").iterdir())),5)

    def test_neutral_task_has_no_notice_rules(self):
        ticket=self.go("ticket")
        guide=(flow.SKILL/"references/cast-a.md").read_text(encoding="utf8")
        template=(flow.SKILL/"assets/cast-template.md").read_text(encoding="utf8")
        self.assertEqual(ticket.splitlines()[0],"为这个漫画的人物简介和人物关系说明页做一个MD。")
        self.assertIn("禁止向用户索要图片",guide)
        self.assertIn("省略图片行",guide)
        self.assertNotIn("不带缺项提交",guide)
        self.assertIn("扉页位置",template)
        self.assertIn("图注只标来源页",guide)
        self.assertIn("卷首简介避开关键剧透",guide)
        for term in ("大学生","全員","18 岁","成人して","关系或动作","插页理由："):
            self.assertNotIn(term,ticket+guide+template)
        self.md.write_text(self.md.read_text(encoding="utf8").replace("一言","〔一句中性的身份或辨认特征〕"),encoding="utf8")
        with self.assertRaisesRegex(flow.Fault,"TEMPLATE"):self.go("submit-a")

    def test_optional_notice_conditions(self):
        def note(a,b,x="",y="",common="",dup=()):
            return flow.character_notice(common,{"P01":{"年龄":a,"身份":x},"P02":{"年龄":b,"身份":y}},dup)
        adult="※本作の登場人物は、全員がすでに成人しています。"
        student="※本作の登場人物は、いずれも大学生です。"
        both="※本作の登場人物は、いずれも大学生であり、すでに成人しています。"
        for a,b in [("",""),("19",""),("18岁","20"),("17","30"),("18+","19"),("20？","21"),("约20","21"),("18以上","20")]:
            self.assertEqual(note(a,b),"")
        for x in ["","学生","大学教师","不是大学生","大学生？","大学生（待核）","曾是大学生","大学生、已毕业"]:
            self.assertEqual(note("","",x,"大学生"),"")
        self.assertEqual(note("19","２０歳"),adult)
        self.assertEqual(note("21","二十岁","大学生","工作人员"),adult)
        self.assertEqual(note("18","20","大学生","大学生"),student)
        self.assertEqual(note("","","大学生","在读大学生"),student)
        self.assertEqual(note("19","22","大学生，本篇视角人物。","大学生"),both)
        self.assertEqual(note("19","22","大学生","大学生",dup={"年龄"}),student)
        self.assertEqual(note("","",common="## 作者补充\n全员均为大学生。"),student)
        self.assertEqual(note("","",common="- 全员年龄均大于18岁。\n- 全员均为大学生。"),both)
        self.assertEqual(note("","",common="角色年龄均大于十八岁，且全员均为大学生。"),both)
        self.assertEqual(note("","18",common="- 全员年龄大于18岁。"),"")
        self.assertEqual(note("","","店员","",common="全员均为大学生"),"")
        self.assertEqual(note("","",common="## 关系\n全员均为大学生\n- P01 -> P02 | 20岁"),"")
        self.assertEqual(note("","",common="例如：全员均为大学生。"),"")

    def test_approved_notice_or_skip(self):
        from cast_design import run
        from cast_insert import schedule
        text=self.md.read_text(encoding="utf8")
        self.md.write_text("- 扉页位置：第 99 页后\n"+text,encoding="utf8")
        self.review()
        brief=run(self.b,"brief")
        self.assertEqual(brief["notice"],"")
        self.assertNotIn("notice",brief["placement"])
        self.assertEqual(pages.build(self.b,flow.read_cast(self.b/"input")[0],"ja")[1],2)
        self.go("reopen",1)
        data="- 扉页位置：第 3 页前\n- 人物介绍位置：第 2 页后\n"+text.replace("一言","一言\n- 年龄：20\n- 身份：大学生")
        self.md.write_text(data.replace("第 3 页前","第 4 页前"),encoding="utf8")
        with self.assertRaisesRegex(flow.Fault,"INSERT_PLAN"):self.go("approve",1)
        self.md.write_text(data,encoding="utf8")
        self.go("approve",1)
        b=self.job/"v002/B"
        brief=run(b,"brief")
        self.assertIn("大学生であり",brief["notice"])
        self.assertEqual(brief["placement"]["notice"],2)
        data=flow.snapshot(b/"input")[0]
        html,n=pages.build(b,data,"ja")
        self.assertEqual(n,3)
        self.assertEqual(html.count('class="cast-notice"'),1)
        self.assertIn('<section class="cast-notice" lang="ja"><p>'+brief["notice"]+'</p></section>',html)
        self.assertEqual(html.count("<footer>"),2)
        order=pages.order(pages.plan(b,data,"ja")[1],data["anchors"])
        self.assertEqual(list(schedule(order,3)),[None,None,"001.jpg","002.jpg",None,"003.jpg"])

    @unittest.skipUnless(os.environ.get("CAST_RENDER"), "local browser")
    def test_notice_render_handoff_and_jump(self):
        from PIL import ImageOps
        self.fill(6)
        data="- 扉页位置：第 1 页前\n"+self.md.read_text(encoding="utf8").replace("一言","一言\n- 年龄：23\n- 身份：大学生")
        self.md.write_text(data,encoding="utf8")
        self.review()
        pages.render(self.b)
        notice=self.b/"pages/001.jpg"
        with Image.open(notice) as im:
            self.assertEqual(im.size,(1254,1771))
            x,y,r,b=ImageOps.invert(im.convert("L")).point(lambda v:255 if v>65 else 0).getbbox()
            self.assertTrue(30<x<90 and 1630<y<b<1740 and r<1200)
            self.assertLess(im.convert("L").getextrema()[0],20)
        self.assertEqual(self.go("submit-b",1),"LOCALIZE")
        self.assertEqual(len(flow.load(self.job)["handoff"]["inserted"]),3)
        self.assertEqual((self.c/"原稿/001.jpg").read_bytes(),notice.read_bytes())
        self.assertEqual(self.go("strip-c",1),"BODY_ONLY")
        self.assertEqual(len(list((self.c/"原稿").iterdir())),3)
        self.assertEqual(len(list((self.b.parent/"日文合刊").iterdir())),6)
        self.assertEqual(self.boundary("to-READ"),"READ")
        self.assertEqual(flow.load(self.job)["resume_phase"],"REVIEW")
        self.assertFalse(self.b.exists())
        self.assertEqual(self.md.read_text(encoding="utf8"),data)

    def test_jump_is_atomic_and_does_not_skip_forward(self):
        from cast_rollback import change
        initial=self.md.read_bytes()
        self.go("submit-a")
        self.md.write_bytes(initial+b"\nnew edits")
        self.go("approve")
        records=[self.job/f".desk-001-{phase}.jsonl" for phase in ("REVIEW","DESIGN")]
        for log in records:log.write_text("public",encoding="utf8")
        before=flow.load(self.job)
        with self.assertRaisesRegex(flow.Fault,"ORDER"):self.boundary("to-DONE")
        with self.assertRaisesRegex(flow.Fault,"ORDER"):self.boundary("to-DESIGN")
        with patch("cast_rollback.save",side_effect=lambda root,state: (_ for _ in ()).throw(OSError("commit")) if root==self.job else flow.save(root,state)):
            with self.assertRaisesRegex(OSError,"commit"):self.boundary("to-READ")
        self.assertEqual(flow.load(self.job),before)
        self.assertTrue(self.b.is_dir() and all(p.is_file() for p in records))
        self.assertEqual(self.md.read_bytes(),initial+b"\nnew edits")
        self.assertEqual(self.boundary("to-READ"),"READ")
        self.assertEqual(self.md.read_bytes(),initial)
        self.assertFalse(self.b.exists() or any(p.exists() for p in records))
        with self.assertRaisesRegex(flow.Fault,"OLD_VERSION"):change(self.job,"to-SCOPE","DESIGN",1,"")
        self.assertEqual(self.boundary("continue"),"REVIEW")
        self.go("approve",1)
        self.assertEqual(self.boundary("to-SCOPE"),"SCOPE")
        self.assertEqual(flow.load(self.job)["resume_phase"],"READ")
        self.assertFalse(self.md.exists())
        self.assertEqual(len(list((self.a/"原稿").iterdir())),3)

    def test_lean_template(self):
        template=(flow.SKILL/'assets/cast-template.md').read_text(encoding='utf-8-sig')
        self.assertEqual([x for x in template.splitlines() if x.endswith('：')],['- 年龄：','- 身份：']*2)
        self.md.write_text(self.md.read_text(encoding='utf8').replace('- 一句话：一言','- 年龄：\n- 身份：'),encoding='utf8')
        self.review()
        html,_=pages.build(self.b,flow.read_cast(self.a)[0],'ja')
        self.assertNotIn('年龄',html)
        self.assertNotIn('身份',html)

    def boundary(self,cmd='reset'):
        from cast_rollback import change
        s=flow.load(self.job)
        return change(self.job,cmd,s['phase'],s['version'],s.get('epoch',''))

    def test_rewind(self):
        old=self.md.read_bytes()
        self.go('submit-a')
        self.md.write_bytes(old+b'\nchanged')
        self.go('approve')
        self.assertEqual(self.boundary(),'REVIEW')
        self.assertFalse(self.b.exists())
        self.assertIn(b'changed',self.md.read_bytes())
        self.assertEqual(self.go('approve',1),'DESIGN')
        self.assertEqual(self.boundary(),'REVIEW')
        self.assertEqual(self.boundary(),'READ')
        self.assertEqual(self.md.read_bytes(),old)
        with self.assertRaisesRegex(flow.Fault,'NO_TASK'):self.go('ticket')
        self.assertEqual(self.boundary('continue'),'REVIEW')
        self.assertEqual(self.boundary(),'READ')
        self.assertEqual(self.boundary(),'SCOPE')
        self.assertFalse(self.md.exists())
        self.assertEqual(len(list((self.a/'原稿').iterdir())),3)
        self.assertEqual(self.boundary('continue'),'READ')
        self.fill()
        self.assertEqual(self.go('submit-a',2),'REVIEW')
        self.assertEqual(self.boundary(),'READ')

    def test_retained_preview(self):
        import cast_design
        self.review()
        out=cast_design.run(self.b,'hold')
        html=(self.b/'工作台校样'/out['file']).read_text(encoding='utf8')
        self.assertIn('REVIEW',html)
        self.assertIn('id="trial"',html)
        self.assertFalse((self.b/'pages').exists())

    def test_bad_submission(self):
        import cast_trial
        self.review()
        data=flow.read_cast(self.a)[0]
        file=self.b/'layout.json'
        before=file.read_bytes()
        for raw,code in [('<script>alert(0)</script>','JSON'),('{}','LANGUAGE')]:
            result=cast_trial.attempt(self.b,data,file,raw if code=='JSON' else '{"layout":{}}')
            self.assertEqual(result['code'],code)
            self.assertNotIn('<script>alert(0)',(self.b/'工作台校样'/result['file']).read_text(encoding='utf8'))
        obj=dict(placement=data['anchors'],layout=json.loads(before))
        obj['layout']['people'][1]['captions']=[]
        result=cast_trial.attempt(self.b,data,file,json.dumps(obj))
        self.assertIn('P02',result['message'])
        self.assertEqual(file.read_bytes(),before)

    def test_progress_note_before_layout_needs_no_model_retry(self):
        import cast_trial
        self.fill(3)
        self.review()
        data=flow.read_cast(self.a)[0]
        text=(self.b/'layout.json').read_text(encoding='utf8')
        block='```JSON\r\n'+text+'\r\n```'
        self.assertEqual(cast_trial.parse_layout('已调整图注。\n'+block,data),cast_trial.parse_layout(text,data))
        for lead in ['请问用哪个名字？\n','BLOCKED\n',block+'\n']:
            with self.assertRaises(json.JSONDecodeError):cast_trial.parse_layout(lead+block,data)

    @unittest.skipUnless(os.environ.get("CAST_RENDER"),"browser")
    def test_trial_and_rewind(self):
        import cast_trial
        self.fill(4)
        self.review()
        data=flow.read_cast(self.a)[0]
        file=self.b/'layout.json'
        before=file.read_bytes()
        obj=dict(placement=data['anchors'],layout=json.loads(before))
        obj['layout']['people'][0]['body']='長文'*560
        r=cast_trial.attempt(self.b,data,file,json.dumps(obj))
        self.assertEqual(r['code'],'OVERFLOW')
        self.assertIn('第 1 页第 1 行',r['message'])
        self.assertIn('P01',r['hint'])
        self.assertIn('body 1120 字',r['hint'])
        self.assertIn('id="trial"',(self.b/'工作台校样'/r['file']).read_text(encoding='utf8'))
        self.assertEqual(file.read_bytes(),before)
        pages.render(self.b)
        self.go('submit-b',1)
        self.go('strip-c',1)
        (self.c/'答复.txt').write_text('old')
        marker=self.b.parent/'.desk-await.json'
        marker.write_text('{}')
        self.assertEqual(self.boundary(),'DESIGN')
        self.assertFalse(marker.exists())
        self.assertEqual(list(self.c.iterdir()),[self.c/'原稿'])
        self.assertEqual(len(list((self.c/'原稿').iterdir())),5)
        self.assertEqual(self.boundary('continue'),'LOCALIZE')
        self.assertEqual(self.go('strip-c',1),'BODY_ONLY')

    def test_cli_mode_only_on_new_explicit_workbench_translation(self):
        for i,(mode,desk,native,expected) in enumerate([
                ("full",True,True,True),("localize",True,True,True),("md",True,True,False),
                ("ja",True,True,False),("full",True,False,False),("full",False,True,False)]):
            j=self.base/f"routing-{i}"
            flow.start(j,self.book,mode,desk_tools=desk,native_cli=native)
            self.assertEqual(bool(flow.load(j).get("native_cli")),expected)
        self.assertNotIn("native_cli",flow.load(self.job))

    def test_revision_uses_failed_row_not_json_format_or_other_pages(self):
        import cast_trial
        e=flow.Fault("OVERFLOW","2","1","article")
        e.row_kind="people"
        e.row_item=dict(id="P03",body="長文"*200,title="",name="甲",meta="",captions=["p.1"])
        before=cast_trial.repair_context(e,"{}")
        self.assertIn("P03",before["hint"])
        self.assertIn("body 400 字",before["hint"])
        self.assertEqual(before,cast_trial.repair_context(e,'{"other":{"title":"x"}}'))
        e.row_item["body"]="長文"*180
        self.assertNotEqual(before["revision"],cast_trial.repair_context(e,"{}")["revision"])
        e=flow.Fault("LAYOUT","bad")
        self.assertEqual(cast_trial.repair_context(e,'{"x": 1, "y": 2}'),
                         cast_trial.repair_context(e,'{"y":2,"x":1}'))

    def test_status_is_blind(self):
        with patch.object(flow, "snapshot", side_effect=AssertionError), patch.object(flow, "read_cast", side_effect=AssertionError):
            self.assertEqual(self.go("status"), "READ full v000")
            self.assertNotIn(str(self.book), self.go("ticket"))
        self.md.write_text("不应出现在状态", encoding="utf8")
        out = subprocess.run([sys.executable, str(Path(flow.__file__)), "submit-a", str(self.job),
                              "--version", "0"], capture_output=True)
        self.assertEqual(out.returncode, 2)
        self.assertEqual(out.stdout.strip(), b"BLOCKED SIZE")
        self.assertFalse(out.stderr)

    def test_order_and_user_edits(self):
        with self.assertRaisesRegex(flow.Fault, "ORDER"):
            self.go("approve")
        self.go("submit-a")
        with self.assertRaisesRegex(flow.Fault, "NO_TASK"):
            self.go("ticket")
        self.assertFalse(self.b.exists())
        original = self.md.read_text(encoding="utf8")
        self.md.write_text(original.replace("人物1", "新称谓"), encoding="utf8")
        (self.a / "内部.txt").write_text("私注", encoding="utf8")
        self.go("approve")
        self.assertIn("新称谓", (self.b / "input/人物.md").read_text(encoding="utf8"))
        self.assertFalse((self.b / "input/内部.txt").exists())
        self.assertFalse((self.b / "原稿路径.txt").exists())
        self.assertNotIn("新称谓", self.go("ticket"))
        self.assertNotIn(str(self.book), self.go("ticket"))
        self.assertFalse(self.c.exists())
        with self.assertRaisesRegex(flow.Fault, "ORDER"):
            self.go("submit-c", 1)
        with self.assertRaises(flow.Fault):
            self.go("submit-b", 1)
        self.assertFalse(self.c.exists())

    def test_invalid(self):
        raw = self.md.read_text(encoding="utf8")
        for src, dest in [("avatars/P01.jpg", "../secret.jpg"), ("avatars/P01.jpg","https://invalid/1.jpg"),
                          ("avatars/P01.jpg","avatars/none.jpg"), ("<-> P02", "-> P99"),
                          ("## P02", "## P01"), ("P01.jpg", "P01.jpg?x")]:
            with self.subTest(dest=dest), self.assertRaises(flow.Fault):
                self.md.write_text(raw.replace(src,dest), encoding="utf8")
                self.go("submit-a")
        self.assertEqual(self.go("status"), "READ full v000")

    def test_revision_and_lock(self):
        self.review()
        Image.new("RGB", (44,44), "red").save(self.a / "avatars/P01.jpg")
        flow.check_version(self.job, flow.load(self.job), self.b)
        self.assertNotEqual((self.a / "avatars/P01.jpg").read_bytes(),
                            (self.b / "input/avatars/P01.jpg").read_bytes())
        self.go("reopen", 1)
        self.go("approve", 1)
        self.assertTrue(self.b.exists() and (self.job / "v002/B").exists())
        with self.assertRaisesRegex(flow.Fault, "OLD_VERSION"):
            self.go("submit-b", 1)
        with flow.lock(self.job), self.assertRaisesRegex(flow.Fault, "BUSY"):
            self.go("reopen", 2)

    def test_sfx_option(self):
        self.assertTrue(flow.load(self.job)["translate_sfx"])
        off = self.base / "sfx-off"
        flow.start(off, self.book, "full", translate_sfx=False)
        self.assertFalse(flow.load(off)["translate_sfx"])
        for mode in ("md","ja","full","localize"):
            j=self.base/("sfx-"+mode)
            flow.start(j,self.book,mode,translate_sfx=True)
            state=flow.load(j)
            if mode in ("md","ja"):
                self.assertNotIn("translate_sfx",state)
            else:
                self.assertTrue(state["translate_sfx"])
                self.assertFalse(state["translate_cover"])
                flow.step(j,"declared",0)
                self.assertNotIn("translate_sfx",flow.step(j,"ticket"))
                self.assertTrue(flow.load(j)["translate_sfx"])

    def test_modes(self):
        direct = self.base / "direct"
        flow.start(direct, self.book, "localize")
        self.assertEqual(flow.step(direct, "status"), "SCOPE localize v000")
        with self.assertRaisesRegex(flow.Fault, "NO_TASK"):
            flow.step(direct, "ticket")
        self.assertFalse((direct / "v001").exists())
        flow.step(direct, "declared", 0)
        self.assertFalse((direct / "A").exists())
        self.assertEqual(flow.step(direct, "status"), "LOCALIZE localize v001")
        with self.assertRaises(flow.Fault):
            flow.step(direct, "submit-c", 1)
        self.assertEqual(flow.step(direct, "ticket"), "请帮我汉化这本漫画。")
        self.assertEqual(len(list((direct / "v001/C/临时/汉化工作区/原稿").iterdir())),3)
        (direct / "v001/C/临时/汉化工作区/交付").mkdir()
        (direct / "v001/C/临时/汉化工作区/交付/入口.txt").write_text("dummy", encoding="utf8")
        (direct / "v001/C/临时/汉化工作区/验收.txt").write_text("CHECKED", encoding="utf8")
        self.assertEqual(flow.step(direct, "submit-c", 1), "DONE")
        with self.assertRaises(flow.Fault):
            flow.start(self.book / "bad", self.book, "full")

    def test_start_only_requests_scope_confirmation(self):
        j = self.base / "new"
        out = subprocess.run([sys.executable, "-X", "utf8", str(Path(flow.__file__)), "start", str(j),
                              "--source", str(self.book)], capture_output=True, check=True)
        self.assertEqual(out.stdout.decode().strip(), "SCOPE")
        self.assertFalse((j / "A").exists())
        with self.assertRaisesRegex(flow.Fault, "ORDER"):
            flow.step(j, "approve", 0)
        flow.step(j, "declared", 0)
        self.assertNotIn(flow.QUESTION, flow.step(j, "ticket"))
        self.assertNotIn("能力边界", flow.step(j, "ticket"))
        self.assertIn("cast-a.md", flow.step(j, "ticket"))
        self.review()
        self.assertNotIn(flow.QUESTION, self.go("ticket"))
        self.assertIn("cast-b.md", self.go("ticket"))
        self.assertNotIn("能力边界", self.go("ticket"))
        with self.assertRaisesRegex(flow.Fault, "ORDER"):
            flow.step(j, "declared", 0)

    def test_staff_materials(self):
        public = [flow.SKILL / s for s in [
            "references/cast-a.md", "references/cast-b.md", "references/segments.md",
            "references/final-review.md", "assets/cast-template.md", "SKILL.md",
            "agents/openai.yaml", "scripts/segments.py"]]
        root_guide=flow.SKILL.parents[2] / "AGENTS.md"
        if root_guide.exists(): public.append(root_guide)
        for f in public:
            self.assertNotIn(flow.QUESTION, f.read_text(encoding="utf-8-sig"))
        self.assertNotIn(flow.QUESTION, (flow.SKILL / "references/cast.md").read_text(encoding="utf8"))

    def test_md_only(self):
        j = self.base / "draft"
        flow.start(j, self.book, "md")
        flow.step(j, "declared", 0)
        shutil.copytree(self.a, j / "A", dirs_exist_ok=True)
        self.assertEqual(flow.step(j, "submit-a", 0), "DONE")
        self.assertFalse((j / "v001").exists())

    def test_only_frozen_input_changes_affect_this_edition(self):
        self.review()
        with self.md.open("a", encoding="utf8") as f:
            f.write("\n## 作者补充\n新增资料\n")
        flow.check_version(self.job, flow.load(self.job), self.b)
        with (self.b / "input" / flow.MD).open("a", encoding="utf8") as f:
            f.write("\n## 作者补充\n修改了本版输入\n")
        with self.assertRaisesRegex(flow.Fault, "REVIEW_AGAIN"):
            self.go("submit-b", 1)
        self.assertFalse(self.c.exists())

    @unittest.skipUnless(os.environ.get("CAST_RENDER"), "local browser")
    def test_handoff_after_draft_edit_never_reopens_or_rerenders(self):
        import cast_trial, cast_design, cast_pages
        self.review()
        data,_,_=flow.snapshot(self.b/"input")
        spec=cast_design.run(self.b,"brief")
        self.assertEqual(cast_trial.attempt(self.b,data,self.b/"layout.json",json.dumps(spec))["code"],"OK")
        before={p.name:p.read_bytes() for p in (self.b/"pages").iterdir()}
        self.md.write_text("正在编辑，还没填完。",encoding="utf8")
        Image.new("RGB",(44,44),"red").save(self.a/"avatars/P01.jpg")
        text=self.go("handoff",1)
        self.assertIn("张附页和清单可用",text)
        self.assertNotIn("正在编辑",text)
        self.assertIn("已有附页",self.go("ticket",1))
        import cast_insert
        with patch.object(cast_insert,"clone",side_effect=OSError("copy interrupted")):
            with self.assertRaises(OSError):
                self.go("submit-b",1)
        album=self.b.parent/"日文合刊"
        original=next(album.iterdir())
        payload=original.read_bytes()
        original.write_bytes(b"unrelated changes")
        with self.assertRaisesRegex(flow.Fault,"BOOK_EXISTS"):
            self.go("submit-b",1)
        self.assertEqual(original.read_bytes(),b"unrelated changes")
        original.write_bytes(payload)
        prev=original.stat().st_mtime_ns
        with patch.object(cast_pages,"render",side_effect=AssertionError("rerendered")):
            self.assertEqual(self.go("submit-b",1),"LOCALIZE")
        self.assertEqual(prev,original.stat().st_mtime_ns)
        self.assertEqual(self.md.read_text(encoding="utf8"),"正在编辑，还没填完。")
        self.assertEqual(before,{p.name:p.read_bytes() for p in (self.b/"pages").iterdir()})
        self.assertTrue((self.c/"原稿").is_dir())
        self.assertFalse((self.job/"v002").exists())

    @unittest.skipUnless(os.environ.get("CAST_RENDER"), "local Chrome + PyMuPDF")
    def test_cli_ja(self):
        j = self.base / "日文任务"
        def cli(*args):
            return subprocess.check_output([sys.executable, "-B", "-X", "utf8", *args]).decode("utf8").strip()
        def job(action, version=0):
            return cli(flow.__file__, action, j, "--version", str(version))
        self.assertEqual(cli(flow.__file__, "start", j, "--mode", "ja", "--source", self.book), "SCOPE")
        self.assertEqual(job("declared"), "READ")
        self.fill(1)
        shutil.copytree(self.a, j / "A", dirs_exist_ok=True)
        self.assertEqual(job("submit-a"), "REVIEW")
        self.assertEqual(job("approve"), "DESIGN")
        target = j / "v001/B"
        draft = target / "layout.json"
        data = json.loads(draft.read_text(encoding="utf8"))
        data["notes"] = ["関係は不明。"]
        flow.write(draft, data)
        self.assertEqual(cli(pages.__file__, target), "PROOF_READY")
        self.assertEqual(job("submit-b", 1), "DONE")
        self.assertFalse((j / "v001/C").exists())

    def test_no_strip_direct(self):
        direct = self.base / "direct"
        flow.start(direct, self.book, "localize")
        flow.step(direct, "declared", 0)
        with self.assertRaisesRegex(flow.Fault, "ORDER"):
            flow.step(direct, "strip-c", 1)
        self.assertNotIn("strip-c", flow.step(direct, "ticket"))
        self.assertEqual(len(list(self.book.iterdir())), 3)

    def test_publication_retry(self):
        from cast_insert import publish
        error = PermissionError()
        error.winerror = 32
        with patch.object(Path, "rename", side_effect=[error, None]) as rename:
            publish(self.base / "tmp", self.base / "target")
            self.assertEqual(rename.call_count, 2)
        with self.assertRaisesRegex(flow.Fault, "BOOK_EXISTS"):
            publish(self.base / "tmp", self.book)

    def test_archives_and_pdf(self):
        from zipfile import ZipFile
        from cast_insert import originals
        from io import BytesIO
        archive = self.base / "book.cbz"
        with ZipFile(archive, "w") as z:
            for n in [10, 1, 2]:
                z.write(self.book / f"{n}.jpg", f"part/{n}.jpg")
            z.writestr("../escape.jpg", b"ignore")
        self.assertEqual(list(originals(archive, 800)), [(self.book / f"{n}.jpg").read_bytes() for n in [1, 2, 10]])
        with Image.open(self.book / "1.jpg") as image:
            image.save(self.base / "a.pdf")
        with Image.open(BytesIO(next(originals(self.base / "a.pdf", 800)))) as rendered:
            self.assertEqual(rendered.width, 800)

    def test_author_positions(self):
        from cast_insert import schedule
        with self.assertRaisesRegex(flow.Fault,"INSERT_PLAN"):
            flow.anchors("- 人物介绍位置：第 4 页前",3)
        pos=flow.anchors("- 人物介绍位置：第 3 页前\n- 关系图位置：第 1 页后")
        self.assertEqual(list(schedule(dict(people=["P"],relations=["R"],anchors=pos),3)),[None,"R",None,"P",None])
        self.md.write_text("- 人物介绍位置：第 4 页后\n"+self.md.read_text(encoding="utf8"),encoding="utf8")
        self.go("submit-a")
        with self.assertRaisesRegex(flow.Fault,"INSERT_PLAN"):
            self.go("approve")

    def test_many(self):
        self.fill(7)
        self.review()
        data, _, _ = flow.snapshot(self.b / "input")
        html, n = pages.build(self.b, data, "ja")
        self.assertEqual(n, 4)
        self.assertEqual(pages.order(pages.plan(self.b, data, "ja")[1]),
                         dict(people=["001.jpg","002.jpg"], relations=["003.jpg","004.jpg"],anchors={"people":1,"relations":"end"}))
        self.assertNotIn("不应出现在状态", html)
        self.assertNotIn("file://", html)

    @unittest.skipUnless(os.environ.get("CAST_RENDER"), "local Chrome + PyMuPDF")
    def test_render_full(self):
        self.fill(4)
        self.review()
        pages.render(self.b)
        extra = self.b / "pages/私注.txt"
        extra.write_text("私注", encoding="utf8")
        with self.assertRaisesRegex(flow.Fault, "EXTRA_FILES"):
            self.go("submit-b", 1)
        extra.unlink()
        self.assertEqual(self.go("submit-b", 1), "LOCALIZE")
        self.assertEqual(list(self.c.iterdir()), [self.c / "原稿"])
        self.assertEqual(self.go("ticket"), "帮我把这本漫画汉化一下。")
        self.assertEqual(len(list((self.c / "原稿").iterdir())), 5)
        album = self.b.parent / "日文合刊"
        self.assertEqual(len(list(album.iterdir())), 5)
        for n, page in enumerate([self.book / "1.jpg", self.b / "pages/001.jpg", self.book / "2.jpg",
                                  self.book / "10.jpg", self.b / "pages/002.jpg"], 1):
            self.assertEqual((album / f"{n:03}.jpg").read_bytes(), page.read_bytes())
            self.assertEqual((self.c / "原稿" / f"{n:03}.jpg").read_bytes(), page.read_bytes())
        self.assertFalse((self.c / "layout.json").exists())
        self.assertFalse((self.c / "pages").exists())
        with self.assertRaisesRegex(flow.Fault, "INSERT_REMAINS"):
            self.go("submit-c", 1)
        tamper = self.c / "原稿/002.jpg"
        initial = tamper.read_bytes()
        tamper.write_bytes(b"unexpected")
        with self.assertRaisesRegex(flow.Fault, "INSERT_CHANGED"):
            self.go("strip-c", 1)
        self.assertEqual(tamper.read_bytes(), b"unexpected")
        tamper.write_bytes(initial)
        self.assertEqual(self.go("strip-c", 1), "BODY_ONLY")
        self.assertEqual(self.go("strip-c", 1), "BODY_ONLY")
        self.assertFalse((self.c / "日文版").exists())
        self.assertTrue((album / "002.jpg").is_file())
        self.assertEqual([p.read_bytes() for p in sorted((self.c / "原稿").iterdir())],
                         [(self.book / f"{i}.jpg").read_bytes() for i in (1,2,10)])
        self.assertEqual(self.go("ticket"), "帮我把这本漫画汉化一下。")
        (self.c / "交付").mkdir()
        (self.c / "交付/入口.txt").write_text("done", encoding="utf8")
        (self.c / "验收.txt").write_text("CHECKED", encoding="utf8")
        with self.assertRaisesRegex(flow.Fault, "BODY_EXPORT"):
            self.go("submit-c", 1)
        from package_book import package
        folder = self.c / "交付/zh-cn"
        folder.mkdir()
        for i, n in enumerate((1, 2, 10), 1):
            shutil.copyfile(self.book / f"{n}.jpg", folder / f"{i:03}.jpg")
        package(self.c / "交付", "テスト", 3)
        shutil.copyfile(album / "002.jpg", folder / "002.jpg")
        with self.assertRaisesRegex(flow.Fault, "INSERT_REMAINS"):
            self.go("submit-c", 1)
        shutil.copyfile(self.book / "2.jpg", folder / "002.jpg")
        self.assertEqual(self.go("submit-c", 1), "DONE")
        self.assertEqual(self.go("reopen", 1), "REVIEW")
        self.assertEqual(self.go("approve", 1), "DESIGN")
        self.assertNotIn("stripped", flow.load(self.job))
        if os.environ.get("CAST_PROOF"):
            for p in ["001.jpg", "002.jpg"]:
                shutil.copyfile(self.b / "pages" / p, Path(os.environ["CAST_PROOF"]) / p)

    @unittest.skipUnless(os.environ.get("CAST_RENDER"), "local Chrome + PyMuPDF")
    def test_overflow(self):
        self.fill(4)
        self.review()
        draft = self.b / "layout.json"
        loc = json.loads(draft.read_text(encoding="utf8"))
        loc["people"][0]["body"] = "長文" * 117
        flow.write(draft, loc)
        loc["people"][1]["body"]="長文"*148
        loc["people"][1]["captions"]=["原稿第 20 頁・とても長いキャプションが二行以上に折り返される例"]
        flow.write(draft,loc)
        limits=pages.render(self.b)
        self.assertLess(limits["people"],4)
        self.assertEqual(self.go("submit-b",1),"LOCALIZE")
        self.assertGreater(len(list((self.c/"原稿").iterdir())),5)
        self.assertEqual(self.go("strip-c",1),"BODY_ONLY")
        self.assertEqual(len(list((self.c/"原稿").iterdir())),3)


if __name__ == "__main__":
    unittest.main()
