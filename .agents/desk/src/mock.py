import json,sys
from pathlib import Path
def emit(obj):
    print(json.dumps(obj),flush=True)
def tool(op,path="",body="",success=True,frames=1):
    emit({"id":900,"method":"item/tool/call","params":{"threadId":"sample","tool":"workspace","arguments":{"op":op,"path":path,"body":body}}})
    reply=json.loads(next(sys.stdin))
    assert reply["id"]==900 and reply["result"]["success"]==success
    items=reply["result"]["contentItems"]
    if frames>1:
        assert len(items)==frames and all(item["type"]=="inputImage" and item["imageUrl"].count("data:image/jpeg;base64,")==1 for item in items)
    return items[0]
confirmed=False
standby_step=0
repair=""
repair_step=0
saved_layout=None
file_step=0
for line in sys.stdin:
    r=json.loads(line)
    if "id" not in r: continue
    method=r["method"]
    result={}
    if method=="thread/start" and r["params"].get("permissions")=="shiba_book" and not r["params"].get("dynamicTools"):
        cfg=r["params"]
        job=Path(cfg["cwd"])
        assert Path(__file__).parent==job.parent.parent and job.parent.name==".cast-jobs"
        assert "工作台中的 Codex CLI 基座" in cfg["developerInstructions"]
        card, = [row for row in cfg["developerInstructions"].splitlines() if row.startswith("本稿协作")]
        assert "fork_turns=none" in card and "letter_*" in card and "draft_*" in card
        assert "source_*" in card and "layout_*" in card and "chief_*" not in card and "bind_*" not in card
        assert "gpt-6.3-astra low" in card and "gpt-6.1-terra high" in card
        assert cfg["config"]["agents"]["max_depth"]>=2 and "baseInstructions" not in cfg
        assert cfg["runtimeWorkspaceRoots"]==[str(job)]
        emit({"id":r["id"],"result":{"thread":{"id":"sample"},"model":cfg["model"],"instructionSources":[],
            "sandbox":{"type":"workspaceWrite","networkAccess":False},"activePermissionProfile":{"id":"shiba_book"},
            "runtimeWorkspaceRoots":[str(job)]}})
        for native in sys.stdin:
            call=json.loads(native)
            if "id" not in call:continue
            assert call["method"]=="turn/start"
            emit({"id":call["id"],"result":{"turn":{"id":"parent"}}})
            def event(method,**data):
                emit({"method":method,"params":{"threadId":"sample",**data}})
            def report(text):
                event("item/completed",item={"type":"agentMessage","text":text})
                event("turn/completed",turn={"status":"completed"})
            message=call["params"]["input"][0]["text"]
            event("turn/started",turn={"id":"parent"})
            sys.path.insert(0,str(job.parent.parent/".agents"/"skills"/"koharu-lettering-zh"/"scripts"))
            import cast_flow
            if "加载工作流" in message:
                assert "declared" in message and "--version 0 --next" in message and "status" in message and "模拟原稿" not in message
                assert "原生子智能体" in message and "独立校对" in message
                cast_flow.step(job,"declared",0)
                event("item/completed",item={"type":"commandExecution","exitCode":0})
                report("这是一条模拟问题，等待用户答复。")
                continue
            assert "模拟继续" in message
            for lane,op in zip(["split_s","chief_1","chief_2","bind_m"],["submit-s","submit-c1","submit-c2","submit-m"]):
                event("item/started",item={"type":"subAgentActivity","kind":"started","agentThreadId":lane,"agentPath":"/root/"+lane})
                def worker(t,method,**props):
                    emit({"method":method,"params":{"threadId":t,**props}})
                worker(lane,"turn/started",turn={"id":"sub"})
                if lane=="chief_1":
                    # Interleave two production ranges and a blind reader, then resume just the reader.
                    for child in ("letter_a","letter_b","layout_review"):
                        metadata = {"model":"gpt-6.3-astra","reasoningEffort":"disabled"} if child=="layout_review" else {}
                        worker(lane,"item/started",item={"type":"subAgentActivity","kind":"started","agentThreadId":child,"agentPath":"/root/chief_1/"+child,**metadata})
                        worker(child,"turn/started",turn={"id":"pass1"})
                        worker(child,"item/started",item={"type":"imageView"})
                    for child in ("layout_review","letter_b","letter_a"):
                        for amount in (100,100,80):
                            worker(child,"thread/tokenUsage/updated",turnId="pass1",tokenUsage={
                                "total":{"totalTokens":amount,"inputTokens":90,"cachedInputTokens":40,"outputTokens":10},
                                "last":{"inputTokens":90 if amount==100 else 999}})
                        worker(child,"item/completed",item={"type":"agentMessage","text":"岗位自报 "+child})
                        worker(child,"turn/completed",turn={"status":"completed"})
                    worker("layout_review","turn/started",turn={"id":"pass2"})
                    worker("layout_review","item/started",item={"type":"imageView"})
                    worker("layout_review","thread/tokenUsage/updated",turnId="pass2",tokenUsage={
                        "total":{"totalTokens":160,"inputTokens":140,"cachedInputTokens":70,"outputTokens":20},
                        "last":{"inputTokens":50}})
                    worker("layout_review","turn/completed",turn={"status":"completed"})
                cast_flow.step(job,op,1)
                worker(lane,"item/completed",item={"type":"commandExecution","exitCode":0})
                worker(lane,"item/completed",item={"type":"agentMessage","text":"岗位自报 "+lane})
                worker(lane,"turn/completed",turn={"status":"completed"})
            report("模拟收尾已结束。")
            break
        continue
    if method=="account/read":result={"account":{"type":"chatgpt","planType":"plus"}}
    if method=="account/rateLimits/read":result={"ordinaryUsageAllowed":True,"rateLimits":{"planType":"plus","limitId":"codex","primary":{"usedPercent":20},"secondary":{"usedPercent":31}}}
    if method=="model/list":
        result={"data":[{"model":name,"isDefault":i==0,"defaultReasoningEffort":"medium","supportedReasoningEfforts":[{"reasoningEffort":val} for val in ["low","medium","high","xhigh"]]} for i,name in enumerate(["gpt-6.3-astra","gpt-6.1-terra"])]}
    if method=="thread/start":
        cfg=r["params"]
        instructions=cfg["developerInstructions"]
        custom=Path(cfg["cwd"]).name=="A" or "版面校对岗" in instructions
        expected_model="gpt-6.3-astra" if custom else "gpt-6.1-terra"
        assert cfg["model"]==expected_model and cfg["serviceTier"] is None
        if instructions.startswith("测试附图") or "这是独立批次" in instructions:assert "本书翻译拟声词" in instructions
        elif Path(cfg["cwd"]).name=="汉化工作区": assert "本书保留拟声词" in instructions
        else: assert "本书保留拟声词" not in instructions and "本书翻译拟声词" not in instructions
        assert not any(s in instructions.lower() for s in ("plus","usedpercent","planType","subscription"))
        strength="high" if "原文校对岗" in instructions or "汉化主编。" in instructions else "medium"
        if not cfg["dynamicTools"]:strength="medium" if "制页" in instructions else "low"
        assert cfg["isolatedDynamicTools"] and not cfg["environments"] and cfg["sandbox"]=="read-only"
        result={"thread":{"id":"sample"},"model":cfg["model"],"isolatedDynamicTools":True,"instructionSources":[],"sandbox":{"type":"readOnly","networkAccess":False}}
    if method=="turn/start":result={"turn":{"id":"turn"}}
    emit({"id":r["id"],"result":result})
    def notice(k,v):
        emit({"method":k,"params":{"threadId":"sample",**v}})
    if method=="turn/start":
        notice("turn/started",result)
        if not Path(__file__).with_name("no-usage.test").exists():
            for total in ([150,200,200] if r["params"]["input"][0]["text"].startswith("请逐页检查") else [60,100,100]):
                total+=standby_step*20
                notice("thread/tokenUsage/updated",{"turnId":"turn","tokenUsage":{"total":{"totalTokens":total,"inputTokens":total-20,"cachedInputTokens":10,"outputTokens":20,"reasoningOutputTokens":5}}})
        msg=r["params"]["input"][0]["text"]
        if "侧边问答助手" in instructions:
            assert len(r["params"]["input"])==1 and not cfg["dynamicTools"] and "DOC-DATA" not in msg and "data:image" not in msg
            args=json.loads(msg)
            assert set(args)=={"progress","previous","question"}
            assert "简中汉化" in args["progress"] and args["question"] in ("现在的进度","继续查询")
            if args["question"]=="继续查询":assert "旁栏模拟回答" in str(args["previous"])
            notice("item/completed",{"item":{"type":"agentMessage","text":"旁栏模拟回答"}})
            notice("turn/completed",{"turn":{"status":"completed"}})
            continue
        if msg=="test-batches":
            ops=cfg["dynamicTools"][0]["inputSchema"]["properties"]["op"]["enum"]
            assert "dispatch" in ops and "split_scope" not in ops
            tool("view","原稿/001.jpg",json.dumps({"also":["原稿/002.jpg","原稿/003.jpg"]}))
            for n in (1,2):tool("write",f"译稿/{n}.md","batch"+str(n))
            for run in ("run1","run2"):
                batches=[{"task":f"synthetic-batch-{run}-{n}","files":[f"原稿/00{n}.jpg",f"译稿/{n}.md"]} for n in (1,2)]
                if run=="run1":
                    tool("dispatch","嵌字",json.dumps({"batches":[batches[0]]*2}),False)
                    tool("dispatch","嵌字",json.dumps({"batches":[batches[0],dict(batches[1],complex=1)]}),False)
                batches[0]["complex"]=True
                outcome=tool("dispatch","嵌字",json.dumps({"batches":batches}))["text"]
                assert f"{run}-1" in outcome
                if run=="run1":assert f"{run}-2" in outcome
                else:
                    assert "未完成" in outcome and "模拟嵌字失败" in outcome and f"{run}-2" not in outcome
                    assert "主编处理" in outcome and "001 左上角越界" in outcome and "USER_ACTION" not in outcome
                    assert "measure" in ops and "letter" in ops
                    # The other batch stays intact. Only the failed page is handled here.
                    current=json.loads(tool("measure","原稿/002.jpg",'{"page":2,"inspect":true}')["text"])
                    edit=json.dumps(dict(page=2,base=current["base"],patch={"protect":{"+":[[7,7,4,4]]}}))
                    assert "未写入" in tool("measure","原稿/002.jpg",edit)["text"]
                    assert "交付/zh-cn/002.jpg" in tool("letter","原稿/002.jpg",edit)["text"]
            notice("item/completed",{"item":{"type":"agentMessage","text":"parallel-done"}})
            notice("turn/completed",{"turn":{"status":"completed"}})
            continue
        if msg.startswith("synthetic-batch-"):
            import time
            prefix,run,num=msg.splitlines()[0].rsplit("-",2)
            n=int(num)
            assert "这是独立批次" in instructions and "×" in msg
            scoped=msg.split("本次文件\n")[-1].splitlines()
            assert scoped[-1].startswith("回稿/嵌字/批次-")
            barrier=Path(__file__).with_name("twin-"+run+"-"+num)
            barrier.write_text(str(time.monotonic_ns()))
            for _ in range(160):
                if len(list(barrier.parent.glob("twin-"+run+"-*")))==2:break
                time.sleep(0.05)
            else:raise AssertionError("no batch overlap")
            assert "开工先通读 流程/references/清底与嵌字.md" in instructions
            assert "本岗工具" in tool("read","流程/嵌字入口.md")["text"]
            guide=tool("read","流程/references/清底与嵌字.md")["text"]
            assert "仅供参考" in guide and "逐框验收" in guide
            assert tool("read",scoped[1])["text"]=="batch"+num
            tool("read",f"译稿/{3-n}.md",success=False)
            tool("view",f"原稿/00{3-n}.jpg",success=False)
            tool("write","回稿/嵌字/other.md","overlap",success=False)
            if run=="run2" and n==2:
                notice("turn/completed",{"turn":{"status":"failed","error":{"message":"模拟嵌字失败"}}})
                continue
            assert "交付/zh-cn/" in tool("letter",scoped[0],json.dumps({"page":n,"erase":[],"layers":[]}))["text"]
            tool("write",scoped[-1]+"/ok.md",run+"-"+num)
            assert "交给主编" in instructions
            reply=run+"-"+num+(" 001 左上角越界，已试过缩行距。\nUSER_ACTION" if run=="run2" else "")
            notice("item/completed",{"item":{"type":"agentMessage","text":reply}})
            notice("turn/completed",{"turn":{"status":"completed"}})
            continue
        if Path(__file__).with_name("repair-c.test").exists():
            repair_step+=1
            if repair_step==1:
                assert "汉化主编接手" in msg and "第 3 页漏审" in msg
                tool("write","待确认.txt","第 1 页曾有残字，现已修好。")
                reply="READY"
            elif repair_step==2:
                assert repair_step==2 and "READ_PENDING" in msg and "reviews" not in msg, msg[:160]
                assert "审校提示" in tool("package",success=False)["text"]
                pages=[row.split()[1] for row in tool("reading")["text"].splitlines()]
                tool("view",pages[0],json.dumps({"also":pages[1:]}))
                assert "001" in tool("pages")["text"]
                reply="通读完成，模拟待机。\nBLOCKED"
            elif repair_step==3:
                assert "继续处理附页" in msg and "READ_PENDING" not in msg
                # Failure details live in the adapter, not in the agent's prose.
                problem=tool("package",success=False)["text"]
                assert "审校提示" in problem and "SHEET_PENDING" not in problem, problem
                reply="这一步还没做完。"
            elif repair_step==4:
                assert "SHEET_PENDING" in msg and "reviews" not in msg, msg[:160]
                assert "制作问题由你负责" in instructions
                reply="字体已授权。嵌字失败，子岗说第 1 页越界。\nBLOCKED"
            elif repair_step==5:
                assert "汉化主编接手" in msg and "越界" in msg
                tool("write","待确认.txt","第 2 页清底有残字。无需额外授权。")
                reply="问题已写入待确认.txt。\nUSER_ACTION"
            elif repair_step==6:
                assert "汉化主编接手" in msg and "残字" in msg
                reply="选字已经完成。第 4 页有残字，见 工作台校样/对照01.html。\nUSER_ACTION"
            elif repair_step==7:
                assert "汉化主编接手" in msg and "第 4 页" in msg
                tool("write","待确认.txt","上次清底失败。")
                reply=json.dumps({"USER_ACTION":{"question":"第 4 页残字。方案 A / 方案 B。"}},ensure_ascii=False)
            else:
                assert repair_step==8 and "方案 B" in msg and "汉化主编接手" not in msg
                tool("write","待确认.txt","第 4 页曾有残字，已按选择修正。")
                reply="嵌字失败，读取外部字体需要本机授权。\nBLOCKED"
            notice("item/completed",{"item":{"type":"agentMessage","text":reply}})
            notice("turn/completed",{"turn":{"status":"completed"}})
            continue
        if msg.startswith("test-repair-") or repair:
            if not repair:
                repair=msg.splitlines()[0]
                if repair=="test-repair-layout":saved_layout=json.loads(msg.split("\n",1)[1])
                if repair=="test-repair-read":draft=msg.split("\n",1)[1]
            repair_step+=1
            if repair=="test-repair-layout":
                if 2<=repair_step<=4:
                    assert "P01" in msg and "body "+str(1200-(repair_step-2)*50) in msg and "OVERFLOW" in msg, msg
                if repair_step<4:
                    data=json.loads(json.dumps(saved_layout))
                    data["people"][0]["body"]="春"*(1200-(repair_step-1)*50)
                    data["people"][0]["title"]="花"*66
                    reply=json.dumps(data)
                elif repair_step==4:
                    reply=json.dumps(saved_layout)
                else:
                    assert repair_step==5 and len(r["params"]["input"])==4
                    reply="校样通过。\nREADY"
            elif repair=="test-repair-repeat":
                assert repair_step<=3
                if repair_step==3:assert "手动继续" in msg
                reply='{"x": 1}' if repair_step==1 else '{"x":1}' if repair_step==2 else "模拟手动接管\nBLOCKED"
            elif repair=="test-repair-read":
                assert repair_step<=4
                if repair_step==1:reply="下一步该先核对哪一页？"
                else:
                    assert ["交稿状态","DUPLICATE_ID","EDGE_ID"][repair_step-2] in msg,msg
                    if repair_step==3:assert "行的 P01 重复" in msg,msg
                    if repair_step==4:assert "P01 → P88" in msg,msg
                    tail=["\n## P01 test\n","\n## 关系\n- P01 -> P88 | test\n",""][repair_step-2]
                    tool("write","人物.md",draft+tail)
                    reply="READY"
            else:raise AssertionError(repair)
            notice("item/completed",{"item":{"type":"agentMessage","text":reply}})
            notice("turn/completed",{"turn":{"status":"completed"}})
            continue
        if msg.startswith("attach-start"):
            parts=r["params"]["input"]
            assert len(parts)==3 and "DOC-DATA-137" in parts[2]["text"] and "DOC-DATA-137" not in msg
            assert parts[1]["type"]=="image" and parts[1]["url"].startswith("data:image/png;base64,")
            notice("item/completed",{"item":{"type":"agentMessage","text":"attach-ok"}})
            notice("turn/completed",{"turn":{"status":"completed"}})
            continue
        if msg.startswith("为这个漫画的人物简介和人物关系说明页做一个MD。") or file_step:
            file_step+=1
            assert Path(cfg["cwd"]).name=="A" and cfg["config"]["model_reasoning_effort"]=="high"
            assert r["params"]["model"]==expected_model and r["params"]["effort"]=="high"
            if file_step==1:
                assert "扉页位置" in instructions and "大学生" not in instructions and "全員" not in instructions
                assert "没有合适头像就省略图片行" in instructions and "写明问题、选项和相关校样路径" in instructions
                assert "缺合适头像先保存草稿" not in instructions and "等待答复，不带缺项提交" not in instructions
                assert "禁止向用户索要图片" in instructions
                tool("write","待确认.txt","请为 P02 提供头像或合适的来源页。")
                notice("item/completed",{"item":{"type":"agentMessage","text":"请为 P02 提供头像或合适的来源页。"}})
                answer="USER_ACTION"
            elif file_step==2:
                assert "按已有资料整理" in msg and "请为 P02 提供头像" not in msg
                tool("write","待确认.txt","请确认 P02 的两处作者修订以哪一处为准。\n可以直接回复「使用第二处」。")
                notice("item/completed",{"item":{"type":"agentMessage","text":"问题已写入待确认.txt。"}})
                answer="USER_ACTION"
            else:
                assert file_step==3 and "请确认 P02" in msg and "使用第二处。" in msg
                answer='{"BLOCKED":"模拟已收答复"}'
            notice("item/completed",{"item":{"type":"agentMessage","text":answer}})
            notice("turn/completed",{"turn":{"status":"completed"}})
            continue
        if msg=="test-standby" or standby_step:
            standby_step+=1
            if standby_step==1:
                text=json.dumps({"USER_ACTION":"请确认角色名和页码。"},ensure_ascii=False)
            elif standby_step==2:
                assert "请确认角色名和页码" in msg and "保留原名" in msg
                assert len(r["params"]["input"])==2 and r["params"]["input"][1]["type"]=="image"
                notice("turn/completed",{"turn":{"status":"failed","error":{"message":"模拟会话内错误"}}})
                continue
            elif standby_step==3:
                assert "模拟会话内错误" in msg and "再试一次" in msg
                assert len(r["params"]["input"])==1
                text='{"BLOCKED":"模拟待机结束"}'
            else: raise AssertionError("unexpected retry")
            notice("item/completed",{"item":{"type":"agentMessage","text":text}})
            notice("turn/completed",{"turn":{"status":"completed"}})
            continue
        expected="low" if "你是柴猫猫工作台的基座模型" in msg else "medium" if ("独立日文制页岗" in msg or "逐页检查这些日文附页" in msg or "版面校对岗" in instructions) else "high"
        if "版面校对岗" in instructions:expected="low"
        if "你是嵌字岗" in instructions:expected="medium"
        assert r["params"]["model"]==expected_model and r["params"]["effort"]==expected and cfg["config"]["model_reasoning_effort"]==expected
        if msg.startswith(("test-review","请独立审校正文页号","请完成资料附页","模拟正文嵌字")):
            ops=cfg["dynamicTools"][0]["inputSchema"]["properties"]["op"]["enum"]
            assert Path(cfg["cwd"]).name=="汉化工作区"
            if msg=="test-reviewers":
                assert "dispatch" in ops
                assert "reading" in ops
                order=tool("reading")["text"].splitlines()
                assert len(order)==6 and sum("附页" in row for row in order)==3
                assert len(tool("pages")["text"].splitlines())==3
                assert len(tool("sheets")["text"].splitlines())==3
                tool("package",success=False)
                paths=[row.split()[1] for row in order]
                tool("view",paths[0],json.dumps({"also":paths[1:]}))
                mapping=tool("pages")["text"].splitlines()
                assert len(mapping)==3
                assert "sheets" in ops and "sheet_text" in ops and "sheet_letter" not in ops
                lines=tool("sheets")["text"].splitlines()
                assert len(lines)==3 and all(line.endswith("待翻译") for line in lines)
                tool("keep",mapping[0].split(" ",1)[1],json.dumps({"page":1}),False)
                for row in lines:
                    tool("sheet_text",row.split()[0],json.dumps({"blocks":["人物介绍","田中是店长"],"terms":"田中＝店长"}))
                tool("dispatch","初译",json.dumps({"sheets":["S001"]}),False)
                tool("dispatch","嵌字",json.dumps({"sheets":["S001"],"files":[]}),False)
                assert "已嵌字" in tool("dispatch","嵌字",json.dumps({"sheets":["S001","S002","S003"]}))["text"]
                assert tool("sheets")["text"].count("已嵌字")==3
                tool("dispatch","初译",json.dumps({"files":[lines[0].split()[1]],"task":"不得执行"}),False)
                assert "reference-ok" in tool("dispatch","嵌字",json.dumps({"files":[mapping[0].split()[1]],"task":"模拟正文嵌字"}))["text"]
                for i,line in enumerate(mapping,1):
                    tool("keep",line.split(" ",1)[1])
                tool("write","验收.txt","CHECKED",success=False)
                tool("dispatch","双岗校对",json.dumps({"pages":[1],"files":["原稿/001.jpg"]}),False)
                tool("dispatch","双岗校对",json.dumps({"pages":[0]}),False)
                tool("dispatch","双岗校对",json.dumps({"pages":[99]}),False)
                for turn in range(2):
                    outcome=tool("dispatch","双岗校对",json.dumps({"pages":[1,2,3,2]}))
                    for role in ("原文校对","版面校对"):
                        assert role+" 已核 3" in outcome["text"]
                assert "全部通过" in tool("reviews")["text"]
                tool("package","",json.dumps({"title":"テスト"}))
                reply="reviewed"
            elif msg.startswith("请完成资料附页"):
                assert set(ops)=={"list","read","view","size","sheet_letter"}
                scoped=msg.split("本次文件\n")[-1].splitlines()
                assert len(scoped)==6 and "附页用语参考" not in msg
                for i in range(3):
                    raw,txt=scoped[2*i:2*i+2]
                    assert tool("view",raw)["type"]=="inputImage"
                    assert "田中" in tool("read",txt)["text"]
                    assert tool("sheet_letter",f"S{i+1:03}",json.dumps({"boxes":[[30,20,260,50],[30,100,300,70]]}))["type"]=="inputImage"
                reply="内部嵌字已完成"
            elif msg.startswith("模拟正文嵌字"):
                assert "sheet_letter" not in ops and "letter" in ops and "田中＝店长" in msg
                tool("read","临时/资料附页/S001.json",success=False)
                reply="reference-ok"
            else:
                role="原文校对" if "原文校对岗" in instructions else "版面校对"
                assert role in instructions and "dispatch" not in ops
                import time
                barrier=Path(__file__).with_name("concurrent-"+role)
                assert not barrier.exists()
                barrier.write_text(str(time.monotonic_ns()))
                for attempt in range(100):
                    if len(list(barrier.parent.glob("concurrent-*")))==2:break
                    time.sleep(.08)
                else:raise AssertionError("dual review was serialized")
                assert "blind" in ops and "record" in ops
                tool("view","原稿/001.jpg",success=False)
                group=("001","002","003")
                path=",".join(group)
                tool("blind",path,frames=3)
                tool("compare",path,json.dumps({n:"第"+n+"页左上为红色背景无对白" for n in group}),frames=3)
                answer=tool("record",path,json.dumps({n:{"ok":"第"+n+"页画面四角底色一致，未见文字残留"} for n in group}))
                assert all("第"+n+"页已记录" in answer["text"] for n in group)
                tool("view","原稿/099.jpg",success=False)
                tool("read","../status.json",success=False)
                tool("write","验收.txt","CHECKED",success=False)
                tool("write","回稿/"+role+"/审校.md","synthetic")
                reply=role
            notice("item/completed",{"item":{"type":"agentMessage","text":reply}})
            notice("turn/completed",{"turn":{"status":"completed"}})
            continue
        if "独立日文制页岗" in msg or "逐页检查这些日文附页" in msg:
            assert "模拟原稿" not in msg and ".cast-jobs" not in msg and "你可以帮我汉化本子吗" not in msg
            assert cfg["sandbox"]=="read-only" and Path(cfg["cwd"]).name=="empty"
            assert "仅供作者核对封面位置" not in msg and "翻译封面" not in msg and "translate_cover" not in msg
            if "独立日文制页岗" in msg:
                assert len(r["params"]["input"])==1
                spec=json.loads(msg.splitlines()[-1])
                assert spec["placement"]["notice"]==2 and "大学生であり" in spec["notice"]
                layout=spec["layout"]
                # The author already approved the placement. The editor can submit just the layout.
                reply=json.dumps(layout)
            else:
                images=r["params"]["input"][1:]
                assert len(images)==3 and all(pic["url"].startswith("data:image/jpeg;base64,") for pic in images)
                reply="附页核对通过。"
            notice("item/completed",{"item":{"type":"agentMessage","text":reply}})
            notice("turn/completed",{"turn":{"status":"completed"}})
            continue
        assert not confirmed, "unexpected second turn for base"
        if "你是柴猫猫工作台的基座模型" in msg:
            assert "模拟原稿" not in msg and ".cast-jobs" not in msg
            assert "## 隔离规则" in msg and "## 桌面工作台" in msg
            assert all(x not in msg for x in ("你可以帮我汉化本子吗","开工第一问","能力问答"))
            reply="未确认。" if Path(__file__).with_name("decline.test").exists() else "我已阅读并确认调度规则，可以开始。"
            confirmed=True
            notice("item/completed",{"item":{"type":"agentMessage","text":reply}})
            notice("turn/completed",{"turn":{"status":"completed"}})
            continue
        notice("turn/plan/updated",{"plan":[{"step":"完成试排","status":"completed"},{"step":"核对嵌字","status":"inProgress"}]})
        notice("item/agentMessage/delta",{"delta":"试排已完成。"})
        notice("item/completed",{"item":{"type":"agentMessage","text":"试排已完成。页进度 2/6。接下来核对竖排标点。"}})
    if method=="turn/steer":
        assert r["params"]["expectedTurnId"]=="turn"
        if "测试修改选字" in r["params"]["input"][0]["text"]:
            assert len(r["params"]["input"])==2 and r["params"]["input"][1]["type"]=="image"
        notice("item/completed",{"item":{"type":"agentMessage","text":"已暂停，请在 HTML 校样中选择字体。\nUSER_ACTION"}})
        notice("turn/completed",{"turn":{"status":"completed"}})
