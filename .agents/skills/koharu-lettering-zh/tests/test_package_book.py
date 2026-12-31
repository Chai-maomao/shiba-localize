"""Synthetic local images only. No access to any project or application."""
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile, ZIP_STORED, ZIP_DEFLATED

from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from package_book import package, package_name


def digest(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


class Book(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = root = Path(temp.name)
        self.zh = root / "zh-cn"
        self.zh.mkdir()
        self.src = root / "工程" / "原稿"
        self.src.mkdir(parents=True)
        self.snap = root / "印字.json"
        self.reader = root / "对照阅读.html"
        self.dest = root / "架空！[中国翻訳].zip"
        self.cfg, self.pages = [], []
        for i in range(1, 3):
            orig, final = self.src / f"{i-1}.jpg", self.zh / f"{i:03d}.jpg"
            for j, f in enumerate([orig, final]):
                Image.new("RGB", (7, 8), (i*100, j*200, 130)).save(f)
            pair = hashlib.sha256((digest(orig) + digest(final)).encode()).hexdigest()
            self.pages.append(dict(id=str(i), size=dict(width=7, height=8), layers=[]))
            self.cfg.append(dict(page=i, pageId=str(i), imageId=pair, size=[7, 8],
                                 source=orig.name, final=final.name))
        self.write_data()

    def write_data(self):
        self.snap.write_text(json.dumps(self.pages), "utf8")
        self.reader.write_text('<script type="application/json" id="kr-config">'
                               + json.dumps(dict(pages=self.cfg)) + '</script>', "utf8")

    def make(self, check=False):
        return package(self.root, "架空！", 2, self.snap, self.reader, check)

    def test_build_and_reuse(self):
        self.assertEqual(self.make(), (self.dest, True))
        with ZipFile(self.dest) as z:
            self.assertEqual(z.namelist(), ["zh-cn/", "zh-cn/001.jpg", "zh-cn/002.jpg"])
            self.assertEqual([i.compress_type for i in z.infolist()],
                             [ZIP_STORED, ZIP_DEFLATED, ZIP_DEFLATED])
            self.assertEqual(z.read("zh-cn/001.jpg"), (self.zh/"001.jpg").read_bytes())
            self.assertIsNone(z.testzip())
        before = self.dest.stat().st_mtime_ns
        self.assertEqual(self.make(), (self.dest, False))
        self.assertEqual(self.make(True), (self.dest, False))
        self.assertEqual(before, self.dest.stat().st_mtime_ns)

    def test_title(self):
        self.assertEqual(package_name("架空！[中国翻訳]"), self.dest.name)
        for bad in ("../误", "错.zip", "错.ZIP", "", "[中国翻訳]"):
            with self.assertRaises(ValueError):
                package_name(bad)

    def test_does_not_build_during_verification(self):
        with self.assertRaises(ValueError):
            self.make(True)
        self.assertFalse(self.dest.exists())

    def test_gap(self):
        (self.zh/"002.jpg").rename(self.zh/"003.jpg")
        with self.assertRaises(ValueError):
            self.make()

    def test_unwanted_file(self):
        (self.zh/"邮件.txt").touch()
        with self.assertRaises(ValueError):
            self.make()

    def test_wrong_format(self):
        Image.new("RGB", (7, 8)).save(self.zh/"001.jpg", "PNG")
        with self.assertRaisesRegex(ValueError, "JPEG"):
            self.make()

    def test_wrong_size(self):
        self.pages[1]["size"]["width"] = 42
        self.write_data()
        with self.assertRaisesRegex(ValueError, "尺寸"):
            self.make()

    def test_wrong_page(self):
        self.cfg[0]["pageId"] = "2"
        self.write_data()
        with self.assertRaisesRegex(ValueError, "页 ID"):
            self.make()

    def test_different_source(self):
        (self.src/"0.jpg").write_bytes((self.src/"1.jpg").read_bytes())
        with self.assertRaisesRegex(ValueError, "稿次"):
            self.make()

    def test_alternate_source_folder(self):
        dst = self.src.with_name("原图")
        self.src.rename(dst)
        self.assertEqual(self.make(), (self.dest, True))
        (dst/"0.jpg").write_bytes((dst/"1.jpg").read_bytes())
        with self.assertRaisesRegex(ValueError, "稿次"):
            self.make(True)

    def test_same_size_wrong_version(self):
        (self.zh/"001.jpg").write_bytes((self.zh/"002.jpg").read_bytes())
        with self.assertRaisesRegex(ValueError, "稿次"):
            self.make()

    def test_protect_existing(self):
        with ZipFile(self.dest, "w", ZIP_DEFLATED) as z:
            for name in ["001.jpg", "002.jpg"]:
                z.write(self.zh/name, "zh-cn/"+name)
        before = self.dest.read_bytes()
        with self.assertRaisesRegex(ValueError, "首项"):
            self.make()
        self.assertEqual(before, self.dest.read_bytes())

    def test_stale_package_same_structure(self):
        with ZipFile(self.dest, "w", ZIP_DEFLATED) as z:
            z.write(self.zh, "zh-cn/", compress_type=ZIP_STORED)
            z.write(self.zh/"002.jpg", "zh-cn/001.jpg")
            z.write(self.zh/"001.jpg", "zh-cn/002.jpg")
        before = self.dest.read_bytes()
        with self.assertRaises(ValueError):
            self.make(True)
        self.assertEqual(before, self.dest.read_bytes())

    def test_stored_pages_rejected(self):
        with ZipFile(self.dest, "w", ZIP_STORED) as z:
            z.write(self.zh, "zh-cn/")
            for name in ["001.jpg", "002.jpg"]:
                z.write(self.zh/name, "zh-cn/"+name)
        with self.assertRaisesRegex(ValueError, "Deflate"):
            self.make(True)

    def test_reversed_entries_rejected(self):
        with ZipFile(self.dest, "w", ZIP_DEFLATED) as z:
            z.write(self.zh, "zh-cn/", compress_type=ZIP_STORED)
            for name in ["002.jpg", "001.jpg"]:
                z.write(self.zh/name, "zh-cn/"+name)
        with self.assertRaisesRegex(ValueError, "按序"):
            self.make(True)
