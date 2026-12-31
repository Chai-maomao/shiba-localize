"""Run with python -I -B -X utf8 test_desk_cli.py -v. All jobs and pipes are temporary."""
import contextlib
import ctypes
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).parent))
import desk_cli as cli

KEY = "ae981012" + "a" * 24
SECRET = "不应回显-私有路径-SENSITIVE"
TICKET = "1" * 32


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(value, dict):
        value = json.dumps(value, ensure_ascii=False)
    path.write_text(value, encoding="utf-8")


def fake_status(phase="LOCALIZE", mode="full", **more):
    return dict(mode=mode, phase=phase, version=1, **more)


def fake_live(state="standby", action="reply"):
    return dict(schema=1, ok=True, ready=True, busy=True, state=state, id=KEY,
                phase="LOCALIZE", version=1, action=action,
                ticket=TICKET if action else None, private=SECRET, reported={"current": 1, "total": 2})


class CliTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="desk-cli-test-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.job = self.root / ".cast-jobs" / KEY
        self.ed = self.job / "v001"
        self.ws = cli.workspace(self.ed)
        write(self.job / "status.json", fake_status())
        write(self.job / "source.txt", SECRET)
        write(self.job / ".desk-name", SECRET)
        write(self.job / ".desk-001-LOCALIZE.jsonl", SECRET)

    def invoke(self, *args, code=0, stdin="", include_root=True):
        output, err = io.StringIO(), io.StringIO()
        inp = io.TextIOWrapper(io.BytesIO(stdin.encode("utf-8")), encoding="utf-8")
        prefix = ["--root", str(self.root)] if include_root else []
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(err), patch("sys.stdin", inp):
            exit_code = cli.main(prefix + list(args))
        inp.close()
        self.assertNotIn(SECRET, output.getvalue() + err.getvalue())
        self.assertNotIn(self.root.name, output.getvalue() + err.getvalue())
        self.assertEqual(exit_code, code, output.getvalue())
        if "--text" in args:
            return output.getvalue()
        rows = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertTrue(all(row["ok"] == (not code) for row in rows))
        return rows if "watch" in args else rows[0]

    def test_no_root_in_development(self):
        self.assertEqual(self.invoke("list", include_root=False, code=2)["code"], "ROOT_REQUIRED")

    def test_cli_report_does_not_inspect_outputs(self):
        for phase in ("SPLIT","LOCALIZE","MERGE","DONE"):
            write(self.job/"status.json",fake_status(phase,split_editors=True,model_led=True,
                  active_part="对象二" if phase=="LOCALIZE" else ""))
            with patch.object(cli, "index_of", side_effect=AssertionError("no ledger")):
                item=self.invoke("status",KEY,"--offline")
                self.assertEqual(item["phase"],phase)
                self.assertIn("SPLIT",item["progress"])
                self.assertIn("MERGE",item["progress"])
                self.assertNotIn("exported",item["progress"]["LOCALIZE"])
                if phase=="LOCALIZE":
                    self.assertIn("对象二",self.invoke("status",KEY,"--offline","--text"))
                self.assertEqual(self.invoke("verify",KEY)["scope"],"model_report")
                self.assertIn("由模型核对",self.invoke("verify",KEY,"--text"))

    def test_install_and_inferred_root(self):
        self.assertEqual(self.invoke("doctor", "--offline", code=6)["code"], "INSTALL")
        scripts = self.root / ".agents" / "skills" / "koharu-lettering-zh" / "scripts"
        for filename in ("cast_flow.py", "cast_rollback.py", "desk_review.py"):
            write(scripts / filename, SECRET)
        binary = self.root / ".agents" / "desk" / "bin"
        for filename in ("desk_cli.py", "workspace_tools.py"):
            write(binary / filename, SECRET)
        with patch.object(cli, "__file__", str(binary / "desk_cli.py")):
            result = self.invoke("doctor", "--offline", include_root=False)
            self.assertEqual(result["missing"], [])
            self.assertFalse(result["live"]["connected"])

    def test_cli_diagnostics_are_optional_and_only_include_public_fields(self):
        status = fake_live()
        with patch.object(cli, "exchange", return_value=status):
            self.assertNotIn("cli", self.invoke("live"))
            status["cli"] = dict(channel="desktop", backend="codex", version="0.0.1-alpha.5.1", exe=SECRET)
            self.assertEqual(self.invoke("live")["cli"],
                             dict(channel="desktop", backend="codex", version="0.0.1-alpha.5.1"))
            self.assertIn("桌面内置 CLI 0.0.1-alpha.5.1", self.invoke("live", "--text"))
            self.assertIn("桌面内置 CLI", cli.cli_caption(cli.doctor(self.root, SimpleNamespace(offline=False))["live"]))
            status["cli"].update(channel="standalone", backend="api", version="1.2.3")
            self.assertIn("独立 CLI 1.2.3 · 自定义 API", self.invoke("live", "--text"))
            for key in ("version", "channel", "backend"):
                with patch.dict(status["cli"], {key: SECRET}):
                    self.assertNotIn("cli", self.invoke("live"))

    def test_app_state_never_reports_a_cli_action_or_private_thread(self):
        state = fake_status()
        state.update(entrypoint="codex", desk_app=True, model_led=True, app_thread=SECRET)
        write(self.job / "status.json", state)
        self.assertEqual(self.invoke("status", KEY, "--offline")["state"], "app")
        report = dict(fake_live("app", None), appBase=True, appThread=SECRET)
        with patch.object(cli, "exchange", return_value=report):
            self.assertIn("Codex App", self.invoke("live", "--text"))
            self.assertTrue(self.invoke("live")["app_base"])
            self.assertIsNone(self.invoke("live")["ticket"])
            report.update(action="continue", ticket=TICKET)
            self.assertEqual(self.invoke("live", code=5)["code"], "PROTOCOL")

    def test_resume_progress_kept_separate_from_exports(self):
        r = dict(schema=1, phase="LOCALIZE", version=1, epoch="", state="running",
                 savedAt=1798550550, current=7, total=10, unit="pages", message=SECRET)
        write(self.job / ".desk-resume.json", r)
        write(self.ws / "交付" / "zh-cn" / "001.jpg", SECRET)
        offline = self.invoke("status", KEY, "--offline")
        self.assertIsNone(offline["last_run"]["interrupted"])
        self.assertEqual(offline["progress"]["LOCALIZE"]["exported"], 1)
        self.assertEqual(offline["last_run"]["reported"]["current"], 7)
        with patch.object(cli, "exchange", return_value=fake_live("paused", "continue")):
            self.assertTrue(self.invoke("status", KEY)["last_run"]["interrupted"])
            text = self.invoke("status", KEY, "--text")
            self.assertIn("上次中断", text)
            self.assertIn("上次上报 7/10 页", text)
            self.assertIn("成图 1/", text)
            write(self.job / ".desk-resume.json", dict(r, state="stopped"))
            self.assertFalse(self.invoke("status", KEY)["last_run"]["interrupted"])
            self.assertIn("手动停止", self.invoke("status", KEY, "--text"))
        write(self.job / ".desk-resume.json", dict(r, state="standby"))
        with patch.object(cli, "exchange", return_value=fake_live()):
            self.assertFalse(self.invoke("status", KEY)["last_run"]["interrupted"])

    def test_ignored_checkpoint_after_revision_phase_or_rollback(self):
        r = dict(schema=1, phase="LOCALIZE", version=1, epoch="", state="html",
                 savedAt=1798550550, current=0, total=0, unit="")
        for patch_fields in (dict(version=2), dict(phase="DESIGN"), dict(epoch="a"*32)):
            write(self.job / ".desk-resume.json", dict(r, **patch_fields))
            self.assertNotIn("last_run", self.invoke("status", KEY, "--offline"))
        write(self.job / ".desk-resume.json", dict(r, state=SECRET))
        self.assertIn("checkpoint_unavailable", self.invoke("status", KEY, "--offline")["warnings"])
        write(self.job / ".desk-resume.json", r)
        write(self.job / "status.json", fake_status(resume_phase="DONE"))
        self.assertNotIn("last_run", self.invoke("status", KEY, "--offline"))
        write(self.job / "status.json", fake_status("DONE"))
        self.assertNotIn("last_run", self.invoke("status", KEY, "--offline"))

    def test_unavailable_and_offline_status(self):
        with patch.object(cli, "exchange", side_effect=cli.Problem("OFFLINE")):
            self.assertEqual(self.invoke("live", code=5)["code"], "OFFLINE")
            result = self.invoke("status", KEY[:8])
        self.assertEqual(result["live"]["reason"], "OFFLINE")
        self.assertEqual(result["state"], "unknown")
        self.assertIsNone(result["tools"])
        self.assertIsNone(result["tokens"])

    def test_ambiguous_id_and_missing_task(self):
        write(self.job.parent / (KEY[:8] + "b" * 24) / "status.json", fake_status())
        self.assertEqual(self.invoke("status", KEY[:8], code=3)["code"], "AMBIGUOUS")
        rows = self.invoke("list", "--offline")["items"]
        self.assertEqual(len(rows), 2)
        self.assertEqual({r["short"] for r in rows}, {KEY[:9], KEY[:8] + "b"})
        self.assertEqual(self.invoke("status", "ffff", code=3)["code"], "NOT_FOUND")
        self.assertEqual(self.invoke("status", "../" + SECRET, code=2)["code"], "INVALID_ID")

    def test_malformed_and_duplicate_key(self):
        for value in (fake_status(mode=SECRET), fake_status(phase=SECRET),
                      dict(mode="full", phase="READ", version=True),
                      '{"phase":"DONE","phase":"READ","mode":"full","version":0}',
                      "{" + SECRET, SECRET * 51000):
            write(self.job / "status.json", value)
            self.assertEqual(self.invoke("status", KEY, "--offline", code=4)["code"], "INVALID_DATA")
            self.assertEqual(self.invoke("list", "--offline")["items"][0]["error"], "INVALID_DATA")

    def test_replaced_receipt_is_rejected_before_read(self):
        receipt = self.job / "index" / "001.json"
        write(receipt, {"version": 1})
        old = cli.files(receipt.parent)[receipt.name]
        receipt.rename(receipt.with_suffix(".bak"))
        write(receipt, {"unknown": SECRET})
        with self.assertRaises(cli.Problem) as error:
            cli.metadata(receipt, checked=old)
        self.assertEqual(error.exception.code, "UNSAFE")

    def test_absent_endpoint_and_text_summary(self):
        self.assertEqual(self.invoke("live", code=5)["code"], "OFFLINE")
        row = self.invoke("status", "--text", KEY)
        self.assertIn("工作台未连接", row)
        self.assertIn("简中汉化", row)
        with patch.object(cli, "exchange", return_value=fake_live(action=None)):
            self.assertIn("待机", self.invoke("live", "--text"))

    def test_hardlink_refused(self):
        (self.job / "status.json").unlink()
        os.link(self.job / "source.txt", self.job / "status.json")
        self.assertEqual(self.invoke("status", KEY, "--offline", code=4)["code"], "UNSAFE")

    def test_usage_and_tools(self):
        write(self.job / ".desk-usage.json", dict(EarlierUnknown=True, Sessions=[
            dict(Model=SECRET, Role=SECRET, Total=25, Input=18, Cached=9, Output=7, Reasoning=3),
            dict(Total=4, Input=2, Output=2, Pending=True)]))
        write(self.job / ".desk-metrics.json", dict(schema=1, last_event="review", stages={
            "0:READ": {"workspace": 3, SECRET: 99},
            "1:LOCALIZE": {"workspace": 12, "dispatch": 2, "tool_hint": 1, "standby": 3, "review": 4}
        }))
        detail = self.invoke("status", "--job", KEY[:8], "--offline")
        self.assertEqual(detail["tokens"]["total"], 29)
        self.assertEqual(detail["tokens"]["cached_input"], 9)
        self.assertFalse(detail["tokens"]["complete"])
        self.assertEqual(detail["tools"]["workspace"], 15)
        self.assertEqual(detail["tools"]["errors"], {"tool_hint": 1})
        self.assertEqual(detail["tools"]["dispatch"], 2)
        self.assertEqual(detail["tools"]["last_event"], "review")
        self.assertEqual(detail["tools"]["review"], 4)
        self.assertEqual(detail["progress"]["REVIEW"]["state"], "complete")
        self.assertIn("29 tokens", self.invoke("status", "--text", "--offline", KEY))

    def test_invalid_optional_metadata(self):
        write(self.job / ".desk-usage.json", dict(Sessions=[dict(Total=-2)]))
        write(self.job / ".desk-metrics.json", SECRET)
        data = self.invoke("status", KEY, "--offline")
        self.assertEqual(len(data["warnings"]), 2)
        self.assertIsNone(data["tokens"])
        self.assertIsNone(data["tools"])

    def test_review_and_boundaries(self):
        write(self.job / "status.json", fake_status("REVIEW", resume_phase="DESIGN"))
        self.assertEqual(self.invoke("status", KEY, "--offline")["state"], "review")
        self.invoke("continue", KEY, "--version", "1", "--phase", "REVIEW",
                    "--ticket", TICKET, "--confirm", code=4)
        write(self.job / "status.json", fake_status("READ", resume_phase="LOCALIZE"))
        self.invoke("status", KEY, "--offline", code=4)
        write(self.job / "status.json", fake_status("READ", resume_phase="REVIEW"))
        self.assertEqual(self.invoke("status", KEY, "--offline")["state"], "boundary")

    def test_watch(self):
        with patch.object(cli.time, "sleep") as sleep:
            stream = self.invoke("watch", KEY, "--offline", "--count", "3", "--interval", ".5")
            self.assertEqual(len(stream), 3)
            self.assertEqual(sleep.call_count, 2)
            single = self.invoke("watch", KEY, "--offline", "--count", "4", "--changes-only")
            self.assertEqual(len(single), 1)
            with patch.object(cli, "exchange", return_value=fake_live()):
                self.assertEqual(len(self.invoke("watch", KEY, "--until-action")), 1)
        self.invoke("watch", KEY, "--interval", "nan", code=2)

    def make_delivery(self):
        write(self.job / "status.json", fake_status("DONE", body_count=2, stripped=True))
        write(self.job / "A" / "人物.md", SECRET)
        write(self.job / "A" / "avatars" / "P01.jpg", SECRET)
        for n in range(1, 5):
            write(self.ed / "日文合刊" / f"{n:03}.jpg", SECRET)
            if n <= 2:
                write(self.ed / "B" / "pages" / f"{n:03}.jpg", SECRET)
        write(self.ed / "B" / "pages" / "manifest.json", SECRET)
        ledger = self.ws / "校对台账"
        pages = {"001": "原稿/001.jpg", "002": "原稿/003.png"}
        write(ledger / "页序.json", pages)
        write(self.ws / "验收.txt", "CHECKED")
        for page, original in pages.items():
            write(self.ws / "交付" / "zh-cn" / f"{page}.jpg", SECRET)
            for role, _ in cli.REVIEWERS:
                hashes = {original: "a" * 64, f"交付/zh-cn/{page}.jpg": "b" * 64}
                write(ledger / role / f"{page}.json", dict(page=page, role=role, hashes=hashes,
                                                           observed=SECRET, checked=SECRET, issues=[]))
        destination = self.ws / "交付" / (SECRET + "[中国翻訳].zip")
        with zipfile.ZipFile(destination, "w") as archive:
            archive.writestr("zh-cn/", b"")
            for page in pages:
                archive.writestr(f"zh-cn/{page}.jpg", SECRET, compress_type=zipfile.ZIP_DEFLATED)
        return destination

    def test_review_stale_delivery_without_reading_image(self):
        self.make_delivery()
        page = self.ws / "交付" / "zh-cn" / "001.jpg"
        when = (self.ws / "校对台账" / "版面校对" / "001.json").stat().st_mtime_ns + 6000000000
        os.utime(page, ns=(when, when))
        data = self.invoke("verify", KEY, code=6)
        for _, group in cli.REVIEWERS:
            self.assertEqual(data["reviews"][group]["stale"], ["001"])
            self.assertEqual(data["reviews"][group]["clear"], 1)
        self.assertIn("重审", self.invoke("verify", KEY, "--text", code=6))

    def test_review_stamped_source_changes(self):
        self.make_delivery()
        original = self.ws / "原稿" / "001.jpg"
        write(original, SECRET)
        output = self.ws / "交付" / "zh-cn" / "001.jpg"
        receipt = self.ws / "校对台账" / "原文校对" / "001.json"
        marker = self.ws / "校对台账" / "进度" / "原文校对" / "001.json"
        stamps = [[path.stat().st_size, path.stat().st_mtime_ns // 100] for path in (receipt, original, output)]
        write(marker, dict(raw="001.jpg", role="原文校对", page="001", pending=0, stamps=stamps))
        self.assertEqual(self.invoke("verify", KEY)["reviews"]["source"]["clear"], 2)
        write(original, SECRET + "2")
        result = self.invoke("verify", KEY, code=6)
        self.assertEqual(result["reviews"]["source"]["stale"], ["001"])
        self.assertEqual(result["reviews"]["layout"]["clear"], 2)
        self.assertNotIn(SECRET, str(result))

    def test_structure_accepts_text_only_cast(self):
        self.make_delivery()
        (self.job / "A" / "avatars" / "P01.jpg").unlink()
        check = self.invoke("verify", KEY)
        self.assertNotIn("cast", check["issues"])
        self.assertEqual(check["cast"], {"markdown": True, "portraits": 0})
        (self.job / "A" / "人物.md").unlink()
        self.assertIn("cast", self.invoke("verify", KEY, code=6)["issues"])

    def test_structure_no_manuscript_or_payload_reads(self):
        self.make_delivery()
        allowed = {"status.json", "页序.json", "001.json", "002.json", SECRET + "[中国翻訳].zip"}
        original_open = Path.open
        checked = []

        def limited(path, *args, **kwargs):
            self.assertIn(path.name, allowed)
            checked.append(path)
            return original_open(path, *args, **kwargs)

        with patch.object(Path, "open", new=limited):
            result = self.invoke("verify", KEY)
            data = self.invoke("status", KEY, "--offline")
        self.assertTrue(checked)
        self.assertTrue(result["delivery"]["archive"])
        self.assertEqual(result["reviews"]["source"]["clear"], 2)
        self.assertEqual(data["progress"]["LOCALIZE"]["receipts"]["layout"], 2)
        self.assertEqual(result["scope"], "structure_only")

    def test_incomplete_mismatch_and_pending(self):
        destination = self.make_delivery()
        write(destination, SECRET)
        layout = self.ws / "校对台账" / "版面校对"
        (layout / "002.json").unlink()
        p = layout / "001.json"
        doc = json.loads(p.read_text(encoding="utf-8"))
        doc["hashes"]["交付/zh-cn/001.jpg"] = "e" * 64
        doc["issues"] = [{"fix": SECRET}]
        write(p, doc)
        (self.ws / "交付" / "zh-cn" / "001.jpg").unlink()
        result = self.invoke("verify", KEY, code=6)
        self.assertEqual(result["reviews"]["layout"]["pending"], ["001"])
        self.assertEqual(result["reviews"]["mismatch"], ["001"])
        self.assertEqual(result["reviews"]["layout"]["missing"], ["002"])
        self.assertIn("archive", result["issues"])
        self.assertEqual(result["delivery"]["missing"], ["001"])
        summary = self.invoke("verify", KEY, "--text", code=6)
        self.assertIn("版面校对 缺回执  002", summary)
        self.assertIn("两岗记录版本不一致  001", summary)

    def test_direct_and_markdown_modes(self):
        self.make_delivery()
        write(self.job / "status.json", fake_status("DONE", "localize"))
        self.assertNotIn("cast", self.invoke("verify", KEY))
        write(self.job / "status.json", dict(phase="DONE", mode="md", version=0))
        self.assertNotIn("delivery", self.invoke("verify", KEY))

    def test_valid_commands(self):
        for action in ("reply", "steer", "continue"):
            with self.subTest(action=action):
                args = [action, KEY[:8], "--phase", "LOCALIZE", "--version", "1", "--ticket", TICKET]
                if action == "continue":
                    args.append("--confirm")
                with patch.object(cli, "exchange", return_value=dict(
                        schema=1, ok=True, action=action, accepted=True, body=SECRET)) as server:
                    result = self.invoke(*args, stdin=SECRET)
                    self.assertEqual(result["action"], action)
                    payload = server.call_args.args[1]
                    self.assertEqual(payload["job"], KEY)
                    if action != "continue":
                        self.assertEqual(payload["message"], SECRET)

    def test_not_submitted(self):
        with patch.object(cli, "exchange") as server:
            self.invoke("start", "--source", SECRET, code=2)
            for path in ("https://example.invalid", r"\\server\share", r"C:\path.jpg:secret"):
                self.invoke("start", "--source", path, "--confirm", code=4)
            self.invoke("reply", KEY, "--ticket", TICKET, "--version", "1", "--phase", "READ", code=4)
            self.invoke("steer", KEY, "--ticket", TICKET, "--version", "3", "--phase", "LOCALIZE", code=4)
            self.invoke("reply", KEY, "--ticket", TICKET, "--version", "1", "--phase", "LOCALIZE",
                        stdin="x" * 16001, code=2)
            self.invoke("continue", KEY, "--ticket", TICKET, "--version", "1", "--phase", "LOCALIZE",
                        code=2)
            self.invoke("steer", KEY, "--message", SECRET, code=2)
            server.assert_not_called()

    def test_start_variants(self):
        reply = dict(schema=1, ok=True, accepted=True, action="start")
        with patch.object(cli, "exchange", return_value=reply) as server:
            self.invoke("start", "--source-stdin", "--confirm", "--translate-cover",
                        stdin="C:\\" + SECRET + ".cbz")
            self.assertTrue(server.call_args.args[1]["translate_cover"])
            self.assertTrue(server.call_args.args[1]["translate_sfx"])
            self.invoke("start", "--source", r"C:\test.zip", "--confirm", "--no-translate-sfx")
            self.assertFalse(server.call_args.args[1]["translate_sfx"])
            self.invoke("start", "--ticket", TICKET, "--confirm")
            self.assertNotIn("source", server.call_args.args[1])
            self.assertNotIn("translate_cover", server.call_args.args[1])
            self.assertNotIn("translate_sfx", server.call_args.args[1])
            for flag in ("--translate-sfx", "--no-translate-sfx"):
                self.invoke("start", "--ticket", TICKET, "--confirm", flag, code=2)

    def test_response_whitelist(self):
        with patch.object(cli, "exchange", return_value=fake_live()):
            self.assertEqual(self.invoke("live")["ticket"], TICKET)
            self.assertEqual(self.invoke("status", KEY)["live"]["action"], "reply")
        with patch.object(cli, "exchange", return_value=fake_live(state=SECRET)):
            self.assertEqual(self.invoke("live", code=5)["code"], "PROTOCOL")
        with patch.object(cli, "exchange", return_value=dict(schema=1, ok=False, code=SECRET)):
            self.assertEqual(self.invoke("start", "--ticket", TICKET, "--confirm", code=7)["code"],
                             "UNCERTAIN")


    def attach(self, replies, transport, *options):
        inp, out = io.StringIO(), io.StringIO()
        output = io.StringIO()
        with (patch("sys.stdin", inp), patch("sys.stdout", out), contextlib.redirect_stderr(output),
              patch.object(inp, "isatty", return_value=True),
              patch.object(out, "isatty", return_value=True),
              patch.object(cli, "read_line", side_effect=replies),
              patch.object(cli, "exchange", side_effect=transport)):
            result = cli.main(["--root", str(self.root), "attach", KEY[:8], *options])
        self.assertEqual(result, 0, out.getvalue())
        self.assertNotIn(SECRET, out.getvalue() + output.getvalue())
        self.assertNotIn(TICKET, out.getvalue())
        return out.getvalue()

    def test_visible_replies_only_for_opt_in_terminal(self):
        f = self.job / ".desk-001-LOCALIZE.jsonl"
        def item(title, body):
            return json.dumps(dict(Title=title, At="12-29 11:00:03", Body=body)) + "\n"
        write(f, item("你", SECRET) + item("工具", SECRET) + item("思考", SECRET) +
              item("Codex", "回复示例\n\x1b[31m检查第二页\u202e") + item("版面校对", "复查排版"))
        transport = lambda *_: fake_live()
        self.assertNotIn("回复示例", self.attach(["/last", "/quit"], transport))
        result = self.attach(["", "/verify", "/quit"], transport, "--messages")
        self.assertEqual(result.count("回复示例"), 1)
        self.assertIn("复查排版", result)
        self.assertIn("待核对", result)
        self.assertNotIn("\x1b", result)
        self.assertNotIn("\u202e", result)
        self.assertNotIn("回复示例", self.invoke("status", KEY, "--offline", "--text"))
        self.assertEqual(self.invoke("attach", KEY, "--messages", code=2)["code"], "TERMINAL")

    def test_public_feed_handles_incomplete_lines_and_stage_change(self):
        f = self.job / ".desk-001-LOCALIZE.jsonl"
        example = json.dumps(dict(Title="Codex", At="12-29 11:00:03", Body="仅此一次"))
        write(f, example)
        feed = cli.PublicReplies(self.job)
        self.assertFalse(feed.poll(fake_status()))
        with f.open("a", encoding="utf-8") as stream:
            stream.write("\n")
        self.assertIn("仅此一次", feed.poll(fake_status())[0])
        self.assertFalse(feed.poll(fake_status()))
        self.assertTrue(feed.recent)
        self.assertFalse(feed.poll(fake_status("DESIGN")))
        self.assertFalse(feed.recent)
        with self.assertRaises(cli.Problem):
            os.link(f, self.job / ".desk-000-READ.jsonl")
            feed.poll(fake_status("READ"))

    def test_public_feed_forgets_removed_or_truncated_journal(self):
        f = self.job / ".desk-001-LOCALIZE.jsonl"
        row = fake_status()
        entry = json.dumps(dict(Title="Codex", At="12-29 11:00:03", Body="临时文字")) + "\n"
        write(f, entry)
        feed = cli.PublicReplies(self.job)
        self.assertTrue(feed.poll(row))
        f.unlink()
        self.assertFalse(feed.poll(row))
        self.assertFalse(feed.recent)
        write(f, entry)
        self.assertTrue(feed.poll(row))
        write(f, "{")
        self.assertFalse(feed.poll(row))
        self.assertFalse(feed.recent)

    def test_last_after_gui_deletes_while_typing(self):
        f = self.job / ".desk-001-LOCALIZE.jsonl"
        write(f, json.dumps(dict(Title="Codex", At="12-29 11:00:03", Body="删前消息")) + "\n")
        def input_lines():
            f.unlink()
            yield "/last"
            yield "/quit"
        text = self.attach(input_lines(), lambda *_: fake_live(), "--messages")
        self.assertEqual(text.count("删前消息"), 1)
        self.assertIn("本节点暂无公开消息", text)

    def test_interactive_input_is_editable_unless_private(self):
        err = io.StringIO()
        with (contextlib.redirect_stderr(err), patch("builtins.input", return_value=SECRET) as normal,
              patch.object(cli.getpass, "getpass", return_value=SECRET) as hidden):
            self.assertEqual(cli.read_line("消息 > "), SECRET)
            normal.assert_called_once()
            hidden.assert_not_called()
            self.assertEqual(cli.read_line("消息 > ", True), SECRET)
            hidden.assert_called_once()
        self.assertNotIn(SECRET, err.getvalue())

    def test_attach_turns_are_bound_and_never_auto_retried(self):
        observed = []

        def transport(root, request):
            if request["command"] == "live":
                return fake_live() if len(observed) == 0 else fake_live("running", "steer")
            observed.append(request)
            if len(observed) == 1:
                return dict(schema=1, ok=False, code="STALE")
            return dict(schema=1, ok=True, accepted=True, action=request["command"])

        text = self.attach(["/help", "", SECRET, "/quit-other", "//" + SECRET, "/quit"], transport)
        self.assertIn("STALE", text)
        self.assertEqual([row["command"] for row in observed], ["reply", "steer"])
        self.assertEqual(observed[1]["message"], "/" + SECRET)
        self.assertTrue(all(row["job"] == KEY and row["ticket"] == TICKET for row in observed))

    def test_attach_gate_and_explicit_continue(self):
        requests = []

        def transport(root, msg):
            if msg["command"] == "live":
                return fake_live("paused", "continue")
            requests.append(msg)
            return dict(schema=1, ok=True, accepted=True, action="continue")

        self.attach([SECRET, "/continue", "/continue --confirm", "/quit"], transport)
        self.assertEqual(len(requests), 1)
        self.assertTrue(requests[0]["confirm"])
        self.assertNotIn("message", requests[0])
        self.assertEqual(self.invoke("attach", KEY, code=2)["code"], "TERMINAL")

    def test_visible_reply_follows_accepted_turn(self):
        events = [fake_live(), dict(schema=1, ok=True, action="reply", accepted=True),
                  fake_live("running", "steer"), fake_live()]
        with patch.object(cli.time, "sleep") as nap:
            text = self.attach([SECRET, "/quit"], lambda *_: events.pop(0), "--messages")
            nap.assert_called_once()
        self.assertIn("正在跟进回复", text)
        self.assertFalse(events)

    def test_attach_watch_stops_at_standby(self):
        replies = [fake_live("running", "steer"), fake_live("running", "steer"), fake_live()]
        with patch.object(cli.time, "sleep") as nap:
            self.attach(["/watch", "/quit"], lambda *_: replies.pop(0))
            nap.assert_called_once()
        self.assertEqual(replies, [])

    @unittest.skipUnless(os.name == "nt", "Windows named pipes")
    def test_local_pipe(self):
        # The server is this same Python process, on a per-test random temporary root.
        from ctypes import wintypes as wt
        api = ctypes.WinDLL("kernel32", use_last_error=True)
        api.CreateNamedPipeW.restype = wt.HANDLE
        pipe = wt.HANDLE(api.CreateNamedPipeW(cli.pipe_name(self.root), 3, 8, 1, 4096, 4096, 0, None))
        self.assertNotEqual(pipe.value, wt.HANDLE(-1).value)
        received = []
        errors = []

        def serve():
            try:
                if not api.ConnectNamedPipe(pipe, None) and ctypes.get_last_error() != 535:
                    raise ctypes.WinError(ctypes.get_last_error())
                buffer, n = ctypes.create_string_buffer(4096), wt.DWORD()
                if not api.ReadFile(pipe, buffer, len(buffer), ctypes.byref(n), None):
                    raise ctypes.WinError(ctypes.get_last_error())
                received.append(json.loads(buffer.raw[:n.value]))
                reply = (json.dumps(fake_live()) + "\n").encode()
                for part in (reply[:15], reply[15:]):
                    if not api.WriteFile(pipe, part, len(part), ctypes.byref(n), None):
                        raise ctypes.WinError(ctypes.get_last_error())
                api.FlushFileBuffers(pipe)
            except Exception as exc:
                errors.append(exc)
            finally:
                api.DisconnectNamedPipe(pipe)
                api.CloseHandle(pipe)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        result = self.invoke("live", KEY)
        thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertFalse(errors, str(errors))
        self.assertEqual(result["ticket"], TICKET)
        self.assertEqual(received, [{"schema": 1, "command": "live", "job": KEY}])


if __name__ == "__main__":
    unittest.main()

