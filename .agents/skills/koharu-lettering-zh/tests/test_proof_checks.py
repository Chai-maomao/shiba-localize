"""Synthetic-only regression examples. Never open a work in progress."""
import csv
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from book_check import check_size_groups, row_for
from proof_checks import editorial_hints
from verify_text import check


def hints(text, source=None, direction="vertical", align="start", usage=None):
    return " ".join(editorial_hints(dict(content=[{"insert":text}],
                         direction=direction, style={"align":align}), source, usage))


class Dialogue(unittest.TestCase):
    def test_tail_and_break(self):
        for role in ("对白", "心声", "手写台词"):
            self.assertIn("泡末", hints("「再来一次。」", usage=role))
            self.assertIn("泡末", hints("（等，）♡", usage=role))
            self.assertIn("泡末", hints("等.  ", usage=role))
            self.assertIn("第1列末", hints("明日香，\r\n等等我！", usage=role))
            self.assertIn("第1行末", hints("等一下,\n是我", direction="horizontal", usage=role))

    def test_ordinary_pauses_and_numbers(self):
        for phrase in ("岚珠，等", "等", "再来一次", "真的？", "咿♡", "我……", "我...",
                       "我．．．", "Dr.", "Ｕ．Ｓ．", "3.14", "1,200.5", "我…\n我再想想"):
            with self.subTest(phrase=phrase):
                self.assertEqual("", hints(phrase, usage="对白"))

    def test_no_guessing_from_text(self):
        for role in (None, "书面", "题词", "后记", "拟声"):
            self.assertEqual("", hints("今日练习取消。", usage=role))

    def test_recheck_after_edit(self):
        old = dict(id="p", layers=[dict(id="t", kind="text", content="等", direction="vertical",
                                        style={"chars":{"size":24}}, frame={"box":{"anchor":"center"}})])
        rules = dict(page="p", texts=[dict(id="t", text="等", usage="对白")])
        for change in (dict(content="等，"), dict(content="一下"),
                       dict(style={"chars":{"size":28}}), dict(direction="horizontal"),
                       dict(content=[{"insert":"等","attributes":{"family":"B"}}]),
                       dict(frame={"box":{"anchor":"start"}})):
            before = copy.deepcopy(old)
            before["layers"][0].update(change)
            with self.subTest(change=change):
                result = row_for(1, old, rules, [], before=before)
                self.assertEqual("", result["程序发现"])
                self.assertIn("复看泡心", result["复核提示"])
        for change in ({}, dict(visible=False), dict(name="only renaming"),
                       dict(style={"chars":{"size":24,"stroke":None}})):
            before = copy.deepcopy(old)
            before["layers"][0].update(change)
            self.assertNotIn("复看泡心", row_for(1, old, rules, [], before=before)["复核提示"])


class InkFidelity(unittest.TestCase):
    def setUp(self):
        self.layer = dict(id="a", kind="text", content="雨", style={"chars":{"fill":"#404040"}})
        self.page = dict(id="p", layers=[self.layer])
        self.row = dict(id="a", text="雨")
        self.plan = dict(page="p", texts=[self.row])

    def test_heart_replacements_are_counted_per_layer(self):
        for heart in ("♡", "♥", "❤️", "💙"):
            self.row["text"] = self.layer["content"] = "雨" + heart
            for declared in (0, True, 2, -1):
                self.row["iconHearts"] = declared
                self.assertIn("iconHearts", str(check(self.page, self.plan)))
            self.row["iconHearts"] = 1
            self.assertEqual([], check(self.page, self.plan))
        self.layer["content"] = self.row["text"] = "爱心"
        self.assertIn("iconHearts", str(check(self.page, self.plan)))
        self.row.pop("iconHearts")
        self.assertEqual([], check(self.page, self.plan))

    def test_unknown_icon_is_flagged_in_book(self):
        self.layer["content"] = self.row["text"] = "雨♥"
        self.assertIn("iconHearts", row_for(1,self.page,{},[])["复核提示"])
        row = row_for(1,self.page,self.plan,[])
        self.assertIn("iconHearts", row["复核提示"])
        self.assertFalse(row["程序发现"])
        self.row["iconHearts"] = 0
        self.assertIn("iconHearts", row_for(1,self.page,self.plan,[])["程序发现"])
        self.row["iconHearts"] = 1
        self.assertFalse(row_for(1,self.page,self.plan,[])["程序发现"])

    def test_no_stroke_including_span_overrides(self):
        self.row.update(text="雨！", sourceStroke=False)
        self.layer["content"] = [{"insert":"雨"},{"insert":"！","attributes":{"stroke_width":2}}]
        self.assertIn("原字无描边", str(check(self.page, self.plan)))
        self.layer["content"][1].pop("attributes")
        self.assertEqual([], check(self.page, self.plan))
        self.layer["style"]["chars"]["stroke_width"] = 1
        self.assertIn("原字无描边", str(check(self.page, self.plan)))
        self.row["sourceStroke"] = True
        self.assertEqual([], check(self.page, self.plan))

    def test_same_word_different_ink(self):
        self.row["expectStyle"] = dict(fill="#404040", opacity=.4, stroke_width=0)
        self.layer["opacity"] = .40000001
        self.page["layers"].append(dict(id="b",kind="text",content="雨",
           style={"chars":dict(fill="#ffffff",stroke_width=2,tracking=20)}))
        self.plan["texts"].append(dict(id="b",text="雨",expectStyle=dict(
            fill="#ffffff",stroke_width=2,tracking=20,opacity=1)))
        self.assertEqual([], check(self.page, self.plan))
        self.page["layers"][1] = dict(self.layer,id="b")
        errors = check(self.page,self.plan)
        for prop in ("fill","stroke_width","tracking","opacity"):
            self.assertIn("b "+prop,str(errors))
        self.row["expectStyle"] = {"opaque":.4}
        with self.assertRaises(ValueError):
            check(self.page,self.plan)


class Layout(unittest.TestCase):
    def test_reference_only_style_differences(self):
        layers = [dict(id=key, kind="text", style={"chars":{"family":font,"weight":weight}},
                       content=[{"insert":text}]) for key,font,weight,text in
                  [("a","A",500,"甲\n，乙"),("b","B",400,"另一个气泡")]]
        page = dict(id="p", layers=layers)
        plan = dict(page="p", texts=[dict(id=t["id"],text=t["content"][0]["insert"]) for t in layers],
                    groups=[dict(members=["a","b"])])
        hints = []
        self.assertEqual([], check(page, plan, warnings=hints))
        for token in ("收尾标点","family","weight"):
            self.assertIn(token, str(hints))
        plan["texts"][0]["family"] = "B"
        self.assertIn("正文字族", str(check(page, plan)))

    def test_mark_only_font(self):
        layer = dict(id="t", kind="text", style={"chars":{"family":"A"}},
                     content=[{"insert":"…？"}])
        page = dict(id="p", layers=[layer])
        row = dict(id="t", text="…？", family="A", allow_mark=True)
        plan = dict(page="p", texts=[row])
        self.assertEqual([], check(page, plan))
        layer["content"][0]["attributes"] = {"family":"B"}
        self.assertIn("正文字族", str(check(page, plan)))
        row["family"] = "B"
        self.assertEqual([], check(page, plan))
        row.pop("allow_mark")
        hints = []
        self.assertFalse(check(page, plan, warnings=hints))
        self.assertIn("独立标点", str(hints))
        row.update(family="B", allow_mark=False)
        self.assertIn("独立标点", str(check(page, plan)))
        layer["content"].insert(0, {"insert":"嗯"})
        row.update(family="A", text="嗯…？")
        self.assertEqual([], check(page, plan))
        row["family"] = "B"
        self.assertIn("正文字族", str(check(page, plan)))

    def test_alignment(self):
        self.assertIn("列首", hints("明天见\n好", align="center"))
        self.assertIn("短于两侧", hints("如果明天\n能\n早点到家"))
        self.assertIn("等长", hints("等雨停了\r\n就回家吧"))
        self.assertEqual("", hints("等雨停了\n再走"))
        self.assertEqual("", hints("一二\n三四"))
        self.assertEqual("", hints("这两句话\n都是横排", direction="horizontal", align="center"))

    def test_tone_and_signs(self):
        self.assertIn("感叹号", hints("到了！", "着いた"))
        self.assertNotIn("感叹号", hints("到了！", "着いた!"))
        self.assertNotIn("感叹号", hints("到了！"))
        self.assertIn("原绘符号", hints("哎", "あっ♡"))

    def test_pause(self):
        self.assertIn("换列", hints("你……来了"))
        self.assertIn("换列", hints("我⋯还好"))
        self.assertEqual("", hints("你……\n来了"))
        self.assertEqual("", hints("……下雨了"))
        self.assertEqual("", hints("等一下……♡"))


class SizeRelations(unittest.TestCase):
    def setUp(self):
        def text(uid, size):
            return dict(id=uid, kind="text", name=uid, content="晴天", style={"chars":{"size":size}})
        self.a = text("a", 32)
        self.b = text("b", 32)
        self.c = text("c", 32)
        self.d = text("d", 20)
        self.parent = dict(id="g", kind="group", children=[self.c])
        self.pages = [dict(id="p", layers=[self.a, self.b]),
                      dict(id="q", layers=[self.parent, self.d]),
                      dict(id="z", layers=[text("a", 48)])]
        self.large = dict(members=[["p","a"], ["p","b"], ["q","c"]])
        self.small = dict(members=[["q","d"]])
        self.groups = [dict(label="说明框", levels=[self.large, self.small])]

    def inspect(self):
        rows = [row_for(i, pg, {}, []) for i, pg in enumerate(self.pages, 1)]
        check_size_groups(self.pages, rows, self.groups)
        return rows

    def failures(self):
        return [r["程序发现"] for r in self.inspect() if r["程序发现"]]

    def suggestions(self):
        rows = self.inspect()
        self.assertFalse(any(r["程序发现"] for r in rows))
        return [r["复核提示"] for r in rows if self.groups[0]["label"] in r["复核提示"]]

    def test_one_vs_whole_group_and_target(self):
        self.assertEqual([], self.failures())
        self.b["style"]["chars"]["size"] = 28
        issues = self.suggestions()
        self.assertEqual(2, len(issues))
        self.assertIn("字号不一", issues[0])
        self.assertIn("第1页/b", issues[1])
        for layer in (self.a, self.c):
            layer["style"]["chars"]["size"] = 28
        self.assertEqual([], self.failures())
        self.large["target_px"] = 32
        self.assertIn("整组定值", self.failures()[0])
        self.large["target_px"] = 28
        self.assertEqual([], self.failures())

    def test_hierarchy(self):
        for size in [32, 36]:
            self.d["style"]["chars"]["size"] = size
            self.assertIn("拉平或颠倒", self.suggestions()[0])
        self.d["style"]["chars"]["size"] = 20
        self.groups[0]["levels"].append(dict(members=[["z", "a"]]))
        self.assertIn("拉平或颠倒", self.suggestions()[0])

    def test_transform_spans_and_symbols(self):
        self.parent["transform"] = [[0, -1, 19], [1, 0, 52]]
        self.c["content"] = [{"insert":"晴天"}, {"insert":"♡", "attributes":{"size":12}}]
        self.assertEqual([], self.failures())
        self.parent["transform"][0][1] = -.75
        self.assertIn("纵向", self.suggestions()[0])
        self.parent.pop("transform")
        self.c["content"][0]["attributes"] = {"size":30}
        self.assertIn("字号不一", self.suggestions()[0])
        self.c["content"][0]["attributes"] = {"size":32}
        self.parent["visible"] = False
        self.assertIn("无可核对", self.failures()[0])

    def test_missing_and_malformed(self):
        self.large["members"][0] = ["p","unknown"]
        self.assertIn("无可核对", self.failures()[0])
        self.large["members"][0] = ["p","a"]
        for value in [[], [["p","a"],["p","a"]], [["no-page","x"]], ["p:a"]]:
            self.large["members"] = value
            with self.assertRaises(ValueError):
                self.inspect()
        self.large["members"] = [["p","a"]]
        for target in [0, True, -5, None, "big", float("inf")]:
            self.large["target_px"] = target
            with self.assertRaises(ValueError):
                self.inspect()

    def test_recheck_related_pages_only(self):
        def stamps():
            return [row["版本"] for row in self.inspect()]
        original = stamps()
        self.c["content"] = "多云"
        after = stamps()
        self.assertNotEqual(original[0], after[0])
        self.assertNotEqual(original[1], after[1])
        self.assertEqual(original[2], after[2])
        self.groups = []
        self.assertEqual([row_for(i, pg, {}, [])["版本"] for i, pg in enumerate(self.pages, 1)], stamps())

    def test_particle_hint_only(self):
        self.assertIn("助词", hints("了", usage="对白"))
        self.assertIn("末列", hints("走\n了", usage="心声"))
        self.assertIn("末行", hints("走\n了", direction="horizontal", usage="手写台词"))
        self.assertNotIn("助词", hints("走了", usage="对白"))
        self.assertNotIn("助词", hints("了", usage="书面"))


class Review(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.pages = [{"id":"p1", "layers":[]},
                      {"id":"p2", "layers":[dict(id="t1", kind="text", name="test",
                       content="我……明天\n再来", direction="vertical", style=dict(align="center")),
                       dict(id="t2", kind="text", name="hidden", visible=False,
                       content="不予展示\n同长测试", direction="vertical")]}]
        self.save()
        self.check_cli(0, "--proof-sheet", "blank.csv", "--report", "book.csv")
        with (self.dir/"blank.csv").open(encoding="utf-8-sig", newline="") as f:
            self.head, *self.entries = list(csv.reader(f))
        self.assertEqual(len(self.entries), 4)
        for row in self.entries:
            row[4:] = ["模拟-"+row[3], "示例页"+row[0], "合成测试数据"+row[0], "通过"]

    def save(self):
        (self.dir/"mock.json").write_text(json.dumps(self.pages), encoding="utf8")

    def check_cli(self, code, *args):
        result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(SCRIPTS/"book_check.py"),
                   "mock.json", "--expected", "2", *args], cwd=self.dir,
                   capture_output=True, encoding="utf8")
        self.assertEqual(code, result.returncode, result.stdout+result.stderr)
        return result.stdout+result.stderr

    def put(self, rows, name="filled.csv"):
        with (self.dir/name).open("w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerows([self.head]+rows)

    def test_book_wide_sizes_in_reports(self):
        left = dict(id="same", name="left", kind="text", content="甲", style={"chars":{"size":30}})
        right = dict(id="same", name="right", kind="text", content="乙", style={"chars":{"size":30}})
        self.pages[0]["layers"] = [left]
        self.pages[1]["layers"] = [right]
        self.save()
        plan = {"size_groups":[{"levels":[{"members":[["p1","same"], ["p2","same"]]}]}]}
        (self.dir/"plan.json").write_text(json.dumps(plan), encoding="utf8")
        options = ("--plan", "plan.json")

        def read_csv(name):
            with (self.dir/name).open(encoding="utf-8-sig", newline="") as f:
                return list(csv.reader(f))

        self.check_cli(0, *options, "--report", "first.csv")
        sheet = read_csv("first.csv")
        for row in sheet[1:]:
            for field in ("原稿找漏", "译意口吻", "清底", "嵌字与点注", "整页连读"):
                row[sheet[0].index(field)] = "通过"
        with (self.dir/"reviewed.csv").open("w", newline="", encoding="utf-8-sig") as f:
            csv.writer(f).writerows(sheet)
        self.check_cli(0, *options, "--review", "reviewed.csv")

        right["content"] = "丙"
        self.save()
        out = self.check_cli(1, *options, "--review", "reviewed.csv")
        self.assertIn("第 1 页 页序或版本已变", out)
        self.assertIn("第 2 页 页序或版本已变", out)

        right["style"]["chars"]["size"] = 26
        self.save()
        out = self.check_cli(0, *options, "--report", "size.csv")
        self.assertIn("字号不一", out)
        problem = read_csv("size.csv")
        for row in problem[1:]:
            self.assertIn("字号不一", row[problem[0].index("复核提示")])
            self.assertFalse(row[problem[0].index("程序发现")])
        self.assertIn("未指定 size_groups", self.check_cli(0))

    def test_good_and_hidden(self):
        self.put(self.entries[::2], "a.csv")
        self.put(self.entries[1::2], "b.csv")
        self.check_cli(0, "--proof", "a.csv", "--proof", "b.csv")
        s = (self.dir/"book.csv").read_text(encoding="utf-8-sig")
        self.assertIn("第1列句中省略号", s)
        self.assertIn("列首", s)
        self.assertNotIn("t2 ", s)
        self.check_cli(2, "--proof-sheet", "blank.csv")

    def test_dialogue_report_is_read_only(self):
        current = self.pages[1]["layers"][0]
        current.update(content="等，\n等。", style={"align":"start"})
        self.save()
        (self.dir/"mock.json").rename(self.dir/"old.json")
        current.update(content="等\n等。")
        self.save()
        plan = dict(pages=[dict(page="p2", texts=[dict(id="t1", usage="对白", text=current["content"])])])
        (self.dir/"rules.json").write_text(json.dumps(plan), encoding="utf8")
        inputs = {f:f.read_bytes() for f in self.dir.glob("*.json")}
        self.check_cli(0, "--before", "old.json", "--plan", "rules.json",
                       "--report", "dialogue.csv", "--changes", "edits.csv")
        with (self.dir/"dialogue.csv").open(encoding="utf-8-sig", newline="") as f:
            row = list(csv.DictReader(f))[1]
        self.assertEqual("", row["程序发现"])
        self.assertIn("t1 泡末", row["复核提示"])
        self.assertIn("复看泡心", row["复核提示"])
        self.assertNotIn("列末", row["复核提示"])
        for f, data in inputs.items():
            self.assertEqual(data, f.read_bytes())

    def test_incomplete_and_duplicate(self):
        self.put(self.entries[:-1])
        self.assertIn("第2页版面精审缺记录", self.check_cli(1, "--proof", "filled.csv"))
        self.put(self.entries+self.entries[:1])
        self.assertIn("重复记录", self.check_cli(2, "--proof", "filled.csv"))
        self.assertIn("缺审稿者", self.check_cli(1, "--proof", "blank.csv"))

    def test_identity_and_evidence(self):
        self.entries[0][4] = self.entries[1][4]
        self.entries[2][6] = ""
        self.entries[3][7] = "待核"
        self.put(self.entries)
        output = self.check_cli(1, "--proof", "filled.csv")
        for error in ("两岗审稿者相同", "缺逐页观察", "尚未通过"):
            self.assertIn(error, output)

    def test_stale(self):
        self.put(self.entries)
        self.pages[1]["layers"][0]["content"] = "我……\n明天再来"
        self.save()
        self.assertIn("版本不符", self.check_cli(1, "--proof", "filled.csv"))


if __name__ == "__main__":
    unittest.main()
