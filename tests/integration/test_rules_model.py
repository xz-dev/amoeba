"""Compare a finite ordered key domain with SDK rules, not frontend activation or rule values."""

import json
import unittest
from hashlib import sha256
from itertools import permutations
from pathlib import Path
from trace import Trace

from amoeba_core import analyze, simulate
from amoeba_frontend import parse
from amoeba_sdk import (
    Call,
    Diagnostic,
    Environment,
    Literal,
    Record,
    Return,
    Sequence,
    Span,
)
from amoeba_sdk.rules import Rule, resolve_rules

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / 'self/rules.al'
EXPECTATION_SOURCE = 'self/rules_cases.json'
CASES = json.loads((ROOT / EXPECTATION_SOURCE).read_bytes())
USE = Span('activation.al', 7, 9)
CODES = {1: 'ValueError', 2: 'sealed_rule', 3: 'ambiguous_syntax', 4: 'unknown_override', 5: 'closed_rule'}
KEYS = ('', 'a', 'b', 'c')
ENVIRONMENTS = (None, '新', ' \t')


def literal(node):
    if isinstance(node, Sequence):
        return [literal(item) for item in node.items]
    if isinstance(node, Record):
        return {name.name: literal(item) for name, item in node.fields}
    assert isinstance(node, Literal), node
    return node.value


def selected(ids):
    assert all(type(i) is int and i > 0 for i in ids), ids
    return '选中:' + ','.join(map(str, ids))


def evaluate(source):
    program, errors = parse(source, str(MODEL))
    assert not errors, errors
    analysis = analyze(program, Environment('v'))
    assert not analysis.diagnostics, analysis.diagnostics
    functions = {fn.name: fn for fn in program.functions}
    results = {}
    for row in CASES:
        case = row['case']
        example = functions[case]
        assert not example.params and len(example.body) == 1 and isinstance(example.body[0], Return), case
        call = example.body[0].value
        assert isinstance(call, Call) and call.name == '组合规则', case
        args = {k.name: literal(v) for k, v in zip(call.keys, call.args, strict=True)}
        assert json.dumps(args, sort_keys=True) == json.dumps(row['input'], sort_keys=True), case
        run = simulate(analysis, case, [], [])
        assert not run.events, case
        if run.error:
            span = run.error.span
            assert run.error.code == 'expected_bool' and source[span.start:span.end] in ('条.开放', '条.覆盖'), run.error
            results[case] = 'TypeError'
        elif isinstance(run.result, list):
            results[case] = selected(run.result)
        else:
            assert type(run.result) is int, run
            results[case] = CODES[run.result]
    return results


class Opaque:
    def __call__(self):
        raise AssertionError('rule value evaluated')

    def __repr__(self):
        raise AssertionError('rule value printed')


def production(data):
    rules = []
    identities = {}
    try:
        for item in data['规则']:
            number = item['来源']
            rule = Rule(KEYS[item['键']], Opaque(), Span(f's{number}', number, number + 1),
                        opened=item['开放'], override=item['覆盖'])
            rules.append(rule)
            identities[id(rule)] = number
        result = resolve_rules(USE, tuple(rules), sealed=frozenset(KEYS[i] for i in data['封闭']),
                               environment=ENVIRONMENTS[data['环境']])
    except (ValueError, TypeError) as exc:
        return type(exc).__name__
    if isinstance(result, Diagnostic):
        assert result.span == USE, result
        group = [r for r in rules if result.message.startswith(f'规则「{r.key}」')]
        if len({r.key for r in rules}) > 1:  # FirstConflict: both groups fail, b precedes c.
            assert group and group[0].key == 'b', result
        sources = sorted(f'{r.span.source}:{r.span.start}' for r in group)
        assert group and result.message.split('：', 1)[1] == '；'.join(sources), result
        return result.code
    assert type(result) is tuple
    return selected([identities[id(rule)] for rule in result])


def observations() -> list[dict]:
    model = evaluate(MODEL.read_text(encoding='utf-8'))
    filename = resolve_rules.__code__.co_filename
    digest = sha256(Path(filename).read_bytes()).hexdigest()
    rows = []
    for row in CASES:
        tracer = Trace(count=True, trace=False)
        actual = tracer.runfunc(production, row['input'])
        hits = sorted(n for path, n in tracer.counts if path == filename)
        assert hits and hits[0] > 0, row['case']
        rows.append({**row, 'model': model[row['case']], 'actual': actual, 'hits': hits,
                     'implementation': digest, 'expectation_source': EXPECTATION_SOURCE})
    return rows


class RulesModel(unittest.TestCase):
    def test_resolution(self):
        for row in observations():
            with self.subTest(case=row['case']):
                self.assertIs(type(row['expected']), str)
                self.assertEqual(row['model'], row['expected'])
                self.assertEqual(row['actual'], row['expected'])
                data = row['input']
                for order in permutations(data['规则']):
                    self.assertEqual(production({**data, '规则': order}), row['expected'])

    def test_diagnostic_lists_only_safe_values_in_source_order(self):
        group = (Rule('x', Opaque(), Span('c', 0, 1)), Rule('x', True, Span('b', 1, 2)),
                 Rule('x', 'x', Span('a', 2, 3)))
        result = resolve_rules(USE, group)
        self.assertEqual(result.code, 'ambiguous_syntax')
        self.assertEqual(result.message.split('：', 1)[1], "a:2 → 'x'；b:1 → True；c:0")

    def test_example_preserves_flag_type(self):
        source = MODEL.read_text(encoding='utf-8').replace('开放=1, 覆盖=false', '开放=true, 覆盖=false')
        with self.assertRaisesRegex(AssertionError, 'InvalidOpened'):
            evaluate(source)

    def test_keeping_original_loses_override_identity(self):
        source = MODEL.read_text(encoding='utf-8')
        broken = evaluate(source.replace('if 覆盖数 > 0 { 原来源 = 新来源 }', 'if 0 ≥ 原数 { 原来源 = 新来源 }'))
        self.assertEqual([r['case'] for r in CASES if broken[r['case']] != r['expected']],
                         ['OpenOverride', 'OverrideFirst'])
        self.assertEqual(broken['OpenOverride'], '选中:3,1')
