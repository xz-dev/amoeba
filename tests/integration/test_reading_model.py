"""Compare the language used before each fragment, stopping reason and unread tail."""

import json
import runpy
import unittest
from dataclasses import fields, replace
from hashlib import sha256
from pathlib import Path
from trace import Trace

from amoeba_core import analyze, simulate
from amoeba_frontend import parse, scoped
from amoeba_sdk import (
    Call,
    Diagnostic,
    Effect,
    Environment,
    Function,
    Import,
    Literal,
    Name,
    Program,
    Record,
    Requirement,
    Return,
    Sequence,
    Span,
    TypeAlias,
    TypeRef,
    Variable,
)
from amoeba_sdk.reading import Selection, Syntax, read_scoped

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / 'self/reading.al'
EXPECTATION_SOURCE = 'self/reading_cases.json'
CASES = json.loads((ROOT / EXPECTATION_SOURCE).read_bytes())
LANGUAGES = {0: '出厂', 2: '加', 3: '减'}
STATUS = {0: 'ok', 1: 'syntax_error', 4: 'missing_syntax_input', 5: 'ambiguous_syntax',
          6: 'unexpected_leave', 7: 'missing_leave', 8: 'invalid reader range or no progress',
          9: 'invalid selection diagnostic range'}


def describe(language, declarations):
    return language + ('[' + '+'.join(map(str, declarations)) + ']' if declarations else '')


def relation(values):
    assert all(type(item) is bool for item in values)
    return ','.join('同' if item else '异' for item in values)


def evaluate(source):
    program, errors = parse(source, str(MODEL))
    assert not errors, errors
    analysis = analyze(program, Environment('v'))
    assert not analysis.diagnostics, analysis.diagnostics
    results = {}
    examples = {f.name: f for f in program.functions}
    for row in CASES:
        case = row['case']
        fn = examples[case]
        assert fn.name == case and not fn.params and len(fn.body) == 1 and isinstance(fn.body[0], Return), case
        call = fn.body[0].value
        assert isinstance(call, Call) and call.name == ('版本判同' if case == 'Versions' else '读法栈'), case
        key, = call.keys
        arg, = call.args
        if case == 'Versions':
            assert isinstance(arg, Sequence) and all(isinstance(i, Record) for i in arg.items)
            items = [{k.name: v.value for k, v in i.fields} for i in arg.items]
            assert json.dumps({key.name: items}, sort_keys=True) == json.dumps(row['input'], sort_keys=True)
            run = simulate(analysis, case, [], [])
            assert not run.error and not run.events, run
            results[case] = relation(run.result)
            continue
        assert isinstance(arg, Sequence) and all(isinstance(i, Literal) and type(i.value) is int for i in arg.items)
        assert json.dumps({key.name: [i.value for i in arg.items]}) == json.dumps(row['input']), case
        run = simulate(analysis, case, [], [])
        assert not run.error and not run.events, run
        steps, stop, pending = run.result
        trace = [LANGUAGES[n] if type(n) is int else describe(LANGUAGES[n[0]], n[1]) for n in steps]
        results[case] = f'{",".join(trace)};{STATUS[stop]};{pending}'
    return results


def production(data):
    if '各次' in data:
        check = runpy.run_path(str(Path(__file__).with_name('test_reading_versions.py')))['versions']
        return relation(check(data['各次']))
    fragments = ('例{i}(){{return 1}}', '例{i}(){{ // }}\nreturn 2 ⊕ 1}}', 'syntax 加(){{', 'syntax 减(){{',
                 'syntax 缺(){{', 'syntax 歧(){{', '}}', '缺', '歧', '停', '异', '越', 'syntax 错(){{', '声明{i}')
    pieces = [fragments[n].format(i=i) for i, n in enumerate(data['片段'])]
    text = '\n'.join(pieces)
    operators = {'加': '+', '减': '-'}

    base = scoped.language()
    expanded = []
    prior = []
    invalid = []

    def read(raw, source, start):
        pos = start
        while pos < len(raw) and raw[pos].isspace():
            pos += 1
        char = raw[pos:pos + 1]
        if char in ('缺', '歧'):
            return Diagnostic(Span(source, pos, pos + 1), STATUS[4 if char == '缺' else 5], char)
        if char in ('停', '异', '越'):
            invalid.append(STATUS[8])
        if char == '停':
            return Syntax(Span(source, start, start), char)
        if char == '异':
            return Syntax(Span('异源', pos, pos + 1), char)
        if char == '越':
            return Syntax(Span(source, pos, len(raw) + 1), char)
        if char == '声':
            name = raw[pos:].partition('\n')[0]
            return Syntax(Span(source, pos, pos + len(name)), name)
        return base.reader(raw, source, start)

    def expand(item):
        if not isinstance(item.value, str):
            part = base.expand(item)
        else:
            span, label = item.span, item.value
            name = Name(span, label)
            part = Program((Function(span, label, (), ()),), (Import(span, '依赖', name),), '忽略',
                           (Effect(label, (), span),), (Requirement(span, label, '值'),),
                           (TypeAlias(span, name, TypeRef(span, 't')),),
                           (Variable(span, label, Literal(span, 1)),), (Import(span, '初始化', name),))
        expanded.append(part)
        return part

    def select(item, active, parts):
        name = item.value.name
        if name == '错':
            invalid.append(STATUS[9])
            return Diagnostic(replace(item.span, end=item.span.end + 1), 'bad', name)
        prior.append(parts)
        if name in operators:
            language = scoped.language(name=name, aliases=(('⊕', operators[name]),))
            return Selection(language, (item.span,))
        code = {'缺': 'missing_syntax_input', '歧': 'ambiguous_syntax'}[name]
        return Diagnostic(item.span, code, name)

    initial = replace(base, reader=read, expand=expand)
    try:
        reading = read_scoped(text, '原', initial, select)
    except ValueError as error:
        assert type(error) is ValueError
        message, = error.args
        assert invalid == [message], error
        return f';{message};0'
    assert not invalid, 'expected ValueError'
    if 13 in data['片段'][:len(reading.steps)]:
        assert prior == [tuple(expanded)]
        assert reading.program.root == '原'
        for field in fields(Program):
            if field.name != 'root':
                expected = tuple(v for part in expanded for v in getattr(part, field.name))
                assert getattr(reading.program, field.name) == expected, field.name
    trace = []
    declarations = []
    functions = iter(reading.program.functions)
    offset = 0
    openings = []
    for i, step in enumerate(reading.steps):
        assert step.scopes == tuple(openings), step
        token = data['片段'][i]
        if token in (2, 3):
            openings.append(step.syntax.span)
        assert step.definitions == tuple(openings[-1:]), step
        if token == 6 and openings:
            openings.pop()
        assert step.syntax.span == Span('原', offset, offset + len(pieces[i]))
        offset += len(pieces[i]) + 1
        if token == 13:
            fn = next(functions)
            assert fn.name == pieces[i] and fn.span == step.syntax.span
            declarations.append(int(fn.name[2:]) + 1)
        trace.append(describe(step.language, declarations))
        if token in (0, 1):
            fn = next(functions)
            assert fn.name == f'例{i}'
            if data['片段'][i] == 1:
                assert fn.body[0].value.operator == operators[step.language]
    assert next(functions, None) is None
    code = 'ok'
    pending = 0
    if reading.diagnostics:
        error, = reading.diagnostics
        code = error.code
        if code == 'syntax_error':
            pos = text.index('⊕', offset)
            assert error.span == Span('原', pos, pos + 1)
        elif code in ('missing_syntax_input', 'ambiguous_syntax'):
            pending = len(reading.steps) + 1
            assert reading.pending == Span('原', max(0, offset - 1), len(text))
            tail = reading.text[reading.pending.start:reading.pending.end]
            prefix = '\n' if reading.steps and len(reading.steps) < len(pieces) else ''
            assert tail == prefix + '\n'.join(pieces[len(reading.steps):]), tail
            if reading.steps and data['片段'][len(reading.steps) - 1] in (4, 5):
                assert error.span == reading.steps[-1].syntax.span
            else:
                assert error.span == Span('原', offset, offset + 1)
        elif code == 'unexpected_leave':
            assert error.span == reading.steps[-1].syntax.span
        elif code == 'missing_leave':
            assert error.span == reading.steps[0].syntax.span
    if not pending:
        assert reading.pending is None
    return f'{",".join(trace)};{code};{pending}'


def observations() -> list[dict]:
    model = evaluate(MODEL.read_text(encoding='utf-8'))
    filename = read_scoped.__code__.co_filename
    digest = sha256(Path(filename).read_bytes()).hexdigest()
    rows = []
    for row in CASES:
        tracer = Trace(count=True, trace=False)
        actual = tracer.runfunc(production, row['input'])
        hits = sorted(n for path, n in tracer.counts if path == filename)
        rows.append({**row, 'model': model[row['case']], 'actual': actual, 'hits': hits,
                     'implementation': digest, 'expectation_source': EXPECTATION_SOURCE})
    return rows


class ReadingModel(unittest.TestCase):
    def test_reading_stack(self):
        for row in observations():
            with self.subTest(case=row['case']):
                self.assertIs(type(row['expected']), str)
                self.assertEqual(row['model'], row['expected'])
                self.assertEqual(row['actual'], row['expected'])
                self.assertTrue(row['hits'])

    def test_all_nested_operator_choices_to_depth_five(self):
        for depth in range(1, 6):
            for mask in range(1 << depth):
                choices = [2 + ((mask >> i) & 1) for i in range(depth)]
                tokens = [v for op in choices for v in (op, 1)] + [1, 6] * depth + [0]
                active = ['出厂', *(LANGUAGES[op] for op in choices)]
                steps = [v for i in range(depth) for v in active[i:i + 2]]
                steps.extend(v for v in active[:0:-1] for _ in range(2))
                steps.append('出厂')
                self.assertEqual(production({'片段': tokens}), ','.join(steps) + ';ok;0')

    def test_ignore_selected_version(self):
        source = MODEL.read_text(encoding='utf-8')
        broken = evaluate(source.replace('同初始 ∧ 同选中 ∧ 同来源', '同初始 ∧ 同来源'))
        self.assertEqual(broken['Versions'], '同,同,异,异,同')

    def test_unread_tail_does_not_change_the_failed_selection(self):
        for tail in range(14):
            self.assertEqual(production({'片段': [4, tail, 6]}), '出厂;missing_syntax_input;2')
            self.assertEqual(production({'片段': [2, 5, tail, 6, 6]}), '出厂,加;ambiguous_syntax;3')

    def test_pending_starts_at_current_fragment(self):
        source = MODEL.read_text(encoding='utf-8')
        broken = evaluate(source.replace('项 - 3, 序号]', '项 - 3, 序号 + 1]'))
        self.assertEqual([r['case'] for r in CASES if broken[r['case']] != r['expected']],
                         ['ReaderMissing', 'ReaderAmbiguous'])

    def test_wrong_restore_and_early_activation(self):
        source = MODEL.read_text(encoding='utf-8')
        reset = source.replace('当前 = 当前.旧', '当前 = {法=0}')
        early = source.replace('if 项 ≥ 1', 'if 1 ≥ 序号 ∧ 项 ≥ 1 ∧ 1 ≥ 项 { 当前 = {旧=当前, 法=2} }\n        if 项 ≥ 1')
        for mutant, case in ((reset, 'Nested'), (early, 'Early')):
            broken = evaluate(mutant)
            self.assertEqual([r['case'] for r in CASES if broken[r['case']] != r['expected']], [case])
