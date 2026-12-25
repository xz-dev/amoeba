"""Recollect from changed copies; never edit the installed packages or the hand counts."""

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import amoeba_core
import amoeba_frontend

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from self.index import _verdict


class Differences(unittest.TestCase):
    def test_independent_edits_and_restoration(self):
        work = Path(self.enterContext(TemporaryDirectory(dir='/var/tmp')))
        for folder in ('tests/integration', 'self', 'examples/retry/cases'):
            (work / folder).mkdir(parents=True)
        for path in ('self/indent_cases.json', 'self/response_cursor.json', 'examples/retry/cases/orders.al', 'examples/retry/cases/cases.json'):
            shutil.copyfile(path, work / path)
        for package in (amoeba_frontend, amoeba_core):
            shutil.copytree(Path(package.__file__).parent, work / package.__name__,
                            ignore=shutil.ignore_patterns('__pycache__'))
        for probe, model, implementation, rule, logic, changed, expected in (
            ('indent', 'self/indent.al', 'amoeba_frontend/layout_reader.py',
             'if 原 > 新 ∨ 新 > 原 { return false }', 'not prefix.startswith(parent)', 'len(prefix) < len(parent)', False),
            ('cursor', 'self/response_cursor.al', 'amoeba_core/simulation.py',
             '位置 > 状态.已返回', "\n            raise _Stop(node, 'responses_exhausted')",
             "\n            events.append(events[-1])\n            raise _Stop(node, 'responses_exhausted')", 1),
        ):
            script = f'tests/integration/test_{probe}_model.py'
            shutil.copyfile(script, work / script)
            source = Path(model).read_text()
            code = (work / implementation).read_text()
            self.assertEqual(source.count(rule), 1)
            self.assertEqual(code.count(logic), 1)
            for edit_model, edit_code, verdict in ((False, False, '一致'), (True, False, '模型偏差'),
                                                   (False, True, '实现偏差'), (True, True, '共同错误'),
                                                   (False, False, '一致')):
                with self.subTest(probe=probe, verdict=verdict):
                    replacement = '' if probe == 'indent' else '位置 ≥ 状态.已返回'
                    (work / model).write_text(source.replace(rule, replacement) if edit_model else source)
                    (work / implementation).write_text(code.replace(logic, changed) if edit_code else code)
                    raw = subprocess.check_output([
                        sys.executable, '-IB', '-c', ('import json,runpy,sys;sys.path.insert(0,".");'
                                                      'print(json.dumps(runpy.run_path(sys.argv[1])["observations"]()))'), script,
                    ], cwd=work, timeout=30)
                    normal, boundary, *_ = json.loads(raw)
                    self.assertEqual(boundary['kind'], 'boundary')
                    self.assertEqual(boundary['expected'], expected)
                    self.assertTrue(boundary['hits'])
                    self.assertEqual(_verdict(boundary), verdict)
                    if probe == 'indent':
                        self.assertEqual(_verdict(normal), '一致')
