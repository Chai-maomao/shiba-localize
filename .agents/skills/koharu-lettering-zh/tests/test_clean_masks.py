"""A text-attached mask inherits the parent's switch in the native clean view."""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from book_check import clean_issues


class Masks(unittest.TestCase):
    def setUp(self):
        mask = dict(kind="mask", id="m", mode="add", visible=True, offset=[3, 4], children=[])
        word = dict(kind="text", id="t", content="字", visible=True, children=[mask])
        art = dict(kind="image", id="a", visible=True, children=[])
        self.page = dict(id="p", layers=[word, art])
        self.clean = copy.deepcopy(self.page)
        self.word, self.art = self.clean["layers"]
        self.word["visible"] = False
        self.mask = self.word["children"][0]

    def issues(self):
        return clean_issues(self.page, self.clean, set())

    def test_text_mask_inherits(self):
        self.assertEqual(self.issues(), [])

    def test_switch(self):
        self.mask["visible"] = False
        self.assertTrue(self.issues())

    def test_changed_offset(self):
        self.mask["offset"][0] += 1
        self.assertTrue(self.issues())

    def test_reparented(self):
        self.art["children"].append(self.word["children"].pop())
        self.assertTrue(self.issues())

    def test_art_switch(self):
        self.art["visible"] = False
        self.assertTrue(self.issues())

    def test_group_hidden(self):
        for snap, flag in ((self.page, True), (self.clean, False)):
            snap["layers"] = [dict(id="g", kind="group", visible=flag, children=snap["layers"][:1])]
        self.assertTrue(self.issues())

    def test_mask_under_art(self):
        for snap in (self.page, self.clean):
            t, a = snap["layers"]
            a["children"].append(t["children"].pop())
        self.art["children"][0]["visible"] = False
        self.assertTrue(self.issues())
