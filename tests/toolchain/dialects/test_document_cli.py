"""Run in the independent reader installation, not in the source tree."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

CLI = Path(sys.executable).with_name('amoeba')
DIALECT = 'amoeba-example-python:same'
ORIGINAL = '# 🧭 选谁？\r\ndef 选(结果, 备用):\r\n    结果?\r\n    return 备用\r\n'


class DocumentCLI(unittest.TestCase):
    def query(self, text=None, *, status=0, dialect=DIALECT, at='3:5'):
        args = [CLI, 'document', 'choose.personal', '--trusted-dialect', dialect, '--at', at, '--json']
        if text is not None:
            args.append('--stdin')
        result = subprocess.run(args, input=text.encode() if text is not None else None,
                                capture_output=True, timeout=10, check=False)
        self.assertEqual(result.returncode, status, (result.stdout, result.stderr))
        return json.loads(result.stdout)

    def test_unsaved_chinese_reference_does_not_use_the_disk_version(self):
        disk = self.query()
        self.assertEqual(disk['definition']['column'], 7)
        self.assertIn('结果', disk['completions'])
        broken = ORIGINAL.replace('结果', '查询结果', 1)
        error = self.query(broken, status=1)
        problem, = error['diagnostics']
        self.assertEqual((problem['line'], problem['column']), (3, 5))
        self.assertEqual(broken[problem['start']:problem['end']], '结果')
        self.assertIsNone(error['definition'])
        corrected = ORIGINAL.replace('结果', '查询结果')
        fixed = self.query(corrected)
        self.assertFalse(fixed['diagnostics'])
        self.assertEqual(len({d['version'] for d in (disk, error, fixed)}), 3)
        target = fixed['definition']
        self.assertEqual((target['line'], target['column']), (2, 7))
        self.assertEqual(corrected[target['start']:target['end']], '查询结果')
        self.assertIn('查询结果', fixed['completions'])
        self.assertNotIn('结果', fixed['completions'])
        self.assertEqual(self.query(), disk)
        self.assertEqual(Path('choose.personal').read_bytes(), ORIGINAL.encode())

    def test_completion_at_identifier_end_does_not_extend_the_definition(self):
        text = 'def 选(查, 查询):\n    return 查\n'
        answer = self.query(text, at='2:13')
        self.assertIn('查询', answer['completions'])
        self.assertIsNone(answer['definition'])
        self.assertFalse(self.query(text, at='3:1')['completions'])

    def test_syntax_error_is_local_to_the_unsaved_text(self):
        extra = ORIGINAL.replace('结果?', '结果??')
        error, = self.query(extra, status=1)['diagnostics']
        self.assertEqual((error['line'], error['column']), (3, 7))
        self.assertEqual(extra[error['start']:error['end']], '?')
        for expression, marker in (('"""', '"'), ('备用 + """', '"'), ('(备用', '(')):
            broken = ORIGINAL.replace('return 备用', 'return ' + expression)
            problem, = self.query(broken, status=1)['diagnostics']
            self.assertEqual(problem['line'], 4)
            self.assertEqual(problem['start'], broken.index(marker, broken.index('return')))
            self.assertEqual(broken[problem['start']:problem['end']], marker)
        self.assertEqual(self.query(ORIGINAL)['diagnostics'], [])

    def test_no_implicit_mode_or_file_lookup(self):
        Path('choose.personal').unlink()
        self.assertEqual(self.query(ORIGINAL)['status'], 'checked')
        self.assertEqual(self.query(ORIGINAL, dialect='amoeba-example-python:plain', status=1)['status'], 'error')
        for dialect in ('./personal_python.py:same', 'amoeba-example-python:missing'):
            self.assertEqual(self.query(ORIGINAL, dialect=dialect, status=2)['status'], 'error')
        self.assertEqual(self.query(ORIGINAL, at='3:0', status=2)['status'], 'error')
        self.assertFalse(Path('choose.personal').exists())

    def setUp(self):
        with Path('choose.personal').open('xb') as f:
            f.write(ORIGINAL.encode())
        self.addCleanup(Path('choose.personal').unlink, missing_ok=True)
