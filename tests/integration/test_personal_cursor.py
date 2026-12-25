import sys
import unittest
from dataclasses import replace
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from amoeba_core import analyze, simulate
from amoeba_language import read_module
from amoeba_sdk import Environment, same_structure

MODEL = Path(__file__).resolve().parents[2] / 'self/response_cursor.al'
PERSONAL = MODEL.with_name('response_cursor_personal.al')
INPUTS = {'R1': ('超时', '成功', '拒绝'), 'R5': ('超时',)}
SUCCESS = {'超时': False, '成功': True, '拒绝': False}


class PersonalCursor(unittest.TestCase):
    def check_model(self, text, before, after, extra):
        boundary = f'if 位置 {before} 状态.已返回'
        self.assertEqual(text.count(boundary), 1)
        symbol = after if extra else before
        text = text.replace(boundary, f'if 位置 {symbol} 状态.已返回')
        read = read_module(text, MODEL.name)
        self.assertFalse(read.diagnostics)
        self.assertIsNone(read.pending)
        analysis = analyze(read.program, Environment(read.version))
        self.assertFalse(analysis.diagnostics)
        cursor = analysis.definition('响应游标')
        next_item = cursor.body[1]
        self.assertEqual(next_item.name, '下一项')
        condition = next_item.body[1].body[1].condition
        span = condition.span
        self.assertTrue(cursor.span.start <= span.start < span.end <= cursor.span.end)
        self.assertEqual(condition.operator, '>=' if extra else '>')
        self.assertEqual(text[span.start:span.end], f'位置 {symbol} 状态.已返回')
        for entry, responses in INPUTS.items():
            call = analysis.definition(entry).body[-1].value
            sequence, budget = call.arguments_for(analysis.definition('试跑'))
            self.assertEqual(tuple(item.name for item in sequence.items), responses)
            self.assertEqual(budget.value, 3)
            run = simulate(analysis, entry, (), ('D',))
            self.assertIsNone(run.error)
            self.assertEqual(run.events, ())
            self.assertEqual(run.remaining, ('D',))
            expected = ({'已返回': 2 + extra, '剩余项数': 1 - extra, '结果': SUCCESS} if entry == 'R1' else
                        {'已返回': 1 + extra, '剩余项数': 0, '缺第': 2 + extra})
            self.assertEqual(run.result, expected, entry)
        return read

    def test_expansion_boundary_and_recovery(self):
        plain = MODEL.read_text(encoding='utf-8')
        personal = PERSONAL.read_text(encoding='utf-8')
        versions = []
        for extra in (0, 1, 0):
            original = self.check_model(plain, '>', '≥', extra)
            read = self.check_model(personal, '≻', '≽', extra)
            self.assertNotEqual(original.version, read.version)
            versions.append((original.version, read.version))
            rule, *functions = read.program.functions
            self.assertEqual(rule.name, '游标记法')
            self.assertTrue(same_structure(original.program, replace(read.program, functions=tuple(functions))))
            _, opening, cursor, *_ = read.steps
            self.assertEqual(cursor.language, rule.name)
            self.assertEqual(cursor.definitions, (rule.span,))
            self.assertEqual(cursor.scopes, (opening.syntax.span,))
            self.assertEqual(cursor.syntax.span, functions[0].span)
        self.assertEqual(versions[0], versions[2])
        self.assertNotEqual(versions[0], versions[1])

    def test_underflow_is_reported_at_the_subtraction_not_the_changed_comparison(self):
        # One timeout and one retry: the second read should stop at the missing input.
        probe = '\n一次(){return 试跑(响应序列=[{超时=true}], 预算=1)}'
        for path, strict, inclusive in ((MODEL, '>', '≥'), (PERSONAL, '≻', '≽')):
            source = path.read_text(encoding='utf-8') + probe
            for symbol in (strict, inclusive):
                text = source.replace('位置 ' + strict, '位置 ' + symbol)
                read = read_module(text, str(path))
                self.assertFalse(read.pending or read.diagnostics)
                info = analyze(read.program, Environment(read.version))
                run = simulate(info, '一次', (), ('D',))
                self.assertFalse(run.pending or run.events)
                self.assertEqual(run.remaining, ('D',))
                if symbol == strict:
                    self.assertIsNone(run.error)
                    self.assertEqual(run.result, {'已返回': 1, '剩余项数': 0, '缺第': 2})
                else:
                    self.assertIsNone(run.result)
                    self.assertEqual(run.error.code, 'underflow')
                    span = run.error.span
                    self.assertEqual(span.source, str(path))
                    self.assertEqual(text[span.start:span.end], '总项数-已返回')

    def test_no_python_reader_fallback(self):
        text = PERSONAL.read_text(encoding='utf-8')
        with TemporaryDirectory() as directory, patch.object(sys, 'path', [directory, *sys.path]):
            plugin = Path(directory) / '游标记法.py'
            plugin.touch()
            self.assertEqual(find_spec('游标记法').origin, str(plugin))
            attempts = []

            class Probe:
                @staticmethod
                def find_spec(fullname, path, target=None):
                    if fullname == '游标记法':
                        attempts.append(fullname)

            with patch.object(sys, 'meta_path', [Probe, *sys.meta_path]):
                self.assertFalse(read_module(text, MODEL.name).diagnostics)
                error, = read_module(text[text.index('syntax '):], MODEL.name).diagnostics
                self.assertEqual(error.code, 'unknown_syntax')
                self.assertNotIn('游标记法', sys.modules)
                self.assertFalse(attempts)
