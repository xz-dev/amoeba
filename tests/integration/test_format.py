"""Only explicit formatting writes files; the same SDK formats other spellings."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from amoeba_frontend import SPELLINGS, parse, read_layout
from amoeba_sdk import Unsupported, format_source

SOURCE = '''from "./订单 && 归档.al" import 订单
配送单 := 订单 && { 运费: 自然数 }
自取单 := 订单 && { 取货码: 自然数 }
交付单 := 配送单 || 自取单

需复核(单: 交付单, 抽查: 布尔): 布尔 {
    // 保留原话：&& 和 ||
    if 抽查 || !单.会员 && 单.金额 >= 100 {
        return true
    }
    return false
}
'''
EXPECTED = '''from "./订单 && 归档.al" import 订单
配送单 := 订单 ∩ { 运费: 自然数 }
自取单 := 订单 ∩ { 取货码: 自然数 }
交付单 := 配送单 ∪ 自取单

需复核(单: 交付单, 抽查: 布尔): 布尔 {
	// 保留原话：&& 和 ||
	if 抽查 ∨ ¬单.会员 ∧ 单.金额 ≥ 100 {
		return true
	}
	return false
}
'''


class Formatting(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(TemporaryDirectory(dir='/var/tmp')))
        self.root = self.work / '报表'
        self.root.mkdir()
        self.file = self.root / '交付.al'

    def cli(self, *args, status=0):
        result = subprocess.run([sys.executable, '-B', '-m', 'amoeba_cli', *args], capture_output=True,
                                text=True, timeout=10, check=False)
        self.assertEqual(result.returncode, status, result.stderr + result.stdout)
        return result.stdout

    def test_local_spelling_is_not_a_global_replacement(self):
        text = '判断(x: A || B){return x.启用 || false} // ||'
        local = {**SPELLINGS, 'or': '||'}
        self.assertEqual(format_source(text, 'm', read_layout, local), text.replace('A || B', 'A ∪ B'))
        for rules in ({'union': '∪'}, {**local, 'or': '&&'}):
            with self.assertRaises(Unsupported):
                format_source(text, 'm', read_layout, rules)

    def test_format_preserves_import_without_opening_it(self):
        self.file.write_text(SOURCE)
        self.cli('--format', self.file)
        self.assertEqual(self.file.read_text(), EXPECTED)
        stat = self.file.stat()
        report = json.loads(self.cli('--json', '--format', self.file))
        self.assertEqual(report['files'][0]['status'], 'unchanged')
        self.assertEqual(self.file.stat().st_mtime_ns, stat.st_mtime_ns)
        self.assertEqual(self.file.read_text(), EXPECTED)

    def test_inline_types_conditions_and_quoted_lines(self):
        src = ('A := X || Y && Z\r\nB := (X || Y) && Z\r\n'
               '免收(单: 配送单 || 自取单): 布尔 { return 单.会员 || 单.金额 >= 100 }\r\n'
               '原文(){\r\n   return "A""B \\n { // >= ! || &&\r\n   }  " // "x"\r\n}')
        expected = ('A := X ∪ Y ∩ Z\r\nB := (X ∪ Y) ∩ Z\r\n'
                    '免收(单: 配送单 ∪ 自取单): 布尔 { return 单.会员 ∨ 单.金额 ≥ 100 }\r\n'
                    '原文(){\r\n\treturn "A""B \\n { // >= ! || &&\r\n   }  " // "x"\r\n}')
        self.file.write_bytes(src.encode())
        for _ in range(2):
            self.cli('--format', self.file)
            self.assertEqual(self.file.read_bytes(), expected.encode())
        program, errors = parse(expected, 'm')
        self.assertFalse(errors)
        self.assertEqual(program.functions[1].span.start, expected.index('原文'))
        value = program.functions[1].body[0].value.value
        self.assertEqual(value, 'A"B \\n { // >= ! || &&\r\n   }  ')

    def test_directory_skips_links_and_preserves_bad_files(self):
        nested = self.root / '子目录'
        nested.mkdir()
        outside = self.work / '外部.al'
        self.file.write_text(SOURCE)
        inside = nested / '交付.al'
        inside.write_text(SOURCE)
        outside.write_text(SOURCE)
        note = nested / '说明.txt'
        note.write_text(SOURCE)
        (nested / 'link.al').symlink_to(outside)
        (nested / 'loop').symlink_to(self.root)
        bad = nested / '坏.al'
        broken = '入口(){\n  return "不闭合 && }'
        bad.write_text(broken)
        for _ in range(2):
            report = self.cli('--format', self.root, '--json', status=1)
            self.assertIn('坏.al', report)
            self.assertIn('line', report)
            self.assertEqual([p.read_text() for p in (self.file, inside)], [EXPECTED, EXPECTED])
            self.assertEqual([p.read_text() for p in (outside, note, bad)], [SOURCE, SOURCE, broken])
        for path in (nested / 'link.al', nested / 'loop' / '交付.al'):
            self.cli('--format', path, status=1)
        self.assertEqual(outside.read_text(), SOURCE)

    def test_only_one_explicit_nonempty_path_can_authorize_writes(self):
        self.file.write_text(SOURCE)
        for args in [('--f', self.file), ('--format', self.file, '--format', self.file),
                     ('--format', self.file, 'check', self.file, '--entry', '需复核')]:
            self.cli(*args, status=2)
            self.assertEqual(self.file.read_text(), SOURCE)
        result = subprocess.run([sys.executable, '-B', '-m', 'amoeba_cli', '--format', ''],
                                cwd=self.work, capture_output=True, timeout=10, check=False)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b'--format', result.stderr)
        self.assertEqual(self.file.read_text(), SOURCE)

    def test_ordinary_check_never_formats_or_executes(self):
        src = '入口(){\n   while true { }\n   return !false\n}'
        self.file.write_text(src)
        self.cli('check', self.file, '--entry', '入口')
        self.assertEqual(self.file.read_text(), src)
        self.cli('--format', self.file)
        self.assertEqual(self.file.read_text(), '入口(){\n\twhile true { }\n\treturn ¬false\n}')
