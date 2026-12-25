"""Compare hand-written indentation transitions with the model and public reader."""

import json
import unittest
from hashlib import sha256
from pathlib import Path
from trace import Trace

from amoeba_core import analyze, simulate
from amoeba_frontend import layout_reader, parse, read_derived
from amoeba_sdk import Call, Environment, If, Literal, Return, Sequence, Span

MODEL = Path(__file__).resolve().parents[2] / 'self/indent.al'
CASES = json.loads(MODEL.with_name('indent_cases.json').read_bytes())
ERRORS = {'Boundary': (7, 10), 'Intermediate': (29, 32), 'Mixed': (16, 18), 'WrongParent': (20, 21), 'EmptyBody': (4, 4)}


def arguments(text):
    header, *lines = text.split('\n')
    nested = bool(lines and lines[0].strip() == 'if true:')

    def prefix(line):
        return [' \t'.index(c) for c in line[:len(line) - len(line.lstrip(' \t'))]]

    return {'父': prefix(header), '子': prefix(lines[0]) if lines else [],
            '内层': [prefix(lines[1])] if nested else [],
            '后行': [prefix(line) for line in lines[2 if nested else 1:]],
            '显式': '{' in header, '闭符': bool(lines and lines[0].endswith('}')), '空体': not lines}


def literal(arg):
    if isinstance(arg, Sequence):
        return [literal(item) for item in arg.items]
    assert isinstance(arg, Literal), arg
    return arg.value


def evaluate(source):
    program, errors = parse(source, str(MODEL))
    assert not errors, errors
    analysis = analyze(program, Environment('v'))
    assert not analysis.diagnostics, analysis.diagnostics
    results = {}
    examples = {fn.name: fn for fn in program.functions}
    for item in CASES:
        case = item['case']
        example = examples[case]
        assert not example.params and len(example.body) == 1 and isinstance(example.body[0], Return), case
        call = example.body[0].value
        operator = isinstance(item['input'], dict)
        assert isinstance(call, Call) and call.name == ('继续读' if operator else '严格延长'), case
        args = {key.name: literal(arg) for key, arg in zip(call.keys, call.args, strict=True)}
        inputs = item['input'] if operator else arguments(item['input'])
        assert json.dumps(args, sort_keys=True) == json.dumps(inputs, sort_keys=True), case
        run = simulate(analysis, case, [], [])
        assert run.error is None and not run.events, run
        results[case] = run.result
    return results


def check_function(fn, text):
    def span(token):
        start = text.index(token)
        return Span('case.al', start, start + len(token))

    def ret(n):
        return Return(span(f'return {n}'), Literal(span(str(n)), n))

    assert fn.name == 'f' and not fn.params and fn.span == Span('case.al', text.index('f()'), len(text)), fn
    first = ret(1)
    if 'if true:' in text:
        first = If(Span('case.al', text.index('if'), first.span.end), Literal(span('true'), True), (first,))
    assert fn.body == ((first, ret(2)) if 'return 2' in text else (first,)), fn


def continuation(case, data):
    head, tail = ('x:=A', 'B') if data['类型位'] else ('x=1', '2')
    text = head + ' // }\r\n ⊕ ' + tail
    target = ('?', '+', '∪')[data['目标']]
    if data['中缀']:
        source = '合(左,右){return 左}' if data['元数'] == 2 else '单(左){return 左}'
        fn, = parse(source, 'rule')[0].functions
        options = {'infix': (('⊕', target, fn),)}
    else:
        options = {'aliases': (('⊕', target),) * data['次数']}
    try:
        item = read_derived(text, 'case.al', **options)
    except ValueError as error:
        reason = {'Duplicate': 'Invalid or conflicting alias', 'InvalidTarget': 'Expected a single factory operator',
                  'Unary': 'Expected a named binary function'}[case]
        assert str(error).startswith(reason), error
        return False
    assert not item.diagnostics and item.next_pos in (len(head), len(text)), item
    value = (item.type_alias or item.variable).value
    if item.next_pos == len(head):
        assert isinstance(value, Literal) and value.value == 1, item
        return False
    if data['中缀']:
        assert isinstance(value, Call) and value.definition == fn.span, item
        assert [k.span.start for k in value.keys] == [text.index('⊕')] * 2, item
    else:
        assert value.operator == target, item
    return True


def observations() -> list[dict]:
    model = evaluate(MODEL.read_text(encoding='utf-8'))
    filename = layout_reader.Derived.tokens.__code__.co_filename
    raw = Path(filename).read_bytes()
    digest = sha256(raw).hexdigest()
    lines = raw.decode().splitlines()
    rows = []
    for sample in CASES:
        case, text, expected = sample['case'], sample['input'], sample['expected']
        tracer = Trace(count=True, trace=False)
        if isinstance(text, dict):
            actual = tracer.runfunc(continuation, case, text)
            hits = sorted(n for path, n in tracer.counts if path == filename)
            rows.append({**sample, 'model': model[case], 'actual': actual, 'hits': hits,
                         'expectation_source': 'self/indent_cases.json', 'implementation': digest})
            continue
        item = tracer.runfunc(read_derived, text, 'case.al', indent=True)
        counts = {n: count for (path, n), count in tracer.counts.items() if path == filename and n > 0}
        # Ignore the function parameter parentheses. Only further depth transitions witness the explicit block.
        depth = {n: count - 1 for n, count in counts.items() if lines[n - 1].strip() in ('depth += 1', 'depth -= 1')}
        hits = sorted(n for n in counts if n not in depth or depth[n] > 0)
        transitions = {key: sum(count for n, count in counts.items() if lines[n - 1].strip().startswith(key))
                       for key in ('blocks.append(', 'blocks.pop()')}
        actual = item.function is not None
        if actual:
            assert not item.diagnostics and item.next_pos == len(text), item
            check_function(item.function, text)
        else:
            error, = item.diagnostics
            start, end = ERRORS[case]
            assert error.code == 'syntax_error' and error.span == Span('case.al', start, end), error
            assert item.next_pos == end, item
        rows.append({"case": case, "kind": sample['kind'], "input": text, "model": model[case], "actual": actual,
                     "transitions": transitions,
                     "expectation_source": "self/indent_cases.json",
                     "expected": expected, "hits": hits, "implementation": digest})
    return rows


class IndentModel(unittest.TestCase):
    def test_indentation_transitions(self):
        for row in observations():
            with self.subTest(case=row['case']):
                self.assertIs(row['model'], row['expected'])
                self.assertIs(row['actual'], row['expected'])

    def test_longer_but_equally_valid_prefix_is_a_different_input(self):
        source = MODEL.read_text().replace('子=[0, 1, 0]', '子=[0, 1, 1]')
        with self.assertRaisesRegex(AssertionError, 'Normal'):
            evaluate(source)

    def test_length_only_accepts_incomparable_prefix(self):
        source = MODEL.read_text(encoding='utf-8')
        check = 'if 原 > 新 ∨ 新 > 原 { return false }'
        self.assertEqual(source.count(check), 1)
        results = evaluate(source.replace(check, ''))
        self.assertIs(results['Normal'], True)
        self.assertIs(results['Boundary'], True)
        self.assertIs(results['Mixed'], True)

    def test_type_operator_does_not_continue_an_expression(self):
        broken = evaluate(MODEL.read_text().replace('return 1 ≥ 目标', 'return true'))
        self.assertEqual([r['case'] for r in CASES if broken[r['case']] != r['expected']], ['Stop'])

    def test_wrong_dedent_accepts_intermediate_level(self):
        source = MODEL.read_text(encoding='utf-8')
        check = 'if ¬前缀(父=下, 子=子, 严格=false) { return false }'
        self.assertEqual(source.count(check), 1)
        results = evaluate(source.replace(check, check.replace('return false', 'return true')))
        self.assertIs(results['Dedent'], True)
        self.assertIs(results['Intermediate'], True)
