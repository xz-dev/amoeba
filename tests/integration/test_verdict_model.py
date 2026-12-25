"""Compare the three-way verdict model and index with hand-labelled cases."""

import json
import sys
import unittest
from hashlib import sha256
from inspect import getsourcelines
from pathlib import Path
from trace import Trace
from unittest.mock import patch

from amoeba_core import analyze, simulate
from amoeba_frontend import parse
from amoeba_sdk import Call, Environment, Literal, Return

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / 'self/verdict.al'
LABELS = ('一致', '共同错误', '模型偏差', '实现偏差', '双方分别偏差', '缺证')
EXPECTATION_SOURCE = 'self/verdict_cases.json'
CASES = json.loads((ROOT / EXPECTATION_SOURCE).read_text(encoding='utf-8'))


def verdict(analysis, params, inputs):
    run = simulate(analysis, '判同', [inputs[param.name] for param in params], [])
    assert run.error is None and not run.events, run
    assert type(run.result) is int and 0 <= run.result < len(LABELS), run
    return LABELS[run.result]


def check_example(example, inputs):
    if example.params or len(example.body) != 1 or not isinstance(example.body[0], Return):
        raise AssertionError(example.name)
    call = example.body[0].value
    if not isinstance(call, Call) or call.name != '判同':
        raise AssertionError(example.name)
    if len(call.args) != len(inputs) or {key.name for key in call.keys} != inputs.keys():
        raise AssertionError(example.name)
    for key, arg in zip(call.keys, call.args, strict=True):
        value = inputs[key.name]
        if not isinstance(arg, Literal) or type(arg.value) is not type(value) or arg.value != value:
            raise AssertionError((example.name, key.name, arg, value))


def load_model(source):
    program, errors = parse(source, str(MODEL))
    assert not errors, errors
    analysis = analyze(program, Environment('v'))
    assert not analysis.diagnostics, analysis.diagnostics
    return analysis, {fn.name: fn for fn in program.functions}


def evaluate(source):
    analysis, functions = load_model(source)
    results = {}
    for row in CASES:
        case, data = row['case'], row['input']
        inputs = {'模型': data['model'], '实现': data['actual'],
                  '预期': data.get('expected', 0), '齐备': 'expected' in data}
        check_example(functions[case], inputs)
        results[case] = verdict(analysis, functions['判同'].params, inputs)
    return results


def observations() -> list[dict]:
    sys.path.insert(0, str(ROOT))
    try:
        from self.index import _verdict
    finally:
        sys.path.pop(0)

    filename = _verdict.__code__.co_filename
    implementation = sha256(Path(filename).read_bytes()).hexdigest()
    lines, start = getsourcelines(_verdict)
    model_trace = Trace(count=True, trace=False)
    model = model_trace.runfunc(evaluate, MODEL.read_text(encoding='utf-8'))
    if any((filename, n) in model_trace.counts for n in range(start, start + len(lines))):
        raise ValueError('模型转调被测判定器')
    returns = [n for n, line in enumerate(lines, start) if line.lstrip().startswith('return ')]
    rows = []
    for row in CASES:
        case, data, expected = row['case'], row['input'], row['expected']
        tracer = Trace(count=True, trace=False)
        actual = tracer.runfunc(_verdict, data)
        hits = [n for n in returns if (filename, n) in tracer.counts]
        assert len(hits) == 1, (case, hits)
        rows.append({'case': case, 'kind': 'normal' if case == 'Same' else 'boundary', 'input': data,
                     'model': model[case], 'actual': actual, 'expected': expected,
                     'implementation': implementation, 'hits': hits, 'expectation_source': EXPECTATION_SOURCE})
    return rows


class VerdictModel(unittest.TestCase):
    def test_verdicts(self):
        for row in observations():
            with self.subTest(case=row['case']):
                self.assertEqual(row['model'], row['expected'])
                self.assertEqual(row['actual'], row['expected'])

    def test_model_reading_is_not_copied_from_expected_or_actual(self):
        original = evaluate

        def wrong(source):
            return original(source) | {'Common': '一致'}

        with patch.dict(observations.__globals__, evaluate=wrong):
            common = next(row for row in observations() if row['case'] == 'Common')
        self.assertEqual([common[k] for k in ('model', 'actual', 'expected')], ['一致', '共同错误', '共同错误'])

    def test_adapter_cannot_delegate_to_subject(self):
        def proxy(source):
            from self.index import _verdict
            return {row['case']: _verdict(row['input']) for row in CASES}

        with patch.dict(observations.__globals__, evaluate=proxy), self.assertRaisesRegex(ValueError, '转调'):
            observations()

    def test_agreement_alone_hides_common_error(self):
        source = MODEL.read_text(encoding='utf-8')
        broken = evaluate(source.replace('return 1', 'return 0'))
        self.assertEqual(broken['Common'], '一致')
        self.assertEqual([r['case'] for r in CASES if broken[r['case']] != r['expected']], ['Common'])

    def test_common_rejects_different_inputs_with_same_verdict(self):
        source = MODEL.read_text(encoding='utf-8')
        changed = source.replace('模型=1, 实现=1', '模型=2, 实现=2')
        with self.assertRaisesRegex(AssertionError, 'Common'):
            evaluate(changed)

    def test_example_distinguishes_one_from_true(self):
        _, functions = load_model(MODEL.read_text(encoding='utf-8'))
        with self.assertRaisesRegex(AssertionError, 'Common'):
            check_example(functions['Common'], {'模型': True, '实现': 1, '预期': 0, '齐备': True})

    def test_non_binary_values(self):
        analysis, functions = load_model(MODEL.read_text(encoding='utf-8'))
        params = functions['判同'].params
        inputs = {'模型': 12, '实现': 12, '预期': 9, '齐备': True}
        self.assertEqual(verdict(analysis, params, inputs), '共同错误')
