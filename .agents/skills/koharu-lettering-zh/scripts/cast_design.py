"""Offline adapter for the isolated designer. No job, source or sibling directory input."""
import base64
import re
import json
from pathlib import Path
import sys

from cast_flow import check_path, require, snapshot, write, Fault, MD
from cast_pages import render, verify


def run(work, action):
    require(work.name == "B", "DESIGN_ONLY")
    data, _, _ = snapshot(work / "input")
    layout = check_path(work / "layout.json")
    if action == "brief":
        md=(work / "input" / MD).read_text(encoding="utf-8-sig")
        md=re.sub(r"(?m)^-[ \t]*插页理由[：:].*$","",md)
        return dict(placement=data["anchors"],markdown=md,notice=data["notice"],
                    layout=json.loads(layout.read_text(encoding="utf-8-sig")))
    if action == "attempt":
        from cast_trial import attempt
        return attempt(work,data,layout,sys.stdin.read())
    if action == "hold":
        from cast_trial import save_trial
        from cast_pages import build
        manifest=work/'pages'/'manifest.json'
        limits=json.loads(check_path(manifest).read_text(encoding='utf8')).get('limits') if manifest.exists() else None
        html,_=build(work,data,'ja',limits)
        raw=layout.read_text(encoding='utf-8-sig')
        return dict(file=save_trial(work,raw,html,"REVIEW","此版已生成，制页岗尚未确认通过。请核对工作动态中的复核意见。"))
    if action == "render":
        submission = json.load(sys.stdin)
        require(submission["placement"] == data["anchors"], "INSERT_PLAN")
        require(submission["layout"]["lang"] == "ja", "LANGUAGE")
        write(layout, submission["layout"])
        render(work)
        return None
    require(action == "proof", "COMMAND")
    files = verify(work, data, "ja")
    return [base64.b64encode(check_path(work / "pages" / n).read_bytes()).decode("ascii") for n in files]


if __name__ == "__main__":
    try:
        print(json.dumps(run(Path.cwd(), sys.argv[1]), ensure_ascii=False))
    except Fault as exc:
        print("BLOCKED", exc.args[0])
        sys.exit(2)
    except Exception:
        print("BLOCKED LAYOUT")
        sys.exit(2)
