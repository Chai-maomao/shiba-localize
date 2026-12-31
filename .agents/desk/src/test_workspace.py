"""Synthetic-only tests for the isolated workspace helpers."""
from pathlib import Path
import json,tempfile,sys,os,shutil,unittest
from PIL import Image
if __name__=="__main__":sys.path.insert(0,str(Path(sys.argv[1])/"koharu-lettering-zh"/"scripts"))
import workspace_tools as wt
import desk_review as review
import desk_geometry as geometry

class Test(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        self.w=self.base/"临时"/"汉化工作区"
        self.a=self.base/"A"
        self.f="原稿/001.jpg"
        for root in self.a,self.w:
            (root/"原稿").mkdir(parents=True)
            (root/"avatars").mkdir()
            for i in (1,2):Image.new("RGB",(192,224),"white").save(root/f"原稿/{i:03}.jpg")
        self.main=wt.Workspace(self.w,"汉化")
        self.main.init()
    def test_api_model_orders_and_binder(self):
        import cast_flow as flow,zipfile
        from desk_parts import WORK
        job=self.base/"api-test"
        flow.start(job,self.a/"原稿","localize",desk_tools=True,split_editors=True)
        self.assertEqual(flow.step(job,"declared",0),"SPLIT")
        root=job/"v001"
        split=wt.Workspace(root/"S","分段")
        self.assertTrue(split.use("view","原稿/001.jpg",'{"also":["002.jpg"]}').startswith("data:image"))
        split.use("arrange","",json.dumps({"对象一":["原稿/002.jpg"],"对象二":["原稿/001.jpg"]}))
        self.assertEqual(flow.step(job,"submit-s",1),"LOCALIZE")
        for i,part in enumerate(("对象一","对象二"),1):
            home=root/part/WORK
            chief=wt.Workspace(home,"汉化")
            chief.init()
            self.assertFalse(chief.allowed("合稿清单.txt"))
            self.assertEqual(len(list((home/"原稿").glob("*.jpg"))),1)
            (home/"交付/zh-cn").mkdir(parents=True)
            Image.new("RGB",(192,224),(i*50,3,8)).save(home/"交付/zh-cn/001.jpg")
            flow.step(job,"submit-c"+str(i),1)
        self.assertEqual(flow.load(job)["phase"],"MERGE")
        binder=wt.Workspace(root/"收尾","收尾")
        self.assertIn("001.jpg\t对象二",binder.use("read","合稿清单.txt",""))
        self.assertTrue(binder.use("read","原文件名.txt",""))
        self.assertIn("对象一/001.jpg",binder.use("list","对象一",""))
        self.assertTrue(binder.use("view","对象二/001.jpg","").startswith("data:image"))
        self.assertFalse((root/WORK).exists())
        binder.use("bind","",json.dumps(dict(title="試験",pages=["对象二/001.jpg","对象一/001.jpg"])))
        out=root/WORK/"交付"
        with zipfile.ZipFile(next(out.glob("*.zip"))) as z:
            self.assertEqual(z.read("zh-cn/000.jpg"),(root/"对象二"/WORK/"交付/zh-cn/001.jpg").read_bytes())
        self.assertEqual(flow.step(job,"submit-m",1),"DONE")

    def test_api_full_uses_only_local_inserts(self):
        import cast_flow as flow
        from desk_parts import WORK
        job=self.base/"api-full"
        flow.start(job,self.a/"原稿","full",desk_tools=True,split_editors=True)
        flow.step(job,"declared",0)
        root=job/"v001"
        pages=root/"B/pages"
        pages.mkdir(parents=True)
        Image.new("RGB",(192,224),"red").save(pages/"001.jpg")
        placement={"people":["001.jpg"],"relations":[],"anchors":{"people":1,"relations":"end"}}
        (pages/"manifest.json").write_text(json.dumps(dict(placement=placement)))
        flow.save(job,dict(flow.load(job),phase="DESIGN",version=1))
        self.assertEqual(flow.step(job,"submit-b",1),"SPLIT")
        split=wt.Workspace(root/"S","分段")
        split.use("arrange","",json.dumps({"对象二":["原稿/001.jpg","附页/001.jpg","原稿/002.jpg"]}))
        self.assertEqual(flow.step(job,"submit-s",1),"LOCALIZE")
        self.assertEqual(flow.load(job)["active_part"],"对象二")
        self.assertFalse((root/"对象一").exists())
        home=root/"对象二"/WORK
        chief=wt.Workspace(home,"汉化")
        chief.init()
        self.assertIn("S001",chief.use("sheets","",""))
        self.assertNotIn("原稿/002.jpg",chief.use("pages","",""))
        self.assertIn("原稿/002.jpg",chief.use("reading","",""))
        self.assertEqual(len(list((root/"日文合刊").glob("*.jpg"))),3)
        for n in ("001","002"):
            chief.out(f"交付/zh-cn/{n}.jpg",(home/"原稿/001.jpg").read_bytes())
        self.assertEqual(flow.step(job,"submit-c2",1),"MERGE")
        binder=wt.Workspace(root/"收尾","收尾")
        binder.use("bind","",json.dumps(dict(title="全編",pages=["对象二/001.jpg","对象二/002.jpg"])))
        self.assertFalse((home/"原稿/002.jpg").exists())
        self.assertTrue((root/"日文合刊/002.jpg").is_file())
        self.assertTrue((root/"收尾/归档/对象二/002.jpg").is_file())
        self.assertEqual(flow.step(job,"submit-m",1),"DONE")
        import cast_rollback
        self.assertEqual(cast_rollback.change(job,"to-SPLIT","DONE",1,""),"SPLIT")
        state=flow.load(job)
        self.assertEqual(cast_rollback.change(job,"continue","SPLIT",1,state["epoch"]),"LOCALIZE")
        self.assertTrue((home/"原稿/002.jpg").is_file())
        self.assertEqual(flow.load(job)["active_part"],"对象二")
        self.assertFalse((home/"交付").exists())
        self.assertFalse((root/WORK/"交付").exists())

    def setup_study(self, tagged=True, direct=False):
        import cast_flow as flow
        import hashlib
        root=self.base/"v001"/"C"/"临时"/"汉化工作区"
        source=root/"原稿"
        source.mkdir(parents=True)
        names=[f"{n:03}.jpg" for n in range(1,5)]
        for n,key in enumerate(names):
            Image.new("RGB",(300,320),(250,240-20*n,230)).save(source/key)
        data=dict(version=1,phase="LOCALIZE",workspace=True,mode="localize" if direct else "full",body_count=4 if direct else 2)
        if not direct:
            inserts=[names[1],names[-1]]
            data.update(insert=True,handoff=dict(album=flow.digest(source,names),inserted=inserts),
                       insert_hashes=[hashlib.sha256((source/k).read_bytes()).hexdigest() for k in inserts])
        if tagged:
            data["desk_tools"]=True
            if not direct:data["study_sheets"]=True
        flow.save(self.base,data)
        w=self.main=wt.Workspace(root,"汉化")
        w.init()
        self.w=root
        return w,data
    def test_legacy_tools_unchanged(self):
        w,_=self.setup_study(False)
        self.assertFalse(w.study)
        for op in ("measure","letter"):
            with self.assertRaisesRegex(wt.Denied,"交给嵌字岗"):w.use(op,self.f,'{"page":1,"erase":[],"layers":[]}')
        for op in ("sheets","sheet_text","sheet_letter","sheet_context","sheet_scope"):
            with self.assertRaises(review.ReviewError):w.use(op,"","")
        self.assertNotIn("sheet_letter",w.use("read","流程/工具.md",""))
        self.assertFalse((w.root/wt.proof_guard.CAPS).exists())
        w.use("view",self.f,'{"also":["002.jpg","003.jpg","004.jpg"]}')
        self.assertEqual(len(w.use("pages","","").splitlines()),2)
        self.assertEqual(w.use("keep",self.f,'{"page":1}'),"交付/zh-cn/001.jpg")
    def test_direct_has_no_sheets(self):
        w,s=self.setup_study(direct=True)
        self.assertFalse(w.study)
        self.assertNotIn("study_sheets",s)
        w.use("view",self.f,'{"also":["002.jpg","003.jpg","004.jpg"]}')
        self.assertEqual(len(w.use("pages","","").splitlines()),4)
        self.assertEqual(w.use("keep",self.f,'{"page":1}'),"交付/zh-cn/001.jpg")
    def test_review_feedback_keeps_evidence_without_timestamp_churn(self):
        def failure():
            with self.assertRaises(review.ReviewError) as ctx:
                self.main.use("review_finish","","")
            self.assertEqual(ctx.exception.code,"REVIEW_PENDING")
            return str(ctx.exception),ctx.exception.revision
        text,zero=failure()
        self.assertIn("交付/zh-cn/001.jpg",text)
        self.main.use("keep",self.f,'{"page":1}')
        text,first=failure()
        self.assertNotEqual(first,zero)
        (self.w/"交付/zh-cn/001.jpg").touch()
        self.assertEqual(failure(),(text,first))
        self.assertNotIn("交付/zh-cn/001.jpg",text)
    def test_native_book_loads_role_notes_without_dispatch(self):
        w,_=self.setup_study()
        w.native_scope()
        w.init()
        manual=w.use("read","流程/SKILL.md","")
        self.assertIn("followup_task",manual)
        self.assertIn("wait_agent",manual)
        self.assertIn("不等待或轮询",manual)
        self.assertIn("image(await tools.workspace",w.use("read","流程/references/独立校对.md",""))
        self.assertIn("左,上,宽,高",w.use("read","流程/选字入口.md",""))
        self.assertNotIn("附页只作参考",manual)
        for key in ("SKILL","初译入口","选字入口","嵌字入口","工具","资料附页","references/独立校对"):
            note=w.use("read","流程/"+key+".md","")
            self.assertNotIn("dispatch",note,key)
            self.assertIn("禁止联网搜索",note,key)
            self.assertNotRegex(note,r"离线处理|不得尝试联网|不使用网络",key)
        self.assertIn("sheet_letter",w.use("read","流程/资料附页.md",""))
        self.assertIn("reuse",w.use("read","流程/选字入口.md",""))
        self.assertNotIn("sourceAngle",w.use("read","流程/选字入口.md",""))
        self.assertNotIn("未读",w.use("reading","",""))
        w.use("write","主编进度.md","已读前两页")
        self.assertEqual(w.use("read","主编进度.md",""),"已读前两页")
        self.assertFalse(w.allowed("AGENTS.md",True))
        self.assertFalse(w.allowed("原稿/注释.md",True))
        self.assertIn("S001",w.use("sheets","",""))
        with self.assertRaises(review.ReviewError) as pending:w.use("review_finish","","")
        self.assertEqual(pending.exception.code,"SHEET_PENDING")
        self.assertNotIn("dispatch",str(pending.exception))
        self.assertIn("sheet_letter",str(pending.exception))
        legacy=wt.Workspace(self.w,"汉化")
        self.assertIn("S001",legacy.use("sheets","",""))
        with self.assertRaisesRegex(review.ReviewError,"通读"):legacy.use("keep",self.f,'{"page":1}')
        child=wt.Workspace(self.w,"嵌字",[],"e"*32)
        child.native_scope()
        self.assertIn("原稿/001.jpg",child.use("list","原稿",""))
        self.assertIn("measure",child.use("read","流程/嵌字入口.md",""))
        self.assertIn("开工先通读",manual)
        for name in ("选字入口","嵌字入口","资料附页"):
            card=child.use("read",f"流程/{name}.md","")
            self.assertIn("开工先通读 流程/references/清底与嵌字.md",card)
            self.assertIn("同一会话续做或返修按需回查",card)
        for name in ("初译入口","references/独立校对"):
            self.assertNotIn("嵌字专家首次接手",w.use("read",f"流程/{name}.md",""))
        handbook="流程/references/清底与嵌字.md"
        self.assertEqual(child.use("read",handbook,""),(self.w/handbook).read_text(encoding="utf-8-sig"))
        self.assertFalse(child.allowed("原稿/001.jpg",True))
    def test_native_dialogue_cache_and_fallback(self):
        import koharu_dialogue as kd
        from unittest.mock import patch
        w,_=self.setup_study(direct=True)
        with self.assertRaises(wt.Denied):w.use("dialogue","","[1]")
        w.native_scope()
        w.init()
        t=wt.Workspace(self.w,"初译",[],"a"*32)
        l=wt.Workspace(self.w,"嵌字",[],"b"*32)
        for agent in (t,l):agent.native_scope()
        hints=[dict(box=[10,20,44,70],flow="V",text="おはよう",paper=True)]
        with patch.object(kd,"Engine") as fake:
            fake.return_value.run.return_value=hints
            self.assertIn("おはよう",t.use("dialogue","","[1,1]"))
            out=l.use("dialogue","",'{"pages":[1],"boxes":true}')
            self.assertIn("复用 1 页",out)
            self.assertIn("[10,20,44,70] V paper",out)
            self.assertNotIn("おはよう",out)
            self.assertEqual(kd.interiors_for(l,self.f,1),{(10,20,44,70)})
            fake.assert_called_once()
            Image.new("RGB",(300,320),"gray").save(self.w/self.f)
            self.assertFalse(kd.interiors_for(l,self.f,1))
            fake.side_effect=FileNotFoundError()
            self.assertIn("原生看图",w.use("dialogue","","[1]"))
            fake.side_effect=None
            fake.return_value.run.return_value=[]
            self.assertIn("未定位",w.use("dialogue","","[1]"))
            self.assertIn("复用 1 页",w.use("dialogue","","[1]"))
            w.use("keep",self.f,'{"page":1}')
            self.assertIn("保留页",w.use("dialogue","","[1]"))
        for data in ("[]","[true]","[5]",'{"pages":[1],"path":"x"}'):
            with self.assertRaises(review.ReviewError):w.use("dialogue","",data)
        lab=wt.Workspace(self.w,"版面校对",[],"c"*32)
        lab.native_scope()
        with self.assertRaises(wt.Denied):lab.use("dialogue","","[1]")
    def test_dialogue_only_mask_neighbours_in_ocr(self):
        import koharu_dialogue as kd
        import numpy as np
        def det(kind,x,y,w,h):
            return dict(box=[x,y,w,h],kind=kind,score=.98,mask=np.ones((h,w),bool))
        im=Image.new("RGB",(200,220),(229,222,240))
        im.paste((0,0,0),(46,22,56,98))
        im.paste((0,0,0),(59,22,64,98))
        a=det("text",44,20,14,80)
        b=det("bubble",20,6,110,120)
        self.assertFalse(kd.candidates(im,[a])[0])
        self.assertFalse(kd.candidates(im,[a,b,det("sfx",44,50,60,60)])[0])
        rows,crops=kd.candidates(im,[a,b,det("text",59,20,14,80)])
        self.assertEqual(len(rows),2)
        self.assertFalse(rows[0]["paper"])
        self.assertEqual(crops[0].getpixel((18,7)),(229,222,240))
        self.assertEqual(crops[0].getpixel((5,7)),(0,0,0))
        self.assertEqual(im.getpixel((59,24)),(0,0,0))
        im.paste((229,222,240),(59,22,64,98))
        rows,_=kd.candidates(im,[a,b])
        self.assertTrue(rows[0]["paper"])
        b["mask"][18,23]=False
        self.assertFalse(kd.candidates(im,[a,b])[0][0]["paper"])
    def test_dialogue_paper_requires_measured_interior_and_preserves_locks(self):
        import local_letter as ll,repair_masks as rm
        box=[40,30,36,110]
        im=Image.new("RGB",(320,320),(201,211,221))
        im.paste((0,0,0),(50,44,62,120))
        lock=Image.new("L",im.size)
        def plan(confirmed=True,mode="paper",boxes=None):
            terms=boxes or [box]
            return rm.Plan(im,[dict(box=b,mode=mode) for b in terms],dict(erase=terms),lock,[],
                           interiors={tuple(box)} if confirmed else ())
        p=plan()
        self.assertEqual(len(p.flats),1)
        self.assertFalse(list(p.pieces()))
        cleaned=ll.inpaint(im,p.write,plan=p)
        self.assertEqual(cleaned.getpixel((52,80)),(201,211,221))
        self.assertEqual(im.getpixel((52,80)),(0,0,0))
        self.assertNotEqual(p.marks(),plan(mode="box").marks())
        self.assertFalse(plan(False).flats)
        self.assertTrue(list(plan(False).pieces()))
        self.assertFalse(plan(boxes=[box,[77,30,20,25]]).flats)
        lock.putpixel((54,66),255)
        self.assertFalse(plan().flats)
        self.assertEqual(plan().write.getpixel((54,66)),0)
        lock.putpixel((54,66),0)
        im.putpixel((39,64),(255,255,255))
        self.assertFalse(plan().flats)
        self.assertIn("LaMa",plan().summary())
    def test_native_book_end_to_end(self):
        from uuid import uuid4
        import cast_insert
        w,state=self.setup_study()
        w.native_scope()
        w.init()
        def teammate(role):
            agent=wt.Workspace(self.w,role,[],uuid4().hex)
            agent.native_scope()
            return agent
        self.assertEqual(w.use("pages","","").splitlines(),["001 原稿/001.jpg","002 原稿/003.jpg"])
        for tag in ("S001","S002"):
            w.use("sheet_text",tag,'{"blocks":["测试"],"terms":"明＝店长"}')
        operator=teammate("嵌字")
        for tag in ("S001","S002"):
            self.assertTrue(operator.use("sheet_letter",tag,'{"boxes":[[10,10,240,60]]}').startswith("data:image/jpeg"))
        self.assertEqual(w.use("sheets","","").count("已嵌字"),2)
        # A native edit outside the adapter must be visible in a continuing child.
        (self.w/"译稿").mkdir(exist_ok=True)
        (self.w/"译稿/定稿.md").write_text("欢迎光临",encoding="utf8")
        self.assertEqual(operator.use("read","译稿/定稿.md",""),"欢迎光临")
        data=dict(page=1,erase=[],layers=[dict(text="欢迎光临",box=[80,50,90,220],font="黑体",group="对白",size=32)])
        del data["page"]
        operator.use("letter",self.f,json.dumps(data))
        with self.assertRaises(review.ReviewError):w.use("keep","原稿/003.jpg",'{"page":3}')
        with self.assertRaises(review.ReviewError):w.use("keep","原稿/002.jpg","")
        self.assertEqual(w.use("keep","原稿/003.jpg",""),"交付/zh-cn/002.jpg")
        with self.assertRaises(review.ReviewError):
            w.use("reader","对照01.html",'{"title":"合成样书","files":["001.jpg","002.jpg"]}')
        self.assertEqual(w.use("reader","工作台校样/对照01.html",'{"title":"合成样书"}'),"工作台校样/对照01.html")
        self.assertIn("正文 2 页",w.use("read","工作台校样/对照01.html",""))
        with self.assertRaises(review.ReviewError):w.use("package","",'{"title":"合成样书","count":2}')
        for role in review.ROLES:
            lab=teammate(role)
            for n in ("1","2"):
                self.assertTrue(lab.use("blind",n,"").startswith("data:image/jpeg"))
                lab.use("compare",n,"第一张底色均匀，第二张没有字")
                hints=lab.use("signals",n,"")
                if role=="版面校对" and hints.startswith("1."):lab.use("spot",n,"1")
                lab.use("record",n,'{"checked":"上方文字位置和边缘均已逐处检查","issues":[]}')
        with self.assertRaisesRegex(review.ReviewError,"打包数量"):
            w.use("package","",'{"title":"合成样书","count":4}')
        receipt=w.use("package","",'{"title":"合成样书"}')
        self.assertIn("CRC",receipt)
        self.assertIn("核对 2 页",w.use("read",receipt.splitlines()[0],""))
        with self.assertRaisesRegex(review.ReviewError,"未找到"):
            w.use("read","交付/别的名字[中国翻訳].zip","")
        w.use("write","验收.txt","CHECKED")
        w.use("review_finish","","")
        cast_insert.remove_sheets(self.base,self.w,state)
        self.assertEqual(sorted(p.name for p in (self.w/"原稿").iterdir()),["001.jpg","003.jpg"])
        self.assertEqual(sorted(p.name for p in (self.w/"交付/zh-cn").iterdir()),["001.jpg","002.jpg"])
    def test_native_proof_mentioned_without_question_file(self):
        import feedback,time
        folder=self.w/"工作台校样"
        folder.mkdir(exist_ok=True)
        old=folder/"选字01.html"
        new=folder/"选字02.html"
        old.write_text("old")
        new.write_text("new")
        os.utime(old,(100,100))
        recent=time.time()-1
        first=feedback.page_id(self.w,old)
        last=feedback.page_id(self.w,new)
        self.assertEqual(feedback.waiting_pages(self.w,recent,"请确认 工作台校样/选字01.html"),[first])
        self.assertEqual(feedback.waiting_pages(self.w,recent,"[校样](工作台校样/%E9%80%89%E5%AD%9701.html)"),[first])
        self.assertEqual(feedback.waiting_pages(self.w,recent,"请看 选字02.html，选字01.html 已作废。"),[last])
        self.assertEqual(feedback.waiting_pages(self.w,recent,"请选择字体"),[last])
        self.assertEqual(feedback.waiting_pages(self.w,recent,"请看 工作台校样/已撤回.html"),[])
        self.assertEqual(feedback.waiting_pages(self.w,recent,"请看 A选字02.html"),[])
        self.assertFalse((self.w/"待确认.txt").exists())
        (self.w/"待确认.txt").write_text("选字01.html",encoding="utf8")
        self.assertEqual(feedback.waiting_pages(self.w,recent),[first])
        self.assertEqual(feedback.waiting_pages(self.w,recent,""),[first])
        self.assertEqual(feedback.waiting_pages(self.w,recent,"新选字页 选字02.html"),[last])
    def test_font_sample_receipt(self):
        w,_=self.setup_study(direct=True)
        w.use("view",self.f,'{"also":["002.jpg","003.jpg","004.jpg"]}')
        reader=wt.Workspace(self.w,"嵌字",[self.f],"1"*32)
        cfg=dict(title="测试",groups=[dict(name="对白",cue="均匀",samples=[dict(file=self.f,page=1,box=[20,25,80,128],caption="样本",use="对白",zh="超过五个文字")])])
        key="选字01.html"
        proof="工作台校样/"+key
        sample=cfg["groups"][0]["samples"][0]
        with self.assertRaisesRegex(review.ReviewError,"第 1 组第 1 处.*1 至 5 字"):
            reader.use("specimen",key,json.dumps(cfg))
        self.assertFalse((self.w/"工程/选字-选字01.json").exists())
        sample["zh"]="这样/就好"
        sample["box"]=[200,200,400,300]
        with self.assertRaisesRegex(review.ReviewError,"300×320"):reader.use("specimen",key,json.dumps(cfg))
        sample["box"]=[20,25,80,128]
        sample["file"]="002.jpg"
        with self.assertRaisesRegex(review.ReviewError,"获准"):reader.use("specimen",key,json.dumps(cfg))
        sample["file"]=self.f
        self.assertEqual(reader.use("specimen",key,json.dumps(cfg)),proof)
        self.assertIn("未重写",reader.use("specimen",key,json.dumps(cfg)))
        for role in (reader,w):
            result=role.use("read",proof,"")
            self.assertIn("1 组，1 个样本",result)
            self.assertNotIn("样本图片",result)
            self.assertNotIn("data:image",result)
        for r in (wt.Workspace(self.w,"嵌字",[self.f],"2"*32),wt.Workspace(self.w,"嵌字",[],"1"*32),wt.Workspace(self.w,"初译",[self.f],"1"*32)):
            with self.assertRaises(review.ReviewError):r.use("read",proof,"")
        (self.w/proof).write_text("<invalid>")
        with self.assertRaisesRegex(review.ReviewError,"版本已改变"):reader.use("read",proof,"")
    def ready_study(self):
        w,data=self.setup_study()
        self.assertIn("sheet_letter",w.use("read","流程/工具.md",""))
        rules=w.use("read","流程/SKILL.md","")
        self.assertNotIn("附页只作参考",rules)
        self.assertNotIn("资料页只供参考",rules)
        self.assertIn("sheet_text",rules)
        self.assertEqual(w.use("reading","","").count("资料附页"),2)
        self.assertIn("S001 原稿/002.jpg 待翻译",w.use("sheets","",""))
        self.assertEqual(len(w.use("pages","","").splitlines()),2)
        self.assertIn("未写入",w.use("measure",self.f,'{"erase":[],"layers":[]}'))
        self.assertFalse((self.w/"交付/zh-cn/001.jpg").exists())
        with self.assertRaisesRegex(review.ReviewError,"尚缺"):w.use("letter",self.f,'{"page":1,"erase":[],"layers":[]}')
        with self.assertRaisesRegex(review.ReviewError,"尚缺"):w.use("sheet_text","S001",'{"blocks":["介绍"]}')
        w.use("view",self.f,'{"also":["002.jpg","003.jpg","004.jpg"]}')
        self.assertEqual(w.use("pages","","").splitlines(),["001 原稿/001.jpg","002 原稿/003.jpg"])
        self.assertIn("S001 原稿/002.jpg 待翻译",w.use("sheets","",""))
        with self.assertRaisesRegex(review.ReviewError,"S001"):w.use("keep",self.f,'{"page":1}')
        with self.assertRaisesRegex(review.ReviewError,"缺译稿"):w.use("sheet_scope","",'["S001"]')
        self.assertFalse(w.allowed("临时/资料附页/S001.json",True))
        for code in ("S001","S002"):
            w.use("sheet_text",code,json.dumps(dict(blocks=["介绍","早安"],terms="明＝店长")))
        args='{"boxes":[[10,10,240,60],[10,75,220,80]]}'
        for code in ("S001","S002"):
            files=json.loads(w.use("sheet_scope","",json.dumps([code])))
            worker=wt.Workspace(self.w,"嵌字",files)
            self.assertEqual(len(files),2)
            self.assertTrue(worker.use("view",files[0],"").startswith("data:image/jpeg"))
            self.assertIn("早安",worker.use("read",files[1],""))
            for actor in (w,wt.Workspace(self.w,"初译",files),wt.Workspace(self.w,"嵌字",files[:1])):
                with self.assertRaises(review.ReviewError):actor.use("sheet_letter",code,args)
            with self.assertRaisesRegex(review.ReviewError,"重叠"):worker.use("sheet_letter",code,'{"boxes":[[0,0,120,60],[20,20,150,70]]}')
            with self.assertRaisesRegex(review.ReviewError,"越界"):worker.use("sheet_letter",code,'{"boxes":[[0,0,120,60],[220,20,150,70]]}')
            self.assertTrue(worker.use("sheet_letter",code,args).startswith("data:image/jpeg"))
        self.assertEqual(w.use("sheets","","").count("已嵌字"),2)
        self.assertIn("明＝店长",w.use("sheet_context","",""))
        with self.assertRaises(review.ReviewError):w.use("dispatch_scope","",'["原稿/002.jpg"]')
        with self.assertRaises(review.ReviewError):w.use("keep","原稿/002.jpg",'{"page":2}')
        self.assertFalse((self.w/"交付").exists())
        return w,data
    def test_sheet_receipts_bind_current_draft(self):
        w,s=self.ready_study()
        w=wt.Workspace(self.w,"汉化")
        w.init()
        self.assertEqual(w.use("sheets","","").count("已嵌字"),2)
        w.use("sheet_text","S001",'{"blocks":["改稿"]}')
        self.assertEqual(w.use("sheets","","").count("已嵌字"),1)
        for op in ("review_scope","keep","dispatch_scope","reader","review_finish","package","sheet_context"):
            with self.assertRaisesRegex(review.ReviewError,"待嵌字"):w.use(op,"","")
        files=json.loads(w.use("sheet_scope","",'["S001"]'))
        worker=wt.Workspace(self.w,"嵌字",files)
        worker.use("sheet_letter","S001",'{"boxes":[[10,15,120,100]]}')
        self.assertIn("改稿",w.use("sheet_context","",""))
        (self.w/"临时/资料附页/S001.jpg").write_bytes(b"broken")
        self.assertIn("待嵌字",w.use("sheets","",""))
        with self.assertRaisesRegex(review.ReviewError,"待嵌字"):w.use("review_finish","","")
    def test_study_cleanup_resumes(self):
        import cast_flow as flow, cast_insert as ci
        from unittest.mock import patch
        w,state=self.ready_study()
        original=self.w/"原稿"
        for i,name in enumerate(["001.jpg","003.jpg"],1):
            w.use("keep","原稿/"+name,json.dumps(dict(page=i)))
            for role in ("原文校对","版面校对"):self.review_page(role,i)
        w.use("package","",'{"title":"合成样书","count":2}')
        w.use("write","验收.txt","CHECKED")
        tmp=self.w/"临时/资料附页"
        foreign=tmp/"其他文件.txt"
        foreign.write_bytes(b"author")
        with self.assertRaisesRegex(flow.Fault,"SHEET_CHANGED"):ci.remove_sheets(self.base,self.w,state)
        self.assertEqual(len(list(original.iterdir())),4)
        foreign.rename(self.w/"临时/其他文件.txt")
        backup=(tmp/"S001.jpg").read_bytes()
        (tmp/"S001.jpg").write_bytes(b"123")
        with self.assertRaisesRegex(flow.Fault,"SHEET_CHANGED"):ci.remove_sheets(self.base,self.w,state)
        (tmp/"S001.jpg").write_bytes(backup)
        item=self.w/"交付/zh-cn/002.jpg"
        keep=item.read_bytes()
        item.write_bytes(backup)
        with self.assertRaisesRegex(flow.Fault,"INSERT_REMAINS|BODY_EXPORT"):ci.remove_sheets(self.base,self.w,state)
        item.write_bytes(keep)
        self.assertEqual(len(list(tmp.iterdir())),4)
        self.assertEqual(len(list(original.iterdir())),4)
        unlink=Path.unlink
        def interrupt(path,*a,**kw):
            if path==tmp/"S002.jpg":raise PermissionError()
            return unlink(path,*a,**kw)
        with patch.object(Path,"unlink",interrupt),self.assertRaises(PermissionError):ci.remove_sheets(self.base,self.w,state)
        state=flow.load(self.base)
        self.assertTrue(state["pruning"])
        self.assertEqual(len(list(original.iterdir())),4)
        ci.remove_sheets(self.base,self.w,state)
        ci.remove_sheets(self.base,self.w,state)
        self.assertTrue(state["stripped"])
        self.assertEqual(sorted(p.name for p in original.iterdir()),["001.jpg","003.jpg"])
        self.assertFalse(tmp.exists())
        self.assertTrue((self.w/"临时/其他文件.txt").exists())
        self.assertEqual(w.use("sheets","",""),"资料附页已收尾。")
        ci.verify_body(self.w,state)
        tmp.mkdir()
        with self.assertRaisesRegex(flow.Fault,"INSERT_REMAINS"):ci.verify_clean(original,state)

    def test_access(self):
        for path in ("../top.md","工程/../bad.md","原稿/file:abc","临时/abc\\bad","原稿/C:/x.txt","工程/CON","//server/file","原稿/aux.","C:/","回稿/~1"):
            with self.assertRaises((wt.Denied,OSError,ValueError)):self.main.path(path)
        (self.base/"note.md").write_text("outside")
        (self.w/"工程").mkdir()
        os.link(self.base/"note.md",self.w/"工程/forbidden.md")
        with self.assertRaises((wt.Denied,review.ReviewError)):self.main.use("read","工程/forbidden.md","")
        self.assertTrue(self.main.use("read","流程/工具.md",""))
        with self.assertRaises((wt.Denied,review.ReviewError)):self.main.use("write","流程/SKILL.md","x")
        for role in ("原文校对","版面校对","嵌字","初译"):
            r=wt.Workspace(self.w,role,[self.f])
            self.assertEqual(r.use("list","原稿",""),self.f)
            self.assertEqual(r.use("size",self.f,""),"192x224")
            for op,p in [("view","原稿/002.jpg"),("write","验收.txt"),("read","开工说明.txt"),("read","用户反馈/test.json"),("write","原稿/001.jpg"),("write","流程/工具.md")]:
                with self.assertRaises((wt.Denied,review.ReviewError)):r.use(op,p,"")
    def test_artwork_for_assigned_page_only(self):
        editor=wt.Workspace(self.w,"嵌字",[self.f])
        for k in ("工程/001-clean.png","工程/001.json","交付/zh-cn/001.jpg"):
            self.assertTrue(editor.allowed(k))
            self.assertFalse(editor.allowed(k,True))
            self.assertFalse(editor.allowed(k.replace('001','002')))
            self.assertFalse(wt.Workspace(self.w,"初译",[self.f]).allowed(k))
        self.assertFalse(editor.allowed("工程/选字-01.json"))
        self.assertIn("字体/simhei.ttf",editor.use("list","字体",""))
        self.assertFalse(editor.allowed("字体/secret.json"))
        self.assertFalse(editor.allowed("工程/001.json.bak"))
        shifted={"001":"原稿/002.jpg","002":"原稿/003.jpg"}
        review.save(self.main,review.INDEX,shifted)
        self.assertFalse(editor.allowed("交付/zh-cn/001.jpg"))
        same=wt.Workspace(self.w,"嵌字",["原稿/002.jpg"])
        self.assertTrue(same.allowed("交付/zh-cn/001.jpg"))
        self.assertFalse(same.allowed("交付/zh-cn/002.jpg"))
    def test_read_scope_and_offset(self):
        self.main.use("write","译稿/定稿.txt","ABC")
        editor=wt.Workspace(self.w,"嵌字",["译稿/定稿.txt"])
        self.assertEqual(editor.use("read","译稿/定稿.txt","{}"),"ABC")
        self.assertEqual(editor.use("read","译稿/定稿.txt",'{"offset":1}'),"BC")
        self.assertEqual(editor.use("list","译稿/",""),"译稿/定稿.txt")
        with self.assertRaises(review.ReviewError):editor.use("read","译稿/未授权.txt","")
    def test_sheet_scope(self):
        a=wt.Workspace(self.a,"整理")
        opts=json.dumps({"also":["原稿/002.jpg"],"width":350})
        self.assertTrue(a.use("view",self.f,opts).startswith("data:image/jpeg"))
        with self.assertRaises(wt.Denied):wt.Workspace(self.w,"初译",[self.f]).use("view",self.f,opts)
        with self.assertRaises(wt.Denied):a.use("view",self.f,json.dumps({"also":["../other.jpg"]}))
        self.assertTrue(a.use("view",self.f,json.dumps({"also":[self.f,"002.jpg"],"width":730})).startswith("data:image/jpeg"))
        with self.assertRaises(review.ReviewError):a.use("view",self.f,json.dumps({"also":["原稿/002.jpg"],"box":[0,0,1,2]}))
        with self.assertRaises(review.ReviewError):a.use("view",self.f,json.dumps({"also":["原稿/002.jpg"],"width":3000}))
    def test_a(self):
        a=wt.Workspace(self.a,"整理")
        self.assertEqual(a.use("portrait",self.f,'{"box":[1,1,100,100],"name":"P01.jpg"}'),"avatars/P01.jpg")
        self.assertEqual(a.use("portrait",self.f,'{"box":[1,1,100,100],"name":"avatars/P02-1.jpg"}'),"avatars/P02-1.jpg")
        with self.assertRaisesRegex(review.ReviewError,"超出"):a.use("portrait",self.f,'{"box":[55,30,190,160],"name":"P01.jpg"}')
        with self.assertRaises(review.ReviewError):a.use("portrait",self.f,'{"box":[1,1,65,65],"name":"avatars/../P01.jpg"}')
        for p in ("流程/SKILL.md","source.txt","../status.json"):
            with self.assertRaises((wt.Denied,review.ReviewError)):a.use("read",p,"")
    def direct_tools(self):
        w,_=self.setup_study(direct=True)
        w.use("view",self.f,'{"also":["002.jpg","003.jpg","004.jpg"]}')
        return w,wt.Workspace(self.w,"嵌字",[self.f],"1"*32)
    def checked_edition(self):
        w,artist=self.direct_tools()
        draft=dict(page=1,erase=[],layers=[dict(text="甲乙",font="黑体",size=26,box=[130,30,80,150],group="对白"),
                                             dict(text="左右",font="黑体",size=24,box=[15,40,68,160],group="对白")])
        artist.use("letter",self.f,json.dumps(draft))
        for role in review.ROLES:self.review_page(role,1)
        return w,artist,draft
    def waiting(self):
        pending=json.loads(self.main.use("review_plan","","[1]"))
        return [r for r,p in pending.items() if p["pages"]]
    def test_reformat_never_invalidates_or_clears_issues(self):
        w,artist,draft=self.checked_edition()
        p=self.w/"工程/001.json"
        a=self.reviewer("版面校对")
        a.use("blind","1","")
        p.write_text(json.dumps(json.loads(p.read_bytes()),sort_keys=True)+"\n",encoding="utf-8-sig")
        self.assertEqual(self.waiting(),[])
        a.use("view","001","")
        a.use("compare","1","画面右侧有一列黑色文字")
        a.use("record","1",json.dumps(dict(checked="左下白框有一处残留",issues=[dict(at="左下",problem="黑色残字",fix="补擦")])))
        p.write_bytes(p.read_bytes()+b"\n")
        self.assertEqual(self.waiting(),["版面校对"])
        with self.assertRaisesRegex(review.ReviewError,"同版仍有未解决项"):
            a.use("record","1",json.dumps(dict(checked="左下方只有原作的线条",issues=[])))
        other=self.reviewer("版面校对")
        other.use("blind","1","")
        other.use("compare","1","左侧下方是一块淡色底图")
        with self.assertRaisesRegex(review.ReviewError,"同版仍有未解决项"):
            other.use("record","1",json.dumps(dict(ok="左下方只有原作的线条")))
    def test_reuse_only_for_rendered_same_reading(self):
        w,artist,draft=self.checked_edition()
        row=self.w/review.receipt("原文校对","001")
        old=row.read_bytes()
        a,b=draft["layers"]
        def render():artist.use("letter",self.f,json.dumps(draft))
        a["box"][0]+=4
        render()
        self.assertEqual(self.waiting(),["版面校对"])
        self.assertIn("沿用原文校对 001",w.use("reviews","","[1]"))
        self.review_page("版面校对",1)
        self.assertEqual(self.waiting(),[])
        self.assertEqual(old,row.read_bytes())
        a["size"]+=1
        render()
        self.assertEqual(self.waiting(),["版面校对"])
        a["text"]="乙甲"
        render()
        self.assertEqual(self.waiting(),list(review.ROLES))
        a["text"]="甲乙"
        a["box"],b["box"]=b["box"],a["box"]
        render()
        self.assertEqual(self.waiting(),list(review.ROLES))
        a["box"],b["box"]=b["box"],a["box"]
        draft["protect"]=[[7,10,15,10]]
        render()
        self.assertEqual(self.waiting(),list(review.ROLES))
    def test_external_edit_does_not_count_as_retypeset(self):
        w,artist,draft=self.checked_edition()
        draft["layers"][0]["box"][0]+=4
        artist.use("letter",self.f,json.dumps(draft))
        for key in ("工程/001-clean.png","交付/zh-cn/001.jpg",self.f):
            path=self.w/key
            before=path.read_bytes()
            path.write_bytes(before+b"edit")
            self.assertEqual(self.waiting(),list(review.ROLES),key)
            path.write_bytes(before)
        p=self.w/"工程/001.json"
        data=json.loads(p.read_bytes())
        data["layers"][0]["box"][1]+=2
        p.write_text(json.dumps(data),encoding="utf8")
        self.assertEqual(self.waiting(),list(review.ROLES))
    def test_group_review_preserves_each_frame_and_page(self):
        w,artist=self.direct_tools()
        for n in (1,2,3,4):w.use("keep",f"原稿/{n:03}.jpg",json.dumps({"page":n}))
        for role in review.ROLES:
            a=self.reviewer(role,(1,2,3))
            key="003,1,02"
            sides=a.use("blind",key,"").splitlines()
            refs={str(n):f"第{n}页右侧没有文字，底色单一" for n in (1,2,3)}
            pairs=a.use("compare",key,json.dumps(refs)).splitlines()
            self.assertEqual((len(sides),len(pairs)),(3,3))
            for idx,n in enumerate((3,1,2)):
                self.assertEqual(sides[idx],review.picture(w,[f"原稿/{n:03}.jpg"]))
                self.assertEqual(pairs[idx],review.picture(w,[f"交付/zh-cn/{n:03}.jpg"]))
            notes={k:dict(ok=f"第{k}页上下边缘与原稿一致") for k in refs}
            notes["2"]=dict(checked="第二页左侧下方有未处理文字",issues=[dict(at="左下",problem="仍有残字",fix="补擦")])
            log=a.use("record","3,1,2",json.dumps(notes))
            self.assertEqual(log.count("页已记录"),3)
            for num in (1,2,3):
                receipt=review.read(w,review.receipt(role,f"{num:03}"))
                self.assertEqual(receipt["observed"],refs[str(num)])
                self.assertEqual(len(receipt["issues"]),int(num==2))
                self.assertTrue((self.w/f"回稿/{role}/{num:03}-核对记录.txt").is_file())
            self.assertFalse((self.w/review.receipt(role,"004")).exists())
        result=json.loads(w.use("review_plan","","[1,2,3,4]"))
        self.assertTrue(all(item["pages"]==[2,4] for item in result.values()))
    def test_group_review_no_silent_acceptance(self):
        w,artist=self.direct_tools()
        for n in range(1,5):w.use("keep",f"原稿/{n:03}.jpg",json.dumps(dict(page=n)))
        a=self.reviewer("原文校对",(1,2))
        for key in ("1,3","1,2,3,4","001,1","1,","0,2"):
            with self.assertRaises(review.ReviewError):a.use("blind",key,"")
        with self.assertRaisesRegex(review.ReviewError,"blind"):a.use("view","1","")
        a.use("blind","1,2","")
        for text in ('{}','{"1":"原稿左侧没有文字"}','{"1":"原稿左侧没有文字","1":"右边仍然没有字","2":"整张图看起来相同"}',
                     '{"1":"原稿左侧没有文字","2":"正常"}'):
            with self.assertRaises(review.ReviewError):a.use("compare","1,2",text)
        with self.assertRaisesRegex(review.ReviewError,"compare"):a.use("view","1/成图","")
        a.use("compare","1,2",'{"1":"原稿左侧没有文字","2":"左下角只有一块颜色"}')
        good=dict(ok="对比后确认左侧底色一致")
        for bad in [dict(ok="通过"),dict(ok="图中颜色都没有变",issues=[]),dict(checked="暂无异常")]:
            with self.assertRaises(review.ReviewError):
                a.use("record","1,2",json.dumps({"1":good,"2":bad}))
        self.assertFalse((self.w/review.receipt("原文校对","001")).exists())
        (self.w/"原稿/002.jpg").write_bytes(b"new revision")
        with self.assertRaisesRegex(review.ReviewError,"第002页"):
            a.use("record","1,2",json.dumps({"1":good,"2":good}))
        self.assertFalse((self.w/review.receipt("原文校对","001")).exists())
        a.use("record","1",json.dumps(good))
        self.assertTrue((self.w/review.receipt("原文校对","001")).is_file())
        self.assertEqual(self.waiting(),["版面校对"])
    def test_parallel_review_validity(self):
        w,worker=self.direct_tools()
        make=lambda:json.loads(w.use("review_plan","","[1,1]"))
        with self.assertRaises(review.ReviewError):make()
        with self.assertRaises(wt.Denied):worker.use("review_plan","","[1]")
        cfg=dict(page=1,erase=[],layers=[])
        worker.use("letter",self.f,json.dumps(cfg))
        self.assertEqual([p["pages"] for p in make().values()],[[1],[1]])
        self.review_page("原文校对",1)
        plan=make()
        self.assertEqual(plan["原文校对"],dict(pages=[],files=[]))
        self.assertEqual(plan["版面校对"]["pages"],[1])
        self.review_page("版面校对",1,[dict(at="左边",problem="示例越界",fix="调整边距")])
        self.assertEqual(make()["版面校对"]["pages"],[1])
        with self.assertRaisesRegex(review.ReviewError,"同版仍有未解决项"):self.review_page("版面校对",1)
        self.review_page("版面校对",1,reason="复查左上方空白底图没有文字，框内均无墨迹")
        self.assertFalse(any(x["pages"] for x in make().values()))
        cfg.update(protect=[[20,30,21,31]])
        worker.use("letter",self.f,json.dumps(cfg))
        self.assertEqual([p["pages"] for p in make().values()],[[1],[1]])
        with self.assertRaises(review.ReviewError):w.use("review_plan","","[1,9999]")
    def test_review_handoff_status(self):
        w,worker=self.direct_tools()
        worker.use("letter",self.f,json.dumps(dict(page=1,erase=[],layers=[])))
        problem=dict(at="上边",problem="首字缺了一角",fix="留出余量")
        for role in ("原文校对","版面校对"):
            lab=self.reviewer(role)
            lab.use("blind","1","")
            lab.use("compare","1","第一行上沿和边缘位置接近")
            def record(items):
                return lab.use("record","1",json.dumps(dict(checked="对照上沿与首字边缘有缺口",issues=items,reason="重复填写理由不能撤销之前报出的缺口")))
            self.assertIn("已交主编处理",record([problem]))
            ledger=self.w/review.receipt(role,"001")
            old=ledger.read_bytes()
            for _ in range(2):
                with self.assertRaisesRegex(review.ReviewError,"原回执已保存.*继续检查下一页"):record([])
                self.assertEqual(old,ledger.read_bytes())
            self.assertIn("001待修",w.use("reviews","","[1]"))
            self.review_page(role,1,reason="独立检查边缘是原有画线，字形完整且没有相接")
        self.assertNotIn("001待修",w.use("reviews","","[1]"))
    def test_repair_versions_only_change_with_pixels(self):
        from PIL.PngImagePlugin import PngInfo
        w,worker=self.direct_tools()
        role="原文校对"
        issue=[dict(at="左上方",problem="两行相接",fix="分开两行")]
        def mark():
            answer=self.review_page(role,1,issue)
            data=review.read(w,review.receipt(role,"001"))
            return data["repair"]["versions"],data["repair"]["state"],answer
        cfg=dict(page=1,erase=[],layers=[])
        worker.use("letter",self.f,json.dumps(cfg))
        self.assertEqual(mark()[:2],(1,"first"))
        self.assertEqual(mark()[:2],(1,"same"))
        clean=self.w/"工程/001-clean.png"
        tags=PngInfo();tags.add_text("description","different container")
        with Image.open(clean) as a:pic=a.convert("RGB")
        pic.save(clean,pnginfo=tags)
        self.assertEqual(mark()[:2],(1,"same"))
        self.assertIn("画面未变",w.use("reviews","","[1]"))
        pic.putpixel((9,9),(20,40,80));pic.save(clean)
        self.assertEqual(mark()[:2],(2,"clean"))
        self.assertIn("连续 2 版待修",w.use("reviews","","[1]"))
        self.assertIn("仅清底有变化",w.use("reviews","","[1]"))
        self.assertIn("并行推进其余定稿页",w.use("reviews","","[1]"))
        self.review_page("版面校对",1,issue)
        self.assertEqual(review.read(w,review.receipt("版面校对","001"))["repair"]["versions"],1)
        cfg["layers"]=[dict(box=[120,60,70,130],size=20,font="黑体",text="甲")]
        worker.use("letter",self.f,json.dumps(cfg))
        self.assertEqual(mark()[:2],(3,"both"))
        cfg["layers"][0]["text"]="乙"
        worker.use("letter",self.f,json.dumps(cfg))
        num,state,msg=mark()
        self.assertEqual((num,state),(4,"final"))
        self.assertIn("仅成图有变化",msg)
        self.review_page(role,1,reason="复查两行并未重叠，剩余部分经核对是纸上的原有线条")
        self.assertEqual(mark()[:2],(1,"first"))

    def test_mask_modes_and_protection(self):
        import repair_masks as rm, numpy as np
        from PIL import ImageDraw,ImageOps
        img=Image.new("L",(300,242),200)
        d=ImageDraw.Draw(img)
        d.line((0,60,266,60),fill=0,width=4)
        d.rectangle((64,79,99,123),outline=10,width=6)
        lock=Image.new("L",img.size)
        lock.paste(255,(67,95,90,101))
        area=[40,43,104,95]
        def choose(im,**extra):return rm.Plan(im,[dict(box=area,**extra)],dict(erase=[area]),lock,[])
        for base,kind in ((img,"dark"),(ImageOps.invert(img),"light")):
            chosen=choose(base)
            self.assertEqual(chosen.stats[0]["mode"],"ink")
            self.assertEqual(chosen.write.getpixel((85,60)),0)
            self.assertEqual(chosen.write.getpixel((85,80)),255)
            self.assertEqual(chosen.write.getpixel((85,110)),0)
            self.assertEqual(chosen.write.getpixel((64,77)),255)
            exact=choose(base,mode="ink",polarity=kind,pad=0)
            self.assertEqual(exact.write.getpixel((64,77)),0)
            box=choose(base,mode="box")
            self.assertEqual(box.write.getpixel((85,110)),255)
            self.assertEqual(box.write.getpixel((85,97)),0)
            self.assertEqual(box.paint.getpixel((85,97)),0)
            self.assertEqual(box.write.getbbox(),(40,43,144,138))
        simple=Image.new("L",img.size,255)
        self.assertEqual(choose(simple).stats[0]["mode"],"box")
        with self.assertRaisesRegex(review.ReviewError,"无法分离"):choose(simple,mode="ink")
        # A repeated screen tone must not fuse separated glyphs to the border.
        yy,xx=np.indices((242,300))
        arr=np.where(((xx+yy)%6<2),128,238).astype("uint8")
        arr[80:122,60:68]=0
        tone=choose(Image.fromarray(arr),mode="ink",pad=1)
        self.assertEqual(tone.write.getbbox(),(59,79,69,123))
        # Catch all oblique lines, including one-pixel diagonals touching the frame.
        for off in (0,1):
            slant=Image.new("L",img.size,255)
            dr=ImageDraw.Draw(slant)
            dr.line((41,43,143,136),fill=0,width=off+1)
            dr.rectangle((50,109,66,122),fill=0)
            focus=choose(slant,mode="ink",pad=1)
            self.assertEqual(focus.write.getpixel((60,116)),255)
            check_area=(80,75,140,130)
            self.assertFalse(((np.asarray(focus.write.crop(check_area))>0)&(np.asarray(slant.crop(check_area))<65)).any())

    def test_mask_wide_context_and_visibility(self):
        import repair_masks as rm, numpy as np
        from PIL import ImageDraw
        im=Image.new("RGB",(1499,1200),"#858585")
        lock=Image.new("L",im.size)
        draw=ImageDraw.Draw(lock)
        draw.rectangle((500,460,518,522),fill=255)
        rect=[65,74,1240,980]
        def plan(item,tiles=[]):
            return rm.Plan(im,[dict(box=rect,**item)],dict(erase=[rect]),lock,tiles)
        wide=plan({})
        self.assertEqual(wide.stats[0]["mode"],"wide")
        self.assertEqual(len(wide.marks()),1)
        _,box,region,part=next(wide.pieces())
        self.assertEqual(box,(65,74,1305,1054))
        self.assertEqual(region,(0,0,1499,1200))
        seen=[]
        def model(crop,m):
            self.assertEqual(crop.size,m.size)
            self.assertEqual(m.getextrema(),(0,255))
            seen.append(crop.size)
            return crop
        self.assertEqual(rm.predict_region(model,im,wide.paint).size,im.size)
        self.assertEqual(max(seen[0]),rm.MAX_INPUT)
        poly=plan(dict(mode="wide",write=[[90,81],[1260,81],[600,981]]))
        self.assertNotEqual(wide.marks(),poly.marks())
        self.assertEqual(poly.paint.getpixel((100,901)),255)
        self.assertEqual(poly.write.getpixel((100,901)),0)
        self.assertEqual(poly.write.getpixel((500,497)),0)
        self.assertEqual(poly.write.getpixel((590,200)),255)
        # Merged windows and tiled selections give each pixel one owner only.
        ars=[[40,50,540,210],[518,43,160,334],[900,850,180,160],[300,205,80,178]]
        p=rm.Plan(im,[dict(box=b,mode="wide") for b in ars[:2]]+ars[2:],dict(erase=ars),lock,[])
        ownership=np.zeros((im.height,im.width),np.uint8)
        for key,(x,y,r,b),ctx,mask in p.pieces():ownership[y:b,x:r]+=np.asarray(mask)>0
        self.assertTrue(np.array_equal(ownership,np.asarray(p.write)>0))
        # Actual glyph alpha decides coverage, even when its nominal box covers everything.
        b=[27,34,220,190]
        def visibility(alpha):
            p=rm.Plan(im,[dict(box=b,mode="wide")],dict(erase=[b]),lock,[(alpha,27,34)])
            changed=im.copy()
            changed.paste("white",(27,34,247,224))
            return p.stats[0],p.visible_alerts(im,changed)
        glyph=Image.new("L",(220,190),255)
        r,alerts=visibility(glyph)
        self.assertEqual(r["pixels"],r["covered"])
        self.assertEqual(alerts,[])
        glyph.paste(15,(60,42,155,139))
        r,alerts=visibility(glyph)
        self.assertEqual(r["pixels"]-r["covered"],95*97)
        self.assertEqual(alerts[0]["code"],"plate_white")
        self.assertTrue(alerts[0]["critical"])

    def test_white_box_next_to_dark_border(self):
        from PIL import ImageDraw
        import repair_masks as rm
        image=Image.new("RGB",(310,295),"#888888")
        d=ImageDraw.Draw(image)
        d.rectangle((47,40,149,242),outline="black",width=4,fill="white")
        for start in [54,95,136,177]:
            d.rectangle((68,start,89,start+27),outline="black",width=4)
            d.rectangle((106,start,128,start+25),outline="black",width=4)
        d.ellipse((82,217,85,220),fill="black")
        b=[51,44,95,195]
        lock=Image.new("L",image.size)
        options=[dict(box=b,mode="auto")]
        p=rm.Plan(image,options,dict(erase=[b]),lock,[])
        self.assertIn("白底整框",p.summary())
        self.assertEqual(p.write.getbbox(),(65,51,132,224))
        self.assertEqual(p.stats[0]["pixels"],67*173)
        self.assertEqual(p.stats[0]["writeBox"],[65,51,67,173])
        self.assertEqual(rm.selections([b],dict(layers=[]),image,True),[dict(box=b,mode="box")])
        self.assertEqual(rm.selections([b],dict(layers=[]),image,False),[b])
        self.assertEqual(p.visible_alerts(image,Image.new("RGB",image.size,"black"))[0]["code"],"plate_dark")
        self.assertEqual(p.write.getpixel((50,52)),0)
        self.assertEqual(p.write.getpixel((94,96)),255)
        self.assertEqual(p.write.getpixel((84,218)),255)
        self.assertEqual(p.visible_alerts(image,Image.new("RGB",image.size,"white")),[])

    def test_mask_short_sfx_is_pinned_to_the_book(self):
        w,worker=self.direct_tools()
        Image.new("RGB",(1000,520),"#cacaca").save(self.w/self.f)
        cfg=dict(page=1,erase=[[375,80,263,207]],layers=[
            dict(kind="sfx",text="响",font="黑体",box=[402,81,200,220],size=99,sourceBox=[392,89,140,174])])
        def preview():return worker.use("measure",self.f,json.dumps(cfg))
        self.assertIn("大框",preview())
        cfg["layers"][0]["kind"]="speech"
        self.assertNotIn("大框",preview())
        cfg["layers"][0]["kind"]="sfx"
        cfg["layers"][0]["sourceBox"]=[85,82,115,118]
        self.assertNotIn("大框",preview())
        cfg["layers"][0]["sourceBox"]=[392,89,140,174]
        review.save(w,wt.proof_guard.CAPS,dict(version=1))
        review.setup(w)
        self.assertNotIn("大框",preview())
        self.assertEqual(review.read(w,wt.proof_guard.CAPS),dict(version=1))
        self.assertFalse((self.w/"工程/001.json").exists())

    def test_mask_controls_and_patch(self):
        from unittest.mock import patch
        import local_letter
        w,worker=self.direct_tools()
        self.assertIn("wide",worker.use("read","流程/嵌字入口.md",""))
        self.assertNotIn("wide",worker.use("read","流程/初译入口.md",""))
        self.assertIn("镂空",worker.use("read","流程/references/独立校对.md",""))
        def send(q,op="measure"):return worker.use(op,self.f,json.dumps(q))
        im=Image.new("RGB",(300,320),"#a3a3a3")
        im.save(self.w/self.f,quality=100)
        sel=dict(mode="wide",box=[50,50,200,170],write=[[68,63],[210,68],[218,179],[70,158]])
        cfg=dict(page=1,erase=[[17,22,23,33],sel],protect=[[71,91,6,8]],
                 layers=[dict(text="声",box=[135,110,88,103],font="黑体",size=36,kind="sfx",stroke=1)])
        for spec,word in [(dict(mode="broken"),"mode"),(dict(mode="ink",pad=True),"pad"),
                (dict(mode="ink",polarity="anything"),"polarity"),(dict(write=[[1,6],[0,0],[260,121]]),"write"),
                (dict(write=[[20,20],[21,21],[22,22]]),"退化"),(dict(url="bad"),"仅支持")]:
            with self.assertRaisesRegex(review.ReviewError,word):
                send(dict(cfg,erase=[dict(box=[10,10,120,145],**spec)]))
        calls=[]
        def simulate(image,mask,*,plan,carry):
            calls.append(plan.marks())
            result=image.copy()
            result.paste("black",(0,0,*image.size),mask)
            return result
        weight=self.base/"weight.test"
        weight.write_bytes(b"test")
        with patch.object(local_letter,"inpaint",side_effect=simulate),patch.object(local_letter,"WEIGHTS",weight):
            self.assertIn("大框局部写回",send(cfg))
            self.assertFalse(calls)
            self.assertFalse((self.w/"工程/001.json").exists())
            self.assertIn("中文覆盖",send(cfg,"letter"))
            plate=w.image("工程/001-clean.png")
            self.assertEqual(plate.getpixel((90,95)),(0,0,0))
            self.assertEqual(plate.getpixel((73,96)),w.image(self.f).getpixel((73,96)))
            self.assertEqual(plate.getpixel((245,95)),w.image(self.f).getpixel((245,95)))
            self.assertEqual(plate.getpixel((20,39)),(0,0,0))
            snap=lambda:json.loads(send(dict(page=1,inspect=True)))
            self.assertEqual(snap()["erase"]["2"],sel)
            data=review.read(w,"工程/001.json")
            stats=data["measurement"]["cleanup"][0]
            self.assertTrue(0<stats["covered"]<stats["pixels"])
            cfg["layers"][0]["text"]="音"
            self.assertIn("沿用",send(cfg,"letter"))
            self.assertEqual(len(calls),1)
            # Same output contour with a different context must not reuse the old inpaint result.
            updated=dict(sel,box=[40,40,219,201])
            edit=dict(page=1,base=snap()["base"],patch=dict(erase={"2":updated}))
            self.assertIn("局部修改",send(edit,"letter"))
            self.assertEqual(len(calls),2)
            self.assertNotEqual(calls[0],calls[1])
            self.assertEqual(snap()["erase"]["2"],updated)
            with self.assertRaisesRegex(review.ReviewError,"已变化"):send(edit,"letter")
            newer=dict(updated,write=[[75,100],[200,75],[206,168]])
            edit.update(base=snap()["base"],patch=dict(erase={"2":newer}))
            send(edit,"letter")
            self.assertEqual(len(calls),3)
            self.assertNotEqual(calls[1],calls[2])
            self.assertEqual(snap()["erase"]["2"],newer)

    def _flow_book(self,image):
        """Enter via new-job creation so old CAPs or projects are never promoted."""
        import cast_flow
        src=self.base/'synthetic'
        src.mkdir()
        image.save(src/'001.jpg',quality=100,subsampling=0)
        job=self.base/'job'
        cast_flow.start(job,src,'localize',translate_sfx=True,desk_tools=True)
        state=cast_flow.load(job)
        self.assertEqual(state['ink_flow'],1)
        cast_flow.declared(job,state)
        self.w=cast_flow.editor(cast_flow.jobdir(job,state),state)
        self.main=wt.Workspace(self.w,"汉化")
        self.main.init()
        self.main.use("view",self.f,"")
        self.assertEqual(review.read(self.main,wt.proof_guard.CAPS)["ink_flow"],1)
        return wt.Workspace(self.w,"嵌字",[self.f],"1"*32)

    def _flow_ink(self,im,c,x,y,angle=0,size=52,reverse=False):
        from PIL import ImageDraw,ImageFont,ImageOps
        font=next((Path(os.environ["WINDIR"])/"Fonts"/name for name in ("meiryob.ttc","YuGothB.ttc","msgothic.ttc")
                   if (Path(os.environ["WINDIR"])/"Fonts"/name).is_file()),None)
        if not font:self.skipTest("No Japanese Windows font installed")
        outline=Image.new('L',(size*3,size*3))
        ImageDraw.Draw(outline).text((size,size),c,font=ImageFont.truetype(str(font),size),fill=255)
        mark=outline.crop(outline.getbbox())
        if angle:
            mark=ImageOps.expand(mark,3).rotate(angle,expand=True,resample=Image.Resampling.BICUBIC)
            mark=mark.crop(mark.getbbox())
        u,v=x-mark.width//2,y-mark.height//2
        im.paste("white" if reverse else "black",(u,v,u+mark.width,v+mark.height),mark)
        return [u-2,v-2,mark.width+4,mark.height+4]

    def test_ink_roles_and_old_book(self):
        import ink_flow
        w,old=self.direct_tools()
        self.assertFalse(ink_flow.active(old))
        self.assertNotIn("sourceKana",old.use("read","流程/嵌字入口.md",""))
        query=dict(page=1,directions=[dict(sourceBox=[52,56,96,95])])
        with self.assertRaisesRegex(review.ReviewError,"新版任务"):
            old.use("measure",self.f,json.dumps(query))
        new=self._flow_book(Image.new("RGB",(360,390),"white"))
        self.assertTrue(ink_flow.active(new))
        guide=new.use("read","流程/嵌字入口.md","")
        self.assertIn("sourceKana",guide)
        self.assertIn("directions",guide)
        self.assertNotIn("sourceKana",new.use("read","流程/初译入口.md",""))
        self.assertIn("串读",self.main.use("read","流程/references/独立校对.md",""))
        self.assertEqual(self.main.use("measure",self.f,json.dumps(query)),new.use("measure",self.f,json.dumps(query)))
        for actor,filename in [(self.main,"原稿/002.jpg"),(wt.Workspace(self.w,"初译",[self.f]),self.f),
                              (wt.Workspace(self.w,"嵌字",[]),self.f),(new,"原稿/002.jpg")]:
            with self.assertRaises((review.ReviewError,wt.Denied)):
                actor.use("measure",filename,json.dumps(query))
        with self.assertRaisesRegex(review.ReviewError,"measure"):
            new.use("letter",self.f,json.dumps(query))
        for value in (dict(sourceBox=[-1,65,70,90]),dict(sourceBox=[40,26,70,90],sourceKana="../a"),
                dict(sourceBox=[40,26,70,90],flow=30),dict(sourceBox=[40,26,70,90],sourceBoxes=[[10,10,10,10]]),
                dict(sourceBox=[40,26,70,90],sourceKana="ガタ",sourceBoxes=[[45,31,4,4]]),
                dict(sourceBox=[40,26,70,90],font="C:/outside.ttf")):
            with self.assertRaises(review.ReviewError):
                new.use("measure",self.f,json.dumps(dict(page=1,directions=[value])))
        self.assertFalse((self.w/"工程/001.json").exists())

    def test_ink_single_pose_and_protection(self):
        from unittest.mock import patch
        import local_letter, ink_flow
        im=Image.new("RGB",(350,370),"#202020")
        box=self._flow_ink(im,"ポ",115,107,-29,79,True)
        worker=self._flow_book(im)
        def call(d,op="measure"):return worker.use(op,self.f,json.dumps(d))
        src=dict(sourceBox=box,sourceKana="ﾎﾟ")
        with patch.object(local_letter,"inpaint",side_effect=AssertionError("unexpected LaMa")):
            probe=json.loads(call(dict(page=1,directions=[src])))["directions"][0]
            self.assertTrue(probe["reliable"],probe)
            self.assertEqual(probe["polarity"],"light")
            self.assertLess(abs(probe["angle"]+29),4)
            self.assertNotIn("\\",probe["font"])
            locked=json.loads(call(dict(page=1,directions=[src],protect=[box])))["directions"][0]
            self.assertFalse(locked["reliable"])
            row=dict(**src,kind="sfx",font="黑体",size=43,text="啪",box=[52,40,131,141],angle=0,
                     sourceAngle=0,sourceVertical=True,vertical=True,color="#ffffff")
            data=dict(page=1,erase=[],layers=[row])
            self.assertIn("已套用",call(data))
            self.assertFalse((self.w/"工程/001.json").exists())
            with self.assertRaisesRegex(review.ReviewError,"protect"):
                call(dict(data,protect=[[97,85,38,40]]))
            call(data,"letter")
            j=review.read(self.main,"工程/001.json")
            self.assertTrue(j["measurement"]["directions"][0]["reliable"])
            applied=j["measurement"]["directions"][0]
            self.assertAlmostEqual(applied["appliedAngle"],-29,delta=4)
            self.assertEqual(applied["appliedAngle"],applied["placed"][0]["angle"])
            self.assertEqual(j["layers"][0]["angle"],0)
            portrait=self.main.image("交付/zh-cn/001.jpg")
            self.assertEqual(portrait.size,im.size)

    def test_ink_curve_along_and_manual_patch(self):
        import local_letter
        from unittest.mock import patch
        im=Image.new("RGB",(476,400),"white")
        boxes=[self._flow_ink(im,c,87+i*85,195-y,p,59)
               for i,(c,y,p) in enumerate(zip("ドキドキ",[0,44,62,43],[19,5,-11,-22]))]
        worker=self._flow_book(im)
        def call(d,op="measure"):return worker.use(op,self.f,json.dumps(d))
        row=dict(sourceBox=[38,74,358,184],sourceBoxes=boxes,sourceKana="ドキドキ",
                 kind="sfx",font="黑体",size=60,text="怦怦怦怦",box=[40,78,360,180],stroke=2)
        data=dict(page=1,erase=[[35,70,370,190]],layers=[row])
        self.assertIn("沿线排字",call(data))
        import ink_letter
        with patch.object(ink_letter,"tile",side_effect=ink_letter.NoFit("沿线排字会叠笔")):
            trial=dict(data,layers=[dict(row,vertical=False,angle=4)])
            self.assertIn("已沿用指定排法",call(trial))
            self.assertNotIn("已沿用指定排法",call(dict(data,layers=[dict(row,flow="manual",vertical=False)])))
        def blank(image,mask,**kwargs):return Image.new("RGB",image.size,"white")
        with patch.object(local_letter,"inpaint",side_effect=blank) as model:
            call(data,"letter")
            output=review.read(self.main,"工程/001.json")
            obs=output["measurement"]["directions"][0]
            self.assertTrue(obs["along"])
            self.assertFalse(obs["vertical"])
            placed=obs["placed"]
            self.assertEqual(len(placed),4)
            self.assertLess(placed[2]["box"][1]+20,placed[0]["box"][1])
            self.assertTrue(all(a["box"][0]<b["box"][0] for a,b in zip(placed,placed[1:])))
            self.assertAlmostEqual(placed[0]["angle"],19,delta=4)
            self.assertAlmostEqual(placed[-1]["angle"],-22,delta=4)
            snap=json.loads(call(dict(page=1,inspect=True)))
            self.assertEqual(snap["layers"]["1"]["sourceBoxes"],boxes)
            edit=dict(page=1,base=snap["base"],patch=dict(layers={"1":{"flow":"upright"}}))
            self.assertIn("沿线正字",call(edit))
            self.assertIn("沿用",call(edit,"letter"))
            new=review.read(self.main,"工程/001.json")
            self.assertTrue(all(g["angle"]==0 for g in new["measurement"]["directions"][0]["placed"]))
            self.assertEqual(model.call_count,1)
            with self.assertRaisesRegex(review.ReviewError,"已变化"):call(edit)

    def test_ink_two_nearby_beats(self):
        im=Image.new("RGB",(335,360),"white")
        up=[self._flow_ink(im,k,107+j*67,109) for j,k in enumerate("ドン")]
        down=[self._flow_ink(im,k,107+j*67,176) for j,k in enumerate("ドン")]
        worker=self._flow_book(im)
        def call(d,op="measure"):return worker.use(op,self.f,json.dumps(d))
        bad=dict(sourceBox=[68,69,147,147],sourceKana="ドンドン")
        result=json.loads(call(dict(page=1,directions=[bad])))["directions"][0]
        self.assertFalse(result["reliable"])
        self.assertTrue(result["split"])
        row=dict(**bad,text="咚咚",font="黑体",kind="sfx",size=32,box=[65,68,150,150])
        # Close neighbouring sounds are a visual judgement. Keep the requested
        # angle and direction for review, don't auto-rotate or reject the page.
        row.update(angle=7,vertical=False)
        from unittest.mock import patch
        with patch("local_letter.inpaint",side_effect=lambda i,m,**kw:i.copy()):
            call(dict(page=1,erase=[row["sourceBox"]],layers=[row]),"letter")
        info=json.loads((self.w/"工程/001.json").read_text("utf8"))["measurement"]
        self.assertTrue(any(v["code"]=="direction" for v in info["alerts"]))
        self.assertFalse(info["directions"][0]["appliedVertical"])
        self.assertEqual(info["directions"][0]["appliedAngle"],7)
        self.assertTrue((self.w/"工程/001-clean.png").is_file())
        probes=[dict(bad,sourceKana="ドン",sourceBoxes=p) for p in (up,down)]
        result=json.loads(call(dict(page=1,directions=probes)))["directions"]
        self.assertTrue(all(v["reliable"] and not v["vertical"] for v in result))
        self.assertLess(max(y for x,y in result[0]["points"])+40,min(y for x,y in result[1]["points"]))
        conflict=json.loads(call(dict(page=1,directions=[probes[0]]*2)))["directions"]
        self.assertTrue(all(v["split"] and not v["reliable"] for v in conflict))

    def test_ink_staggered_pairs_and_reading_order(self):
        im=Image.new("RGB",(430,415),"white")
        pair1=[self._flow_ink(im,c,94+j*72,138,size=54) for j,c in enumerate("ドン")]
        pair2=[self._flow_ink(im,c,161+j*72,202,size=54) for j,c in enumerate("カタ")]
        worker=self._flow_book(im)
        combined=[54,96,222,145]
        def query(groups):
            data=dict(page=1,directions=groups)
            return json.loads(worker.use("measure",self.f,json.dumps(data)))["directions"]
        for hint in ("","ドン","ドンカタ"):
            hit=query([dict(sourceBox=combined,sourceKana=hint)])[0]
            self.assertFalse(hit["reliable"],hit)
            self.assertTrue(hit.get("split"),hit)
        specific=query([dict(sourceBox=combined,sourceBoxes=pair1,sourceKana="ドン"),
                        dict(sourceBox=combined,sourceBoxes=pair2,sourceKana="カタ")])
        self.assertTrue(all(t["reliable"] and not t["vertical"] for t in specific))
        self.assertLess(max(y for x,y in specific[0]["points"]),min(y for x,y in specific[1]["points"]))

    def test_ink_anchor_order_and_shift(self):
        # The rightmost kana is read first. A line alone has no starting end.
        im=Image.new("RGB",(492,400),"white")
        boxes=[self._flow_ink(im,c,x,y,a,54) for c,x,y,a in
               [("ド",122,235,21),("キ",211,201,22),("ド",305,165,20),("キ",394,131,21)]]
        w=self._flow_book(im)
        def call(d,op="measure"):return w.use(op,self.f,json.dumps(d))
        ref=[77,87,360,200]
        probe=dict(sourceBox=ref,sourceKana="キドキド")
        result=json.loads(call(dict(page=1,directions=[probe])))["directions"][0]
        self.assertTrue(result.get("reversed"),result)
        self.assertGreater(result["points"][0][0],result["points"][-1][0])
        self.assertGreater(result["centres"][0][0],result["centres"][-1][0])
        # Explicit order always wins, even if a reading hint is unhelpful.
        ordered=json.loads(call(dict(page=1,directions=[dict(probe,sourceBoxes=boxes)])))["directions"][0]
        self.assertTrue(ordered["anchored"])
        self.assertLess(ordered["points"][0][0],ordered["points"][-1][0])
        row=dict(**probe,text="咔嗒咔嗒",kind="sfx",box=ref,font="黑体",size=53)
        call(dict(page=1,erase=[],layers=[row]),"letter")
        actual=review.read(self.main,"工程/001.json")["measurement"]["directions"][0]
        self.assertEqual(actual["spacing"],1.)
        for (u,v),g in zip(actual["centres"],actual["placed"],strict=True):
            x,y,a,b=g["box"]
            self.assertAlmostEqual(x+(a-1)*.5,u,delta=1.1)
            self.assertAlmostEqual(y+(b-1)*.5,v,delta=1.1)
        # Deliberately move the destination box. Source geometry must not snap it back.
        row["box"]=[104,120,360,200]
        call(dict(page=1,erase=[],layers=[row]),"letter")
        moved=review.read(self.main,"工程/001.json")["measurement"]["directions"][0]
        self.assertGreater(moved["placed"][0]["box"][1]-actual["placed"][0]["box"][1],18)
        # Shorter translation. A common pose remains meaningful without a reading axis.
        row.update(box=ref,text="咚")
        call(dict(page=1,erase=[],layers=[row]),"letter")
        one=review.read(self.main,"工程/001.json")["measurement"]["directions"][0]
        self.assertAlmostEqual(one["appliedAngle"],21,delta=3.)

    def test_ink_flats_rulings_screen_and_outline(self):
        from PIL import ImageFilter,ImageDraw,ImageChops
        import ink_flow
        import numpy as np
        im=Image.new("RGB",(490,395),"white")
        for i,c in enumerate("ドキドキ"):
            self._flow_ink(im,c,110+i*81,210-i*31,0,58)
        cfg=[dict(sourceBox=[67,73,330,172],sourceKana="ドキドキ")]
        lock=Image.new('L',im.size)
        for style in ['ruling','diagonal','screen']:
            copy=im.copy()
            if style=='screen':
                y,x=np.indices(im.size[::-1])
                tones=np.where((x%5-2)**2+(y%5-2)**2<=1,0,255).astype('uint8')
                copy=ImageChops.darker(im,Image.fromarray(tones).convert('RGB'))
            else:
                points=(180,0,180,390) if style=='ruling' else (30,56,433,272)
                ImageDraw.Draw(copy).line(points,fill=(0,0,0),width=2)
            saved=copy.tobytes()
            obs=ink_flow.analyse(None,copy,lock,cfg,{},probe=True)[1]
            self.assertTrue(obs["reliable"],(style,obs))
            self.assertAlmostEqual(obs["angle"],21,delta=6.)
            self.assertFalse(obs["vertical"])
            self.assertEqual(saved,copy.tobytes())
        single=Image.new("L",(250,250),255)
        self._flow_ink(single,"ポ",126,131,-25,77)
        stroke=np.asarray(single.filter(ImageFilter.MinFilter(5)))<128
        inside=np.asarray(single)<128
        pose=ink_flow._candidate(stroke & ~inside,"ポ",())
        self.assertTrue(pose['reliable'],pose)
        self.assertAlmostEqual(pose['angle'],-25,delta=4.)
        self.assertFalse(ink_flow._candidate(stroke,"ー",())["reliable"])

    def test_ink_manual_override_and_uncertain_input(self):
        im=Image.new("RGB",(340,350),"white")
        ref=self._flow_ink(im,"ポ",135,169,-25,77)
        w=self._flow_book(im)
        def call(row):return w.use("letter",self.f,json.dumps(dict(page=1,erase=[],layers=[row])))
        row=dict(sourceBox=ref,sourceKana="ポ",text="啵",kind="sfx",box=[43,64,200,205],
                 font="黑体",size=61,angle=18,flow="manual")
        self.assertIn("核对译字角度",call(row))
        obs=review.read(self.main,"工程/001.json")["measurement"]["directions"][0]
        self.assertAlmostEqual(obs["angle"],-25,delta=4)
        self.assertEqual(obs["appliedAngle"],18)
        row.update(sourceBox=[22,20,83,63],flow="auto")
        self.assertIn("保留指定排法",call(row))
        obs=review.read(self.main,"工程/001.json")["measurement"]["directions"][0]
        self.assertFalse(obs["reliable"])
        self.assertEqual(obs["appliedAngle"],18)

    def test_mixed_sfx_and_speech_reuse_tracks_actual_direction(self):
        im=Image.new("RGB",(480,380),"white")
        for y in (90,150):self._flow_ink(im,"日",270,y)
        w=self._flow_book(im)
        speech=dict(sourceBox=[230,52,82,138],kind="speech",text="左右",box=[235,54,85,154],size=32,font="黑体")
        sound=dict(kind="拟声词",text="咚",box=[25,110,88,110],font="黑体",size=42)
        def render():w.use("letter",self.f,json.dumps(dict(page=1,erase=[],layers=[speech,sound])))
        render()
        self.assertTrue(review.read(self.main,"工程/001.json")["measurement"]["directions"])
        for role in review.ROLES:self.review_page(role,1)
        speech["box"][0]+=4
        render()
        self.assertEqual(self.waiting(),["版面校对"])
        sound["box"][0]+=3
        render()
        self.assertEqual(self.waiting(),list(review.ROLES))
        sound["box"][0]-=3
        speech["vertical"]=False
        render()
        self.assertEqual(self.waiting(),list(review.ROLES))
    def test_ink_speech_actual_rows_and_review(self):
        im=Image.new("RGB",(480,380),"white")
        for i in range(4):
            self._flow_ink(im,"明",73+i*65,80)
            self._flow_ink(im,"日",73+i*65,132)
        w=self._flow_book(im)
        rect=[34,39,280,134]
        plain=dict(sourceBox=rect,kind="speech")
        def call(d,op="measure"):return w.use(op,self.f,json.dumps(d))
        evidence=json.loads(call(dict(page=1,directions=[plain])))["directions"][0]
        self.assertTrue(evidence["vertical"])
        self.assertEqual(evidence["lanes"],4)
        # Both declarations agree with one another but disagree with the actual scan.
        row=dict(**plain,vertical=False,sourceVertical=False,text="测试",box=rect,font="黑体",size=38)
        data=dict(page=1,erase=[],layers=[row])
        self.assertIn("译文横竖不同",call(data))
        call(data,"letter")
        reviewer=self.reviewer("版面校对")
        reviewer.use("blind","1","")
        reviewer.use("compare","1","右上有一段横排文字，周围留有空白。")
        self.assertIn("原图墨迹显示竖排",reviewer.use("signals","1",""))
        self.assertTrue(reviewer.use("spot","1","next").startswith("data:image/jpeg"))

    def test_chief_can_take_over_a_returned_page_but_cannot_sign_reviews(self):
        w,worker=self.direct_tools()
        worker.use("letter",self.f,json.dumps(dict(page=1,erase=[],layers=[
            dict(text="甲",font="黑体",size=18,box=[30,20,56,105])])))
        for role in ("原文校对","版面校对"):self.review_page(role,1)
        def plan():return json.loads(w.use("review_plan","","[1]"))
        self.assertFalse(any(r["pages"] for r in plan().values()))
        for native in (False,True):
            if native:w.native_scope()
            current=json.loads(w.use("measure",self.f,'{"page":1,"inspect":true}'))
            revised="丙" if native else "乙"
            edit=json.dumps(dict(page=1,base=current["base"],patch={"layers":{"1":{"text":revised}}}))
            project=self.w/"工程/001.json"
            original=project.read_bytes()
            self.assertIn("未写入",w.use("measure",self.f,edit))
            self.assertEqual(project.read_bytes(),original)
            w.use("letter",self.f,edit)
            self.assertEqual(json.loads(project.read_bytes())["layers"][0]["text"],revised)
            self.assertEqual([r["pages"] for r in plan().values()],[[1],[1]])
            with self.assertRaisesRegex(review.ReviewError,"变化"):w.use("letter",self.f,edit)
            with self.assertRaisesRegex(review.ReviewError,"正文页序"):w.use("letter","原稿/002.jpg",edit)
            with self.assertRaises(wt.Denied):w.use("record","1","{}")
        w.use("keep","原稿/002.jpg",'{"page":2}')
        with self.assertRaisesRegex(review.ReviewError,"保留"):
            w.use("letter","原稿/002.jpg",'{"page":2,"erase":[],"layers":[]}')
    def test_minimal_letter_edits(self):
        import local_letter,letter_guard
        from unittest.mock import patch
        w,worker=self.direct_tools()
        cfg=dict(page=1,erase=[],layers=[dict(text="甲",font="黑体",size=18,box=[30,20,56,105]),
                                         dict(text="乙",font="黑体",size=18,box=[160,30,65,105])])
        def ask(v,op="measure"):return worker.use(op,self.f,json.dumps(v))
        def snapshot():return json.loads(ask(dict(page=1,inspect=True)))
        with self.assertRaisesRegex(review.ReviewError,"先用 letter"):snapshot()
        ask(cfg,"letter")
        project=self.w/"工程/001.json"
        first=project.read_bytes()
        state=snapshot()
        self.assertEqual(state["layers"]["1"]["text"],"甲")
        self.assertEqual(state["count"],dict(layers=2,erase=0,protect=0))
        edit=dict(page=1,base=state["base"],patch=dict(layers={"2":dict(text="丙",size=19)}))
        self.assertIn("未写入",ask(edit))
        self.assertEqual(project.read_bytes(),first)
        with self.assertRaisesRegex(review.ReviewError,"第1页|本页|变化"):
            ask(dict(edit,base="stale"),"letter")
        with self.assertRaisesRegex(review.ReviewError,"文字层"):
            ask(dict(edit,patch=dict(layers={"1":dict(source="原稿/002.jpg")})),"letter")
        for bad in ["0","3","-1","01","1.0",""]: 
            with self.assertRaisesRegex(review.ReviewError,"共 2 项"):ask(dict(edit,patch=dict(layers={bad:dict(text="丁")})),"letter")
        with self.assertRaisesRegex(review.ReviewError,"越界"):ask(dict(edit,patch=dict(layers={"2":dict(box=[0,0,1,1])})),"letter")
        self.assertEqual(project.read_bytes(),first)
        self.assertIn("局部修改",ask(edit,"letter"))
        after=json.loads(project.read_bytes())
        self.assertEqual(after["layers"][0],cfg["layers"][0])
        self.assertEqual(after["layers"][1],{**cfg["layers"][1],"size":19,"text":"丙"})
        self.assertNotIn("patch",after)
        self.assertNotIn("base",after)
        with self.assertRaisesRegex(review.ReviewError,"已变化"):ask(edit,"letter")
        edit["base"]=snapshot()["base"]
        with self.assertRaisesRegex(review.ReviewError,"没有变化"):ask(edit,"letter")
        self.assertEqual(json.loads(w.use("measure",self.f,json.dumps(dict(page=1,inspect=True)))),snapshot())
        with self.assertRaises(wt.Denied):
            wt.Workspace(self.w,"初译",[self.f]).use("measure",self.f,json.dumps(dict(page=1,inspect=True)))
        with self.assertRaises((wt.Denied,review.ReviewError)):
            wt.Workspace(self.w,"嵌字",["原稿/002.jpg"]).use("measure",self.f,json.dumps(dict(page=1,inspect=True)))
        self.assertIn("inspect",worker.use("read","流程/嵌字入口.md",""))
        self.assertNotIn("inspect",worker.use("read","流程/初译入口.md",""))
        edit["patch"]={"protect":{"+":[[257,250,24,21]]},"erase":{"+":[[70,210,22,40]]}}
        def race(im,mask):
            project.write_bytes(first+b"\n")
            return im.copy()
        with patch.object(local_letter,"inpaint",side_effect=race):
            with self.assertRaisesRegex(review.ReviewError,"已变化"):ask(edit,"letter")
        self.assertEqual(project.read_bytes(),first+b"\n")
        edit["base"]=snapshot()["base"]
        with patch.object(local_letter,"inpaint",side_effect=lambda im,mask:im.copy()):ask(edit,"letter")
        shot=snapshot()
        self.assertEqual(shot["erase"]["1"],[70,210,22,40])
        self.assertEqual(shot["protect"]["1"],[257,250,24,21])
        msg=dict(page=1,base=shot["base"],patch={"erase":{"1":[270,300,40,40]}})
        with self.assertRaisesRegex(review.ReviewError,"超出原图"):ask(msg)
        changed=review.read(w,"工程/001.json")
        changed["layers"]*=10
        review.save(w,"工程/001.json",changed)
        one=snapshot()
        self.assertEqual(one["next"],17)
        two=json.loads(ask(dict(page=1,inspect=True,start=one["next"])))
        self.assertEqual(len(two["layers"]),4)
        self.assertEqual(two["base"],one["base"])
        self.assertNotIn("next",two)

    def test_letter_has_specifics(self):
        _,worker=self.direct_tools()
        data=dict(page=1,erase=[],layers=[
            dict(box=[272,20,80,90],size=16,font="黑体",text="甲"),
            dict(box=[5,10,55,50],size=0,font="黑体",text="乙")])
        def send():return worker.use("letter",self.f,json.dumps(data))
        with self.assertRaisesRegex(review.ReviewError,"框1.*原图 300×320.*框2.*size"):send()
        for a in data["layers"]:a.update(box=[5,5,3,4],size=28)
        with self.assertRaisesRegex(review.ReviewError,"框1 越界.*框2 越界"):send()
        self.assertFalse((self.w/"工程/001.json").exists())
        data["layers"][0].update(color="invalid",vertical="False")
        with self.assertRaisesRegex(review.ReviewError,"color.*vertical"):send()
        data.update(layers=[dict(text="一",size=18,font="黑体",box=[20,20,60,70],safe=[[1,2]])])
        with self.assertRaisesRegex(review.ReviewError,"框1.*safe"):send()
        with self.assertRaisesRegex(review.ReviewError,"第1行第"):worker.use("letter",self.f,"{")
    def test_reuse_regions(self):
        import letter_guard as guard, local_letter, hashlib
        from PIL import ImageDraw
        _,worker=self.direct_tools()
        model=self.base/"weights.file";model.write_bytes(b"synthetic")
        size=1347,689
        Image.new("RGB",size,"white").save(self.w/self.f)
        im=worker.image(self.f)
        calls=[]
        def painter(image,mask,carry=None):
            out,todo=guard.split_clean(image,mask,carry)
            calls.append([r[:2] for r,c in todo])
            for rect,context in todo:
                # The fill depends on every mask pixel in the patch including its margin.
                sig=hashlib.sha256(mask.crop(context).tobytes()).digest()
                out.paste(tuple(sig[:3]),rect,mask.crop(rect))
            return out
        def calc(points):
            mask=Image.new("L",size)
            d=ImageDraw.Draw(mask)
            for a,b in points:d.rectangle((a,b,a+12,b+10),fill=255)
            exp=painter(im,mask)
            calls.clear()
            clean,sig,reused=guard.clean_copy(worker,self.f,im,mask,1,painter,model)
            self.assertEqual(clean.tobytes(),exp.tobytes())
            if not reused:
                data=local_letter.encode(clean)
                worker.out("工程/001-clean.png",data)
                guard.mark_clean(worker,sig,data)
            return calls.copy()
        four=[(45,42),(775,47),(1188,93),(40,637)]
        self.assertEqual(calc(four),[[(0,0),(512,0),(1024,0),(0,512)]])
        self.assertEqual(calc(four),[])
        # A change to the middle of a tile invalidates just that tile.
        self.assertEqual(calc(four+[(752,108)]),[[(512,0)]])
        # A shared context invalidates the two neighbouring tiles.
        self.assertEqual(calc(four+[(457,120)]),[[(0,0),(512,0)]])
        # A removed interior region must show the original, never the old background.
        self.assertEqual(calc(four[:2]+[(457,120)]),[[]])
        # A shared corner invalidates all occupied adjacent regions.
        self.assertEqual(calc(four+[(500,508)]),[[(0,0),(512,0),(1024,0),(0,512),(512,512)]])
        (self.w/"工程/001-clean.png").write_bytes(b"tampered")
        self.assertEqual(calc(four),[[(0,0),(512,0),(1024,0),(0,512)]])
        model.write_bytes(b"changed-weights")
        self.assertEqual(calc(four[:2]),[[(0,0),(512,0)]])
        self.assertFalse(guard.region_marks(Image.new("L",size)))
        self.assertEqual(local_letter.inpaint(im,Image.new("L",size)).tobytes(),im.tobytes())

    def test_letter_clean_cache(self):
        from unittest.mock import patch
        import local_letter
        w,worker=self.direct_tools()
        model=self.base/"weights.stub";model.write_bytes(b"dry-run")
        layer=dict(box=[20,30,72,114],size=18,font="黑体",text="甲")
        cfg=dict(page=1,erase=[[22,30,13,14]],layers=[layer])
        def send():return worker.use("letter",self.f,json.dumps(cfg))
        with patch.object(local_letter,"WEIGHTS",model),patch.object(local_letter,"inpaint",side_effect=lambda i,m:i.copy()) as heavy:
            self.assertNotIn("沿用",send())
            layer["text"]="乙"
            self.assertIn("沿用",send())
            self.assertEqual(heavy.call_count,1)
            cfg["erase"][0][1]+=1
            self.assertNotIn("沿用",send())
            (self.w/"工程/001-clean.png").write_bytes(b"tampered")
            self.assertNotIn("沿用",send())
            model.write_bytes(b"new")
            self.assertNotIn("沿用",send())
            Image.new("RGB",(300,320),"yellow").save(self.w/self.f)
            self.assertNotIn("沿用",send())
            self.assertEqual(heavy.call_count,5)
            self.assertFalse(w.allowed("校对台账/清底复用/001.json",True))
            self.assertFalse(worker.allowed("校对台账/清底复用/001.json",True))
    def test_authorized_fonts(self):
        import desk_access as a, workspace_fonts
        from unittest.mock import patch
        w,worker=self.direct_tools()
        lib=self.base/"extra-fonts"
        lib.mkdir()
        folders=[self.base/("source-"+n) for n in ("A","B")]
        for d in folders:d.mkdir()
        for d,f in zip(folders,("simhei.ttf","simkai.ttf")):shutil.copyfile(self.w/"字体"/f,d/f)
        shutil.copyfile(folders[0]/"simhei.ttf",folders[1]/"duplicate.ttf")
        (folders[0]/"unrelated.txt").write_text("not a font")
        local=dict(version=1,job="",folders=[dict(path=str(f),target=str(f)) for f in folders])
        with patch.object(a,"library",return_value=lib):
            self.assertIsNone(a.directory_query(w,str(folders[0]),wt.FONTS))
            (lib/"字体来源.json").write_text(json.dumps(local),encoding="utf-8")
            available=worker.use("list",str(folders[0]),"")
            self.assertIn("simhei.ttf",available)
            self.assertNotIn("unrelated.txt",available)
            self.assertIn("simkai.ttf",w.use("list",str(folders[1]),""))
            with self.assertRaises((review.ReviewError,wt.Denied)):
                worker.use("read",str(folders[0]/"unrelated.txt"),"")
            local["folders"][1]["target"]=str(folders[0])
            (lib/"字体来源.json").write_text(json.dumps(local),encoding="utf8")
            self.assertIsNone(a.directory_query(w,str(folders[1]),wt.FONTS))
            self.assertIsNone(a.directory_query(wt.Workspace(self.w,"初译"),str(folders[0]),wt.FONTS))
            (lib/"字体来源.json").write_text("{}",encoding="utf8")
            self.assertIsNone(a.directory_query(w,str(folders[0]),wt.FONTS))

    def test_two_batches_are_separate(self):
        w,_=self.direct_tools()
        w.use("write","译稿/1.md","稿一")
        w.use("write","译稿/2.md","稿二")
        raw=[[self.f,"译稿/1.md"],["原稿/002.jpg","译稿/2.md"]]
        def scope(lists):return json.loads(w.use("split_scope","",json.dumps(lists)))
        plans=scope(raw)
        self.assertEqual(plans[1]["pages"],["002"])
        self.assertIn("300×320",plans[0]["meta"][0])
        with self.assertRaisesRegex(review.ReviewError,"重叠"):scope([raw[0],raw[0]])
        with self.assertRaisesRegex(review.ReviewError,"定稿"):scope([raw[0],[raw[1][0]]])
        with self.assertRaisesRegex(review.ReviewError,"本批正文页"):scope([raw[0]+["流程/工具.md"],raw[1]])
        brief=w.use("read","流程/嵌字入口.md","")
        self.assertIn("## 本岗工具",brief)
        self.assertIn("开工先通读 流程/references/清底与嵌字.md",brief)
        self.assertNotIn("## 共轭对话框与字号",brief)
        self.assertIn("## 本岗工具",w.use("read","流程/初译入口.md",""))
        self.assertNotIn("资料附页",w.use("read","流程/初译入口.md",""))
        branches=["回稿/嵌字/批次-"+val*32 for val in ("a","b")]
        a,b=(wt.Workspace(self.w,"嵌字",files+[folder],"c"*32) for folder,files in zip(branches,raw))
        handbook="流程/references/清底与嵌字.md"
        for letterer in (a,b):
            self.assertEqual(letterer.use("read",handbook,""),(self.w/handbook).read_text(encoding="utf-8-sig"))
        one,two=[f+"/交稿.md" for f in branches]
        a.use("write",one,"A")
        b.use("write",two,"B")
        self.assertEqual(w.use("read",one,""),"A")
        self.assertEqual(w.use("read",two,""),"B")
        self.assertFalse(a.allowed(two))
        self.assertFalse(b.allowed(self.f))
        self.assertFalse(b.allowed("工程/001.json"))
        with self.assertRaises(wt.Denied):a.use("write",two,"bad")
        with self.assertRaises(review.ReviewError):a.use("specimen","example.html","{}")
        with self.assertRaises(review.ReviewError):b.use("read","译稿/1.md","")
        with self.assertRaises(review.ReviewError):b.use("letter",raw[1][0],'{"page":1,"erase":[],"layers":[]}')
        a.use("letter",self.f,'{"page":1,"erase":[],"layers":[]}')
        b.use("letter",raw[1][0],'{"page":2,"erase":[],"layers":[]}')
        self.assertTrue((self.w/"交付/zh-cn/002.jpg").is_file())
        self.assertFalse(b.allowed("交付/zh-cn/001.jpg"))

    def test_review_regions_are_scoped_closeups(self):
        import base64,io,review_zoom
        w,worker=self.direct_tools()
        worker.use("letter",self.f,'{"page":1,"erase":[],"layers":[]}')
        req='{"region":"右上"}'
        self.assertEqual(review_zoom.region_box("右下",(5,7)),[2,3,3,4])
        self.assertEqual(review_zoom.region_box("居中",(300,320)),[75,80,150,160])
        self.assertEqual(review_zoom.region_box("左上",(1,1)),[0,0,1,1])
        for allowed in review_zoom._REGIONS:
            x,y,a,b=review_zoom.region_box(allowed,(1201,1693))
            self.assertTrue(0<=x<x+a<=1201 and 0<=y<y+b<=1693)
        with self.assertRaises(review.ReviewError):worker.use("view",self.f,req)
        for role,hidden in (("原文校对","成图"),("版面校对","原稿")):
            a=self.reviewer(role)
            with self.assertRaisesRegex(review.ReviewError,"blind"):a.use("view","001",req)
            a.use("blind","1","")
            for bad in ('{"region":"左上","box":[]}','{"region":null}','{"region":"右上","also":["002.jpg"]}','{"region":[]}','{"region":"远处"}'):
                with self.assertRaisesRegex(review.ReviewError,"region"):a.use("view","1",bad)
            with self.assertRaisesRegex(review.ReviewError,"compare"):a.use("view","001/"+hidden,req)
            with self.assertRaises(review.ReviewError):a.use("view","002",req)
            img=a.use("view","1",req)
            with Image.open(io.BytesIO(base64.b64decode(img.split(",",1)[1]))) as pic:
                self.assertEqual(pic.size,(150,160))
            self.assertEqual(img,a.use("view","1",'{"box":[150,0,150,160]}'))
            a.use("compare","1","画面中央上半部没有文字")
            self.assertTrue(a.use("view","001/"+hidden,req).startswith("data:image/jpeg"))
            self.assertTrue(a.use("view","001/清底",req).startswith("data:image/jpeg"))
        self.assertIn("region", (self.w/"流程/references/独立校对.md").read_text(encoding="utf-8-sig"))
    def test_blind_side_only_and_validated_receipts(self):
        w,worker=self.direct_tools()
        worker.use("letter",self.f,'{"page":1,"erase":[],"layers":[]}')
        for role,visible,hidden in (("版面校对","成图","原稿"),("原文校对","原稿","成图")):
            a=self.reviewer(role)
            self.assertEqual("300x320",a.use("size","1",""))
            with self.assertRaisesRegex(review.ReviewError,"blind"):a.use("view","001","")
            a.use("blind","001","")
            self.assertTrue(a.use("view","1",'{"box":[2,1,112,111]}').startswith("data:image/jpeg"))
            self.assertTrue(a.use("view","001/"+visible,"").startswith("data:image/jpeg"))
            with self.assertRaisesRegex(review.ReviewError,"最大宽高为 10×20"):a.use("view","001",'{"box":[290,300,22,50]}')
            with self.assertRaisesRegex(review.ReviewError,"compare"):a.use("view","001/"+hidden,"")
            with self.assertRaisesRegex(review.ReviewError,"compare"):a.use("read","工程/001.json","")
            with self.assertRaisesRegex(review.ReviewError,"compare"):a.use("view","001/清底","")
            with self.assertRaises(review.ReviewError):a.use("view","002","")
            with self.assertRaises(review.ReviewError):a.use("size","002","")
            a.use("compare","1","左侧图版底色单一，留白很多")
            self.assertTrue(a.use("view","001/"+hidden,"").startswith("data:image/jpeg"))
            self.assertTrue(a.use("view","001/清底","").startswith("data:image/jpeg"))
            path=self.w/"工程/001.json"
            before=path.read_bytes()
            try:
                path.write_bytes(before+b" ")
                self.assertTrue(a.use("view","001/"+visible,"").startswith("data:image/jpeg"))
                changed=json.loads(before)
                changed["protect"]=[[1,1,20,30]]
                path.write_text(json.dumps(changed),encoding="utf8")
                with self.assertRaisesRegex(review.ReviewError,"有变"):a.use("view","001/"+visible,"")
            finally:path.write_bytes(before)
    def test_inspections_cover_distinct_locations(self):
        w,worker=self.direct_tools()
        worker.use("letter",self.f,json.dumps(dict(page=1,erase=[],layers=[
            dict(font="黑体",text="字",size=24,box=[x,y,36,40],safe=[x,y,3,4])
            for x,y in ((10,12),(226,5),(10,215),(230,230))])))
        a=self.reviewer("版面校对")
        a.use("blind","1","");a.use("compare","1","此页四个角落有文字")
        self.assertIn("可选放大 1,2,3,4",a.use("signals","1",""))
        clean=json.dumps(dict(checked="左上竖排未压到周边线条",issues=[]))
        for bad in ("0","9999","[-3,30,50,50]",'{"ids":[-1]}'):
            with self.assertRaises(review.ReviewError):a.use("spot","1",bad)
        a.use("spot","1","[100,100,30,30]")
        self.assertIn("待核 0 项",a.use("record","1",clean))
        receipt=review.read(w,review.receipt("版面校对","001"))
        self.assertEqual(len(receipt["alerts"]),4)
        self.assertFalse(receipt["issues"])
        self.assertTrue(a.use("spot","1","next").startswith("data:image/jpeg"))
        self.assertIn("待核 0 项",a.use("record","1",clean))
        a.use("spot","1","next")
        a.use("record","1",clean)
        receipt=review.read(w,review.receipt("版面校对","001"))
        self.assertGreaterEqual(len(receipt["seen"]),4)

    def test_small_outline_preservation(self):
        import numpy as np, ornaments
        ink=np.zeros((36,80),bool)
        shape=["..###....###..",".#...#..#...#.","#.....##.....#",
               "#............#","#............#",".#..........#.",
               "..#........#..","...#......#...","....#....#....",
               ".....#..#.....","......##......"]
        ink[8:19,6:20]=np.array([list(a) for a in shape])=="#"
        ink[10:21,45:56]=True
        ink[11:20,46:55]=False
        selected=np.ones_like(ink)
        self.assertEqual(list(ornaments.touched(ink,selected)),[((6,8,20,19),30)])
        selected[8:19,6:20]=False
        self.assertEqual(list(ornaments.touched(ink,selected)),[])
        selected[18,6:20]=True
        self.assertEqual(list(ornaments.touched(ink,selected)),[])
    def test_real_metrics_before_cleanup(self):
        from unittest.mock import patch
        w,worker=self.direct_tools()
        layer=dict(box=[60,60,64,92],font="黑体",size=20,text="一二三四五六")
        cfg=dict(page=1,erase=[[60,60,65,50]],layers=[layer])
        def ask():return worker.use("measure",self.f,json.dumps(cfg))
        with patch.object(wt.access,"catalog",side_effect=AssertionError("unnecessary directory scan")),patch("local_letter.inpaint",side_effect=AssertionError("unnecessary inpaint")):
            self.assertIn("实测同字号可分 2 列",ask())
            layer.update(text="一二三\n四五六")
            self.assertIn("含描边",ask())
            layer.update(text="\U000F1001")
            with self.assertRaisesRegex(review.ReviewError,"U\\+F1001"):ask()
        self.assertFalse((self.w/"工程/001.json").exists())
        self.assertFalse((self.w/"交付/zh-cn/001.jpg").exists())
        with self.assertRaisesRegex(review.ReviewError,r"U\+F1001"):w.use("measure",self.f,json.dumps(cfg))
        with self.assertRaises(wt.Denied):
            wt.Workspace(self.w,"初译",[self.f]).use("measure",self.f,json.dumps(cfg))
    def test_clip_warning_and_evidence(self):
        from unittest.mock import patch
        from PIL import ImageDraw
        import local_letter
        w,worker=self.direct_tools()
        im=Image.new("RGB",(300,320),"white")
        d=ImageDraw.Draw(im)
        for y in (38,68,98,128,158,188):
            d.rectangle((132,y,149,y+20),outline="black",width=3)
            d.line((134,y+10,149,y+10),fill="black",width=3)
        im.save(self.w/self.f,quality=100)
        cfg=dict(page=1,erase=[[125,65,19,108]],layers=[
            dict(text="示例",box=[115,58,55,156],font="黑体",size=23,sourceSize=2,sourceBox=[126,30,30,188])])
        def clean(i,m):
            out=i.copy();out.paste("white",(0,0,*i.size),m);return out
        with patch.object(local_letter,"inpaint",side_effect=clean):
            self.assertIn("横切",worker.use("measure",self.f,json.dumps(cfg)))
            self.assertIn("跨擦除边界",worker.use("letter",self.f,json.dumps(cfg)))
        found=review.read(w,"工程/001.json")["measurement"]["alerts"]
        codes={x["code"] for x in found}
        self.assertTrue({"cut","tails","units","uncovered"}<=codes,codes)
        lab=self.reviewer("版面校对")
        lab.use("blind","1","");lab.use("compare","1","中间只有一列文字，周围留白")
        # A critical detector flag alone is neither a mandatory zoom nor a defect.
        self.assertIn("待核 0 项",lab.use("record","1",json.dumps(dict(checked="关字图中保留了相邻画面笔画，右侧是否为拟声仍存疑",issues=[]))))
        saved=review.read(w,review.receipt("版面校对","001"))
        self.assertFalse(saved["zoom"])
        self.assertTrue(any(d.get("critical") for d in saved["alerts"]))
        self.assertIn("右侧是否为拟声仍存疑",w.use("reviews","","[1]"))
        self.assertNotIn("001待修",w.use("reviews","",""))
        self.assertIn("可选放大",lab.use("signals","1",""))
        issue=dict(at="中间竖排",problem="首尾仍残留文字",fix="重测原字范围")
        lab.use("record","1",json.dumps(dict(checked="首尾各一个字都在清底框以外",issues=[issue])))
        self.assertIn("001待修",w.use("reviews","",""))
        cfg["erase"]=[[124,33,35,181]]
        cfg["layers"][0]["sourceSize"]=22
        with patch.object(local_letter,"inpaint",side_effect=clean):worker.use("letter",self.f,json.dumps(cfg))
        alerts=review.read(w,"工程/001.json")["measurement"]["alerts"]
        self.assertFalse(any(d["code"] in ("cut","tails","uncovered","units") for d in alerts))
        self.assertIn("001已改",w.use("reviews","",""))
    def test_protected_asset_survives_full_erase(self):
        from unittest.mock import patch
        from PIL import ImageDraw
        import local_letter
        w,worker=self.direct_tools()
        im=Image.new("RGB",(300,320),"white")
        d=ImageDraw.Draw(im);d.rectangle((74,150,94,174),fill="black")
        im.save(self.w/self.f,quality=100)
        def clean(i,m):
            out=i.copy();out.paste("white",(0,0,*i.size),m);return out
        cfg=dict(page=1,erase=[[63,40,70,172]],protect=[[70,140,35,50]],layers=[
             dict(text="示例",box=[65,50,50,70],font="黑体",size=22)])
        with patch.object(local_letter,"inpaint",side_effect=clean):
            worker.use("letter",self.f,json.dumps(cfg))
            self.assertEqual(w.image("工程/001-clean.png").getpixel((80,152)),(0,0,0))
            cfg["layers"][0]["box"]=[65,130,48,62]
            with self.assertRaisesRegex(review.ReviewError,"protect"):worker.use("letter",self.f,json.dumps(cfg))
    def test_sfx_ink_and_ornament_are_checked_before_rendering(self):
        from PIL import ImageDraw,ImageOps
        import plate_guard,fit_hint
        src=Image.new("L",(300,245),255)
        d=ImageDraw.Draw(src)
        d.rectangle((97,72,120,111),fill=0)
        d.ellipse((130,88,150,108),outline=0,width=3)
        d.line((159,20,159,160),fill=0,width=3)
        cfg=dict(erase=[[90,68,63,48]],layers=[
            dict(kind="sfx",text="声",box=[100,65,80,50],size=29,sourceBox=[96,70,27,44])])
        tiles=[(Image.new("L",(32,25),255),135,72)]
        for image in (src,ImageOps.invert(src)):
            mask,locked=plate_guard.union_erase(cfg,image.size)
            notes,_=plate_guard.check_plate(image,image,cfg,tiles,mask,locked)
            self.assertEqual({"sfx_ink","sfx_erase"},{v["code"] for v in notes if v["code"].startswith("sfx_")})
            self.assertIn("原字框外笔画","".join(fit_hint.preflight(image,mask,cfg,tiles)))
            self.assertIn("压到保留线条","".join(fit_hint.preflight(image,mask,cfg,tiles)))
        cfg['protect']=[[129,85,23,26]]
        mask,locked=plate_guard.union_erase(cfg,src.size)
        with self.assertRaisesRegex(review.ReviewError,"protect"):plate_guard.protected(locked,tiles)
        # A transparent margin in the tile may touch an illustration without laying ink on it.
        small=Image.new("L",(75,32),0)
        small.paste(255,(3,2,19,27))
        shifted=[(small,97,72)]
        plate_guard.protected(locked,shifted)
        notes,_=plate_guard.check_plate(src,src,cfg,shifted,mask,locked)
        self.assertFalse([v for v in notes if v["code"].startswith("sfx_")],notes)
        cfg.pop("protect")
        cfg["layers"].append(dict(kind="sfx",text="另",box=[129,85,23,26],sourceBox=[129,85,23,26],size=17))
        grouped=shifted+[(Image.new("L",(13,16),255),131,90)]
        mask,locked=plate_guard.union_erase(cfg,src.size)
        notes,_=plate_guard.check_plate(src,src,cfg,grouped,mask,locked)
        self.assertFalse([v for v in notes if v["code"].startswith("sfx_")],notes)
    def test_closed_balloon_center_and_margin(self):
        from PIL import ImageDraw
        import plate_guard
        size=(300,405)
        plate=Image.new("RGB",size,"white")
        ImageDraw.Draw(plate).ellipse([40,15,260,385],outline="black",width=3)
        src=plate.copy()
        d=ImageDraw.Draw(src)
        for pos in range(110,295,30):d.rectangle([139,pos,161,pos+19],fill="black")
        cfg=dict(erase=[[135,100,40,218]],layers=[dict(text="示例",box=[125,230,50,154],size=29)])
        mask,lock=plate_guard.union_erase(cfg,size)
        alpha=Image.new("L",(30,141),255)
        notes,regions=plate_guard.check_plate(src,plate,cfg,[(alpha,135,235)],mask,lock)
        self.assertEqual(len(regions),1)
        self.assertTrue({"bubble_center","tight"}<={v["code"] for v in notes},notes)
        cfg["layers"][0].update(box=[125,110,50,180])
        notes,regions=plate_guard.check_plate(src,plate,cfg,[(alpha,135,131)],mask,lock)
        self.assertFalse({"bubble_center","tight"}&{v["code"] for v in notes},notes)
        white=Image.new("RGB",size,"white")
        _,unbounded=plate_guard.check_plate(src,white,cfg,[(alpha,135,131)],mask,lock)
        self.assertEqual(unbounded,[])

    def test_keep(self):
        data='{"page":2}'
        name=self.main.use("keep","原稿/002.jpg",data)
        self.assertEqual(name,"交付/zh-cn/002.jpg")
        self.assertEqual((self.w/name).read_bytes(),(self.w/"原稿/002.jpg").read_bytes())
        self.main.use("keep","原稿/002.jpg",data)
        with self.assertRaises((wt.Denied,review.ReviewError)):self.main.use("keep","../002.jpg",data)
        with self.assertRaises((wt.Denied,review.ReviewError)):wt.Workspace(self.w,"初译",[self.f]).use("keep",self.f,data)
        with self.assertRaises((wt.Denied,review.ReviewError)):
            wt.Workspace(self.w,"嵌字",["原稿/002.jpg"]).use("letter","原稿/002.jpg",'{"page":2,"erase":[],"layers":[]}')
        (self.w/name).write_bytes(b"edited")
        with self.assertRaises((wt.Denied,review.ReviewError)):
            self.main.use("package","",'{"title":"样书","count":2}')
        with self.assertRaises((wt.Denied,review.ReviewError)):self.main.use("keep","原稿/002.jpg",data)
    def reviewer(self,role,pages=(1,)):
        from uuid import uuid4
        authorized=json.loads(self.main.use("review_scope","",json.dumps(list(pages))))
        return wt.Workspace(self.w,role,authorized,uuid4().hex)
    def review_page(self,role,n,issues=None,reason="",pages=None):
        n=str(n)
        worker=self.reviewer(role,pages or [int(n)])
        self.assertTrue(worker.use("blind",n,"").startswith("data:image/jpeg"))
        self.assertTrue(worker.use("compare",n,"右上第一格没有对白，底色偏浅").startswith("data:image/jpeg"))
        hints=worker.use("signals",n,"")
        if role=="版面校对" and hints.startswith("1."):
            self.assertTrue(worker.use("spot",n,"1").startswith("data:image/jpeg"))
            reason=reason or "第一框上沿是原有轮廓，和印字未接触"
        result=dict(checked="两版左上和下边缘均没有丢失内容",issues=issues or [],reason=reason)
        return worker.use("record",n,json.dumps(result))
    def test_short_visual_feedback_without_prescribing_the_fix(self):
        self.main.use("keep",self.f,'{"page":1}')
        actor=self.reviewer("原文校对")
        actor.use("blind","1","")
        actor.use("compare","1","右上漏字")
        with self.assertRaises(review.ReviewError):actor.use("record","1",'{"issues":[]}')
        with self.assertRaises(review.ReviewError):actor.use("record","1",'{"issues":[{"at":"右上"}]}')
        actor.use("record","1",json.dumps({"issues":[{"at":"右上","problem":"漏字"},{"at":[12,38],"problem":"压线"}]}))
        report=self.main.use("reviews","","")
        self.assertIn("右上 漏字",report)
        self.assertIn("[12,38] 压线",report)
        self.assertNotIn("→",report)
        self.assertIn("001待修",report)
        with self.assertRaises(review.ReviewError):self.main.accept_delivery()
        self.assertFalse((self.w/"验收.txt").exists())
    def test_receipts(self):
        for n in (1,2):self.main.use("keep",f"原稿/{n:03}.jpg",json.dumps(dict(page=n)))
        action=lambda:self.main.use("write","验收.txt","CHECKED")
        with self.assertRaises(review.ReviewError):action()
        with self.assertRaises(review.ReviewError):self.main.use("package","",'{"title":"样书","count":2}')
        for op in ["blind","compare","record"]:
            with self.assertRaises((review.ReviewError,wt.Denied)):self.main.use(op,"1","")
        worker=self.reviewer("原文校对")
        with self.assertRaises(review.ReviewError):worker.use("blind","002","")
        with self.assertRaises(review.ReviewError):worker.use("view",self.f,"")
        with self.assertRaises(review.ReviewError):worker.use("record","1","{}")
        worker.use("blind","1","")
        with self.assertRaises(review.ReviewError):worker.use("compare","1","正常")
        with self.assertRaises(review.ReviewError):self.reviewer("原文校对").use("compare","1","画面四边为空白且无对白")
        worker.use("compare","1","画面四边为空白且无对白")
        with self.assertRaises(review.ReviewError):worker.use("record","1",'{"checked":"无问题","issues":[]}')
        with self.assertRaises(wt.Denied):self.main.use("write","校对台账/原文校对/001.json","{}")
        for n in (1,2):
            self.review_page("原文校对",n)
        with self.assertRaises(review.ReviewError):action()
        self.review_page("版面校对",2)
        self.review_page("版面校对",1,[dict(at="右上",problem="两列文字重叠",fix="调整列距")])
        self.assertIn("001待修",self.main.use("reviews","",""))
        with self.assertRaisesRegex(review.ReviewError,"右上 两列文字重叠 → 调整列距"):
            self.main.use("review_finish","","")
        with self.assertRaises(review.ReviewError):self.review_page("版面校对",1)
        self.review_page("版面校对",1,reason="放大复核，原来是描线而非相邻字迹，没有遮挡")
        with self.assertRaises(review.ReviewError):action()
        with self.assertRaises(review.ReviewError):self.main.accept_delivery()
        self.main.use("package","",'{"title":"样书","count":2}')
        stamp=self.w/"验收.txt"
        self.assertFalse(stamp.exists())
        with self.assertRaises(wt.Denied):worker.accept_delivery()
        stamp.write_text("待主编核对",encoding="utf-8")
        with self.assertRaises(review.ReviewError):self.main.accept_delivery()
        self.assertEqual(stamp.read_text("utf-8"),"待主编核对")
        stamp.unlink()
        self.main.accept_delivery()
        self.assertEqual(stamp.read_text("utf-8"),"CHECKED")
        action()
        self.assertIn("两岗",self.main.use("review_finish","",""))
        (self.w/"原稿/002.jpg").write_bytes((self.w/self.f).read_bytes()+b"changed")
        self.assertEqual(self.main.use("reviews","","").count("002已改"),2)
        self.assertNotIn("001已改",self.main.use("reviews","",""))
        with self.assertRaises(review.ReviewError):action()

    def test_geometry(self):
        from PIL import ImageDraw
        def page(layers,marks,orig=None,clean=None,erase=None,protect=None,final=None):
            base=Image.new("RGB",(250,250),"white")
            info=geometry.inspect(orig or base,clean or base,final or base,
                dict(layers=layers,erase=erase or [],protect=protect or []),
                [(Image.new("L",(w,h),255),x,y) for x,y,w,h in marks])
            return [a["code"] for a in info["alerts"]]
        def layer(**params):
            return dict(dict(size=30,box=[8,8,70,150]),**params)
        first=[15,15,18,70]
        self.assertEqual(page([layer()],[first]),[])
        self.assertIn("edge",page([layer(safe=[12,12,18,112])],[first]))
        self.assertIn("edge",page([layer(safe=[[8,8],[22,8],[22,110],[8,110]])],[first]))
        self.assertIn("edge",page([layer(),layer()],[first,[24,30,20,70]]))
        line=Image.new("RGB",(250,250),"white")
        ImageDraw.Draw(line).line([5,42,180,42],fill="black",width=3)
        self.assertIn("edge",page([layer()],[first],clean=line))
        self.assertNotIn("edge",page([layer()],[ [15,80,18,70] ],clean=line))
        group=[layer(group="A"),layer(group="A",size=20)]
        self.assertIn("size",page(group,[first,[40,20,15,60]]))
        group[0]["sourceSize"]=35;group[1]["sourceSize"]=20
        self.assertNotIn("size",page(group,[first,[40,20,15,60]]))
        group[0]["size"]=20
        self.assertIn("size",page(group,[first,[40,20,15,60]]))
        sfx=layer(kind="sfx",sourceBox=first,sourceVertical=True,sourceAngle=0)
        self.assertEqual(page([sfx],[first]),[])
        for edit in [{"vertical":False},{"angle":24},{"sourceBox":[75,20,30,84]}]:
            self.assertIn("sfx",page([dict(sfx,**edit)],[first]))
        self.assertIn("sfx",page([],[],orig=line,final=Image.new("RGB",line.size,"white"),protect=[[4,40,48,10]]))
        self.assertEqual(page([],[],orig=line,clean=line,final=line,protect=[[4,40,48,10]]),[])
        old=Image.new("RGB",(250,250),"white")
        ImageDraw.Draw(old).rectangle((28,32,34,63),fill="black")
        residual=Image.new("RGB",old.size,"white")
        ImageDraw.Draw(residual).rectangle((28,32,30,52),fill="#999999")
        self.assertIn("clean",page([],[],old,residual,[[15,20,40,60]]))
        self.assertIn("clean",page([],[],old,old,[[15,20,40,60]]))
        self.assertNotIn("clean",page([],[],old,None,[[15,20,40,60]]))
    def test_resize_error_and_spot(self):
        worker=wt.Workspace(self.w,"嵌字",[self.f])
        data=dict(page=1,erase=[],layers=[dict(text="测试",box=[5,5,12,20],size=32,font="黑体")])
        with self.assertRaisesRegex(review.ReviewError,"框1 越界"):worker.use("letter",self.f,json.dumps(data))
        data["layers"][0].update(box=[80,70,12,20])
        res=worker.use("letter",self.f,json.dumps(data))
        self.assertIn("仅供参考",res)
        self.assertIn("墨迹越出文字框",res)
        data["layers"][0].update(box=[15,15,76,160],safe=[15,15,10,10])
        self.assertIn("墨迹超出",worker.use("letter",self.f,json.dumps(data)))
        self.assertTrue(worker.use("view","交付/zh-cn/001.jpg",'{"also":["工程/001-clean.png","原稿/001.jpg"]}').startswith("data:image/jpeg"))
        with self.assertRaises(wt.Denied):worker.use("view","交付/zh-cn/001.jpg",'{"also":["原稿/002.jpg"]}')
        lab=self.reviewer("版面校对")
        lab.use("blind","1","")
        lab.use("compare","1","左上有两枚印刷汉字")
        body=json.dumps(dict(checked="有字超出规定气泡净空",issues=[dict(at="左上",problem="字印在泡线外",fix="挪回泡心")]))
        self.assertIn("待核 1 项",lab.use("record","1",body))
        self.assertTrue(lab.use("spot","1","1").startswith("data:image/jpeg"))
        self.assertIn("001待修", self.main.use("reviews","",""))
        data["layers"][0].pop("safe")
        worker.use("letter",self.f,json.dumps(data))
        self.assertIn("001已改",self.main.use("reviews","",""))
        self.review_page("版面校对",1)
    def test_render(self):
        l=wt.Workspace(self.w,"嵌字",[self.f])
        cfg=dict(title="测试",groups=[dict(name="对白",cue="均匀",samples=[dict(file="001.jpg",page=1,box=[20,25,80,128],caption="样本",use="对白",zh="这样/就好")])])
        self.assertIn("选字01.html",l.use("specimen","选字01.html",json.dumps(cfg)))
        self.assertIn("1 组，1 个样本",self.main.use("read","工作台校样/选字01.html",""))
        with self.assertRaises((wt.Denied,review.ReviewError)):l.use("read","工作台校样/选字01.html","")
        data=dict(page=1,erase=[[15,15,24,24]],layers=[dict(text="测试",box=[20,20,80,140],size=34,font="黑体",vertical=True,color="#e04c69",stroke=2,strokeColor="#310d14")])
        l.use("letter",self.f,json.dumps(data))
        self.assertEqual(self.main.use("size","交付/zh-cn/001.jpg",""),"192x224")
        self.main.use("keep","原稿/002.jpg",'{"page":2}')
        self.main.use("reader","对照01.html",json.dumps(dict(title="测试",files=["001.jpg","002.jpg"])))
        proof="工作台校样/对照01.html"
        self.assertIn("正文 2 页",self.main.use("read",proof,""))
        stale=self.w/"工作台校样/对照01/交付/zh-cn/002.jpg"
        original=stale.read_bytes()
        stale.write_bytes(b"stale")
        with self.assertRaisesRegex(review.ReviewError,"第002页"):self.main.use("read",proof,"")
        stale.write_bytes(original)
        html=(self.w/proof).read_bytes()
        (self.w/proof).write_bytes(b"<script>never evaluated</script>")
        with self.assertRaises(review.ReviewError):self.main.use("read",proof,"")
        (self.w/proof).write_bytes(html)
        for role in review.ROLES:
            for n in (1,2):self.review_page(role,n)
        self.main.use("package","",json.dumps(dict(title="测试",count=2)))
        self.assertTrue((self.w/"交付/测试[中国翻訳].zip").exists())
if __name__=="__main__":
    wt.SKILLS=Path(sys.argv.pop(1))
    sys.path.insert(0,str(wt.SKILLS/"koharu-lettering-zh"/"scripts"))
    unittest.main()
