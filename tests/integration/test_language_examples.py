import json
import unittest
from pathlib import Path

from amoeba_core import analyze, inquire, simulate
from amoeba_language import read_module
from amoeba_sdk import Environment

EXAMPLES = Path(__file__).resolve().parents[2] / 'examples/language'


class LanguageExamples(unittest.TestCase):
    def checked(self, read):
        self.assertFalse(read.diagnostics)
        self.assertIsNone(read.pending)
        analysis = analyze(read.program, Environment(read.version))
        self.assertFalse(analysis.diagnostics)
        return analysis

    def test_reader(self):
        path = EXAMPLES / 'reader.al'
        text = path.read_text(encoding='utf-8')
        read = read_module(text, str(path))
        analysis = self.checked(read)
        _, entry, _, outer, _, inner, _, restored, _, outside = read.steps
        self.assertEqual((outer.language, inner.language, restored.language), ('数学',) * 3)
        self.assertNotEqual(outer.version, inner.version)
        self.assertEqual(restored.version, outer.version)
        self.assertEqual(outside.version, entry.version)
        self.assertLess(analysis.definition('入口').span.start, analysis.definition('合计').span.start)
        self.assertEqual(simulate(analysis, '入口', (), ()).result, 4)
        run = simulate(analysis, '对照', (), ('T',))
        self.assertEqual(run.result, [4, 2, 4])
        self.assertEqual(run.remaining, ('T',))
        expr = analysis.definition('差').body[0].value
        self.assertTrue(inner.syntax.span.start <= expr.span.start < inner.syntax.span.end)
        self.assertEqual(expr.operator, '-')
        self.assertEqual(text[expr.span.start:expr.span.end], 'a ⊕ b')
        bad = text + '外(){return 3 ⊕ 1}'
        error = read_module(bad, str(path)).diagnostics[0]
        self.assertEqual(error.span.start, bad.rindex('⊕'))

    def test_delayed(self):
        path = EXAMPLES / 'delayed.al'
        text = path.read_text(encoding='utf-8')
        missing = read_module(text, str(path))
        self.assertEqual(missing.diagnostics[0].code, 'missing_syntax_input')
        self.assertIn('选择', missing.diagnostics[0].message)
        self.assertIn('结果()', text[missing.pending.start:missing.pending.end])

        def query(inputs):
            read = read_module(path.read_text(encoding='utf-8'), str(path), inputs=inputs)
            return inquire(self.checked(read), '结果', args=())

        inputs = json.loads((EXAMPLES / 'inputs.json').read_text(encoding='utf-8'))
        plus = query(inputs)
        self.assertEqual(plus.simulation.result, 4)
        minus = query({'选择': '-'})
        self.assertEqual(minus.simulation.result, 2)
        self.assertNotEqual(plus.dependencies.environment.version, minus.dependencies.environment.version)
        self.assertEqual(plus.against(minus.dependencies).status, 'stale')
        restored = query(inputs)
        self.assertEqual(restored.simulation.result, 4)
        self.assertEqual(restored, plus)
        self.assertEqual(read_module(text, str(path)), missing)
