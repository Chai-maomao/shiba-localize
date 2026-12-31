"""Offline interaction checks with synthetic images, local Node Playwright and Chrome."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
import compare
import reader


class ReviewClicks(unittest.TestCase):
    def test_clicks_and_drags(self):
        node = shutil.which("node")
        browser = next((p for p in (os.getenv("CHROMIUM"), shutil.which("chromium"),
                                    shutil.which("google-chrome"),
                                    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                                    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
                        if p and Path(p).is_file()), None)
        if not node or not browser:
            self.skipTest("需要本机 Node 和 Chromium 浏览器")
        if subprocess.run([node, "-e", "require.resolve('playwright')"], cwd=HERE,
                          stderr=subprocess.DEVNULL).returncode:
            self.skipTest("本机 Node 未找到 Playwright")
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            work = Path(tmp)
            for role, tone in (("source", 212), ("final", 246)):
                Image.new("L", (900, 1250), tone).save(work / (role + ".png"))
            page = dict(source="source.png", final="final.png")
            out = work / "reader.html"
            out.write_text(reader.build(dict(title="模拟读本", pages=[page]), work, out), "utf8")
            item = dict(**page, page=1, id="test", label="模拟", note="", box=[100, 112, 660, 940],
                        previous=page["source"], clean=page["final"])
            manifest = work / "crop.json"
            manifest.write_text(json.dumps(dict(title="模拟校样", items=[item])), "utf8")
            compare.render(manifest, work / "crop.html")
            subprocess.run([node, HERE / "review_clicks.cjs", browser], cwd=work, check=True,
                           env=dict(os.environ, TEMP=tmp, TMP=tmp, TMPDIR=tmp), timeout=90)


if __name__ == "__main__":
    unittest.main()
