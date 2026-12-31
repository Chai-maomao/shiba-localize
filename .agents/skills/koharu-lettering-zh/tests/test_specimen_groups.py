"""Synthetic fixtures for group count, older proof IDs and optional groups."""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from specimen import build


class Groups(unittest.TestCase):
    def make(self, count, optional=(), grouped=True):
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)
            Image.new('RGB', (60, 60), 'white').save(d/'sample.png')
            groups = []
            for i in range(count):
                sample = dict(file='sample.png', page=1, box=[0, 0, 50, 50], caption='春')
                if grouped:
                    sample.update(use='试字', zh='春')
                groups.append(dict(name=f'笔形{i}', cue='横画与转笔', demo='春',
                                   optional=i in optional, samples=[sample]))
            config = dict(title='独立测试', groups=groups, fonts=['测试'])
            path, out = d/'in.json', d/'out.html'
            path.write_text(json.dumps(config), 'utf8')
            with patch('specimen.render_samples', return_value=[dict(name='测试')]):
                build(d, path, out)
            if grouped:
                return json.loads(re.search('id="data">(.*?)</script>', out.read_text('utf8'))[1])
            return out.read_text('utf8')

    def test_headings_and_black_face(self):
        proof = self.make(7, (5, 6))
        self.assertEqual('ABCDEFG', ''.join(g['key'] for g in proof['groups']))
        self.assertEqual(['F', 'G'], [g['key'] for g in proof['groups'] if g['optional']])
        self.assertFalse(self.make(5)['groups'][4]['optional'])
        self.assertEqual(self.make(5, (4,))['key'], self.make(5, (4,))['key'])
        self.assertIn('独立测试', self.make(5, (4,), False))

    def test_reject_invalid_options(self):
        for args in [(2, (0,)), (8,), (0,), (5, (), False), (6, (5,), False), (3, (1,), False)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.make(*args)


if __name__ == '__main__':
    unittest.main()
