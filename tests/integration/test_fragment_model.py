"""Compare function boundaries and recovery offsets with the public reader."""

import json
import runpy
import unittest
from hashlib import sha256
from pathlib import Path
from trace import Trace

from amoeba_core import analyze, simulate
from amoeba_frontend import parse, read_fragment
from amoeba_sdk import Call, Environment, Literal, Return, Sequence, Span

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = runpy.run_path(str(ROOT / 'tests/toolchain/inventory/fragment_sample.py'))
MODEL = ROOT / 'self/fragment.al'
EXPECTATION_SOURCE = 'self/fragment_cases.json'
CASES = json.loads((ROOT / EXPECTATION_SOURCE).read_bytes())


def evaluate(source):
    program, errors = parse(source, str(MODEL))
    assert not errors, errors
    analysis = analyze(program, Environment('v'))
    assert not analysis.diagnostics, analysis.diagnostics
    examples = {fn.name: fn for fn in program.functions}
    results = {}
    for row in CASES:
        case, text = row['case'], row['input']
        example = examples[case]
        assert not example.params and len(example.body) == 1 and isinstance(example.body[0], Return), case
        call = example.body[0].value
        assert isinstance(call, Call), case
        if isinstance(text, str):
            arg, = call.args
            assert call.name == '片段终点' and isinstance(arg, Sequence) and len(arg.items) == len(text), case
            for literal, char in zip(arg.items, text, strict=True):
                assert isinstance(literal, Literal) and type(literal.value) is int and literal.value == ord(char), case
        else:
            values = {k.name: [n.value for n in v.items] if isinstance(v, Sequence) else v.value
                      for k, v in zip(call.keys, call.args, strict=True)}
            assert json.dumps(values, sort_keys=True) == json.dumps(text, sort_keys=True), case
        run = simulate(analysis, case, [], [])
        assert run.error is None and not run.events and type(run.result) is int, run
        results[case] = run.result
    return results


def observations() -> list[dict]:
    model = evaluate(MODEL.read_text(encoding='utf-8'))
    filename = read_fragment.__code__.co_filename
    raw = Path(filename).read_bytes()
    digest = sha256(raw).hexdigest()
    rows = []
    for row in CASES:
        case, text = row['case'], row['input']
        tracer = Trace(count=True, trace=False)
        record = {**row, 'model': model[case], 'implementation': digest, 'expectation_source': EXPECTATION_SOURCE}
        try:
            if isinstance(text, dict):
                actual = tracer.runfunc(SAMPLES['observe'], text)
                if 'expected_span' in row:
                    actual, record['actual_span'] = actual
            else:
                item = tracer.runfunc(read_fragment, text, 'case.al')
                actual = item.next_pos
                if 'expected_span' in row:
                    error, = item.diagnostics
                    assert item.function is None and error.code == 'syntax_error'
                    record['actual_span'] = [error.span.source, error.span.start, error.span.end]
                else:
                    assert item.function is not None and not item.diagnostics, item
            record['actual'] = actual
        except (AssertionError, AttributeError, LookupError, ValueError) as error:
            record['gap'] = f'{type(error).__name__}: {error}'
        record['hits'] = sorted(n for path, n in tracer.counts if path == filename)
        rows.append(record)
    return rows


class FragmentModel(unittest.TestCase):
    def test_outer_closing_brace(self):
        for row in observations():
            with self.subTest(case=row['case']):
                self.assertIs(type(row['expected']), int)
                self.assertEqual(row['model'], row['expected'])
                self.assertNotIn('gap', row)
                self.assertEqual(row['actual'], row['expected'])
                self.assertEqual(row.get('actual_span'), row.get('expected_span'))
                self.assertIs(type(row['actual']), int)
                if isinstance(text := row['input'], str) and 'actual_span' in row:
                    self.assertLess(row['actual_span'][1], row['actual'])
                start = row['actual']
                if row['case'] == 'Unclosed':
                    self.assertEqual(start, len(text))
                elif row['case'] in {'Comment', 'Quoted', 'Doubled', 'CRLF', 'Recover'}:
                    tail = read_fragment(text, 'case.al', start)
                    self.assertFalse(tail.diagnostics)
                    self.assertEqual(tail.function.name, 'g')
                    self.assertEqual(tail.function.span, Span('case.al', start, len(text)))
                    self.assertEqual(tail.next_pos, len(text))
                elif row['case'] == 'Unread':
                    self.assertEqual(text[start:], '§')
                    tail = read_fragment(text, 'case.al', start)
                    self.assertIsNone(tail.function)
                    error, = tail.diagnostics
                    self.assertEqual(error.span, Span('case.al', start, start + 1))

    def test_declaration_and_heading_mutants(self):
        text = MODEL.read_text()
        for before, after, case in [('0 ≥ 路径 ∨ 多余', '多余', 'Absolute'), ('4 ≥ 类别', '3 ≥ 类别', 'Declarations'),
                                    ('2 ≥ 号 ∨', '0 ≥ 号 ∨', 'Headings'), ('同名 > 1', '同名 > 2', 'RepeatedKey')]:
            broken = evaluate(text.replace(before, after))
            self.assertNotEqual(broken[case], next(row['expected'] for row in CASES if row['case'] == case))

    def test_unread_codepoint_is_part_of_input(self):
        source = MODEL.read_text(encoding='utf-8').replace('125, 167]', '125, 168]')
        with self.assertRaisesRegex(AssertionError, 'Unread'):
            evaluate(source)

    def test_reading_to_end_overruns_only_unread(self):
        source = MODEL.read_text(encoding='utf-8')
        broken = evaluate(source.replace('if 0 ≥ 深度 { return 位置 }', ''))
        self.assertEqual([r['case'] for r in CASES[:3] if broken[r['case']] != r['expected']], ['Unread'])
        self.assertEqual(broken['Unread'], 14)
        self.assertEqual(broken['Recover'], 21)

    def test_protected_brace_mutations(self):
        source = MODEL.read_text(encoding='utf-8')
        for guard, wrong in [('¬行注释', {'Quoted': 13, 'Doubled': 16, 'Recover': 14, 'Unclosed': 13}),
                             ('¬串内', {'Comment': 7, 'CRLF': 7, 'Recover': 8})]:
            with self.subTest(guard=guard):
                broken = evaluate(source.replace('if ¬串内 ∧ ¬行注释 {', f'if {guard} {{'))
                self.assertEqual({case: broken[case] for case in wrong}, wrong)
