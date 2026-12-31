"""Font ordering uses submitted selections only and never expands the set of faces."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import font_usage as history


class RecentFaces(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "最近选字.json"
        change = patch.object(history, "location", return_value=self.path)
        change.start()
        self.addCleanup(change.stop)
        self.pool = [{"name":"宋体"}, {"name":"圆体 OTF","sha256":"a"*64},
                     {"name":"行书"}, {"name":"圆体 TTF","sha256":"b"*64}]

    def order(self):
        return [f["name"] for f in history.ordered(self.pool)]

    def test_group_order_then_previous_then_unused(self):
        history.remember([dict(font="行书"),dict(font="宋体")])
        history.remember([dict(font="圆体 TTF",sha256="b"*64),dict(font="宋体"),
                          dict(font="草稿",enabled=False),dict(font="圆体 TTF",sha256="b"*64)])
        self.assertEqual(self.order(),["圆体 TTF","宋体","行书","圆体 OTF"])
        self.assertEqual([row["name"] for row in history.recent()],["圆体 TTF","宋体","行书"])
        history.remember([dict(font="宋体"),dict(font="没装的字体")])
        self.assertEqual(self.order(),["宋体","圆体 TTF","行书","圆体 OTF"])

    def test_alias_and_privacy(self):
        history.remember([dict(font="不同客户端的名称",sha256="a"*64,title="不存书名",samples=[1],group="B")])
        self.assertEqual(self.order()[0],"圆体 OTF")
        self.assertEqual(set(json.loads(self.path.read_text("utf-8"))[0]),{"name","sha256","index"})

    def test_no_history_and_failed_save_do_not_block(self):
        self.path.write_text("bad", encoding="utf-8")
        with patch("os.replace",side_effect=PermissionError):
            history.remember([dict(font="行书")])
        self.assertEqual(history.ordered(self.pool),self.pool)
        self.assertEqual(list(self.path.parent.iterdir()),[self.path])


if __name__ == "__main__":
    unittest.main()
