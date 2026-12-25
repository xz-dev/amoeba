"""Check one two-parameter guard in each isolated reader; simulate SDK records, not host code."""

import json
import runpy
import unittest
from functools import partial
from hashlib import sha256
from importlib import import_module
from importlib.util import find_spec
from pathlib import Path
from trace import Trace
from types import SimpleNamespace

from amoeba_core import analyze, simulate
from amoeba_sdk import (
    Call,
    Environment,
    Literal,
    Name,
    Record,
    Return,
    Span,
    Unsupported,
)
from amoeba_sdk.translation import Comment, translate

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / 'self/question.al'
EXPECTATION_SOURCE = 'self/question_cases.json'
CASES = json.loads((ROOT / EXPECTATION_SOURCE).read_bytes())


def outcome(run):
    assert not run.error and not run.pending and not run.events and run.remaining == ('S', 'D'), run
    failed, value = run.result['failed'], run.result['value']
    assert type(failed) is bool and type(value) is int, run
    return f'failed={json.dumps(failed)},value={value}'


def evaluate(source):
    from amoeba_frontend import parse

    program, errors = parse(source, str(MODEL))
    assert not errors, errors
    analysis = analyze(program, Environment('v'))
    assert not analysis.diagnostics, analysis.diagnostics
    results = {}
    for row in CASES:
        case = row['case']
        example = analysis.definition(case)
        assert not example.params and len(example.body) == 1 and isinstance(example.body[0], Return), case
        call = example.body[0].value
        algorithm = '传播' if 'result' in row['input'] else '守卫'
        assert isinstance(call, Call) and call.name == algorithm, case
        args = {}
        for key, arg in zip(call.keys, call.args, strict=True):
            if isinstance(arg, Record):
                assert all(isinstance(v, Literal) for _, v in arg.fields), case
                args[key.name] = {k.name: v.value for k, v in arg.fields}
            else:
                assert isinstance(arg, Literal), case
                args[key.name] = arg.value
        assert json.dumps(args, sort_keys=True) == json.dumps(row['input'], sort_keys=True), case
        run = simulate(analysis, case, (), 'SD')
        if algorithm == '传播':
            results[case] = outcome(run)
        else:
            labels = ('read-rejected', 'emit-rejected', 'failed=false,value=29', 'failed=true,value=7', 'convert(7)')
            assert not run.error and not run.pending and not run.events and run.remaining == ('S', 'D'), run
            assert type(run.result) is int and 0 <= run.result < len(labels), run
            results[case] = labels[run.result]
    return results


MODES = ('plain', 'same', 'convert')


def guard_text(lang, form):
    value = 'convert(result)' if form == 2 else 'result'
    short = {0: 'result?', 3: '?'}
    if lang == 'python':
        guard = short.get(form, f'if result.failed:\r\n        return {value}')
        return f'def choose(result, fallback):\r\n    # 检查?\r\n    {guard}\r\n    return fallback\r\n'
    guard = short[form] + ';' if form in short else f'if (result.failed) {{ return {value}; }}'
    return (f'Result choose(Result result, Result fallback) {{\r\n    // 检查?\r\n    {guard}\r\n'
            '    return fallback;\r\n}\r\n')


def guard_result(doc, failed, probe):
    fn, = doc.program.functions
    branch, last = fn.body
    early, = branch.body
    assert branch.condition.owner.name == 'result' and branch.condition.name == 'failed'
    assert last.value.name == 'fallback'
    text = doc.text
    marker = '# 检查?' if doc.language == 'python' else '// 检查?'
    start = text.index(marker)
    site = Span(doc.source, start, start + len(marker))
    assert doc.comments == (Comment(site, ' 检查?', branch.span),)
    begin = site.end + len('\r\n    ')
    end = text.index('\r\n    return fallback')
    assert branch.span == Span(doc.source, begin, end)
    if 'result?' in text:
        assert branch.span == early.span == branch.condition.span
    else:
        assert text[branch.condition.span.start:branch.condition.span.end] == 'result.failed'
    arg = early.value
    if isinstance(arg, Call):
        assert arg.name == 'convert' and not arg.keys
        arg, = arg.args
    assert isinstance(arg, Name) and arg.name == 'result'
    for node in (branch.condition.owner, arg):
        assert text[node.span.start:node.span.end] == 'result'
    info = analyze(doc.program, Environment('v', frozenset({'convert'})))
    assert not info.diagnostics, info.diagnostics
    run = probe(SimpleNamespace(source=doc.source, text=text, analysis=info), failed, False)
    if not run.events:
        return outcome(run)
    event, = run.events
    assert not run.error and not run.pending and run.result == 'S' and run.remaining == ('D',), run
    assert event.name == 'convert' and event.args == ({'failed': True, 'value': 7},), event
    return 'convert(7)'


def observe_guard(lang, data, read, emit, probe):
    form, target = data['句形'], data['写法']
    text = guard_text(lang, form)
    try:
        doc = read(text, 'input', mode=MODES[data['读法']])
    except Unsupported as error:
        # C rejects a plain suffix at the start of the unrecognized statement.
        start = text.index('result?') if lang == 'c' and form == 0 else text.rindex('?')
        assert error.span == Span('input', start, start + 1), error
        return 'read-rejected'
    assert doc.text == text and doc.source == 'input' and doc.language == lang
    result = guard_result(doc, data['失败'], probe)
    mode = MODES[target]
    if form in (1, 2) and target and target != form:
        try:
            emit(doc, mode=mode)
        except Unsupported as error:
            assert error.span == doc.program.functions[0].body[0].span, error
            return 'emit-rejected'
        raise AssertionError('incompatible guard emitted')
    rendered = translate(doc, 'output', emit=partial(emit, mode=mode), read=partial(read, mode=mode)).rendered
    assert rendered.text == guard_text(lang, 0 if target else data['读法'])
    assert guard_result(rendered, data['失败'], probe) == result
    return result


def actual_rows(lang):
    from amoeba_tools.document import select

    semantics = runpy.run_path(str(ROOT / 'tests/toolchain/dialects/test_semantics.py'))
    name, base, template, guard = semantics['CASES'][lang]
    other = 'personal_c' if lang == 'python' else 'personal_python'
    assert find_spec(other) is None and find_spec('amoeba_cli') is None
    if lang == 'python':
        assert find_spec('amoeba_frontend') is None and find_spec('lark') is None
    module = {'python': 'personal_python', 'c': 'personal_c'}[lang]
    filename = find_spec(module).origin
    raw = Path(filename).read_bytes()
    assert raw == (ROOT / 'examples/dialects' / (module + '.py')).read_bytes()
    implementation = sha256(raw).hexdigest()
    dialect = import_module(module)
    read = dialect.read
    if lang == 'c':
        from amoeba_frontend import parse

        read = partial(read, factory=parse)
    service = select(name, base)
    rows = []
    for row in CASES:
        data = row['input']
        tracer = Trace(count=True, trace=False)
        evidence = {}
        if '读法' in data:
            # C read() calls emit internally. Count only the explicit writer invocation.
            def write_guard(document, *, mode, counts=tracer.counts, record=evidence):
                before = counts.copy()
                try:
                    return dialect.emit(document, mode=mode)
                finally:
                    record['writer_hits'] = sorted(n for (path, n), count in counts.copy().items()
                                                   if path == filename and count > before.get((path, n), 0))

            actual = tracer.runfunc(observe_guard, lang, data, read, write_guard, semantics['probe'])
        else:
            assert (data['result']['value'], data['fallback']['value']) == (7, 29), data
            receiver = 'fallback' if data['改绑'] else 'result'
            fragment = guard.replace('result', receiver)
            text = template.format(fragment)
            view = tracer.runfunc(service.inspect, text, 'choose')
            assert not view.diagnostics and view.text == text, view.diagnostics
            branch, last = view.analysis.definition('choose').body
            early, = branch.body
            assert branch.condition.name == 'failed' and branch.condition.owner.name == early.value.name == receiver
            assert last.value.name == 'fallback'
            statement = 'return fallback;' if lang == 'c' else 'return fallback'
            begin = text.index(statement)
            assert last.span == Span(view.source, begin, begin + len(statement)), last
            start = text.index(fragment)
            span = Span(view.source, start, start + len(fragment.strip()))
            assert branch.span == branch.condition.span == early.span == span, branch
            assert early.value.span == branch.condition.owner.span == Span(view.source, start, start + len(receiver))
            run = semantics['probe'](view, data['result']['failed'], data['fallback']['failed'])
            actual = outcome(run)
        hits = sorted({line for path, line in tracer.counts if path == filename})
        assert hits, lang
        rows.append({**row, **evidence, 'actual': actual, 'hits': hits, 'implementation': implementation,
                     'expectation_source': EXPECTATION_SOURCE})
    return rows


class QuestionModel(unittest.TestCase):
    def test_propagation(self):
        results = evaluate(MODEL.read_text(encoding='utf-8'))
        self.assertEqual(results, {r['case']: r['expected'] for r in CASES})

    def test_even_unreturned_arguments_match_input(self):
        source = MODEL.read_text(encoding='utf-8')
        with self.assertRaisesRegex(AssertionError, 'Success'):
            evaluate(source.replace('value=7', 'value=8', 1))

    def test_ignore_retarget(self):
        source = MODEL.read_text(encoding='utf-8')
        broken = evaluate(source.replace('if 改绑 { 接收者 = fallback }', ''))
        self.assertEqual([r['case'] for r in CASES if broken[r['case']] != r['expected']], ['Retarget'])
        self.assertEqual(broken['Retarget'], 'failed=true,value=7')

    def test_guard_mutations(self):
        source = MODEL.read_text(encoding='utf-8')
        for change, cases in [
            ('if ¬失败 { return 2 }', ['ConvertSuccess', 'PlainSuccess']),
            ('if 语义 ≥ 2 { return 4 }', ['ConvertFailure', 'PlainConvert']),
            ('if 写法 > 0 ∧ (写法 > 语义 ∨ 语义 > 写法) { return 1 }', ['SameMismatch', 'ConvertMismatch']),
            ('if 句形 ≥ 3 ∨ (0 ≥ 句形 ∧ 0 ≥ 读法) { return 0 }', ['PlainSuffix', 'BareQuestion']),
        ]:
            with self.subTest(change=change):
                broken = evaluate(source.replace(change, ''))
                self.assertEqual([r['case'] for r in CASES if broken[r['case']] != r['expected']], cases)
