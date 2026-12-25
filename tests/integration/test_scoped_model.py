"""Compare scoped handoffs, block allocation and expansion, and condition tables."""

import json
import runpy
import unittest
from dataclasses import replace
from hashlib import sha256
from inspect import getsourcelines
from pathlib import Path
from trace import Trace
from unittest.mock import patch

from amoeba_core import analyze, simulate
from amoeba_frontend import parse, scoped
from amoeba_sdk import (
    Call,
    Diagnostic,
    Environment,
    If,
    Literal,
    Name,
    Return,
    Sequence,
    Span,
)
from amoeba_sdk.reading import Enter, Leave, Selection, read_scoped

ROOT = Path(__file__).resolve().parents[2]
LAYOUT = runpy.run_path(str(ROOT / 'tests/toolchain/inventory/layout_sample.py'))
MODEL = ROOT / 'self/scoped.al'
EXPECTATION_SOURCE = 'self/scoped_cases.json'
CASES = json.loads((ROOT / EXPECTATION_SOURCE).read_bytes())


def literal(node):
    if isinstance(node, Sequence):
        return [literal(item) for item in node.items]
    assert isinstance(node, Literal) and type(node.value) in (int, bool), node
    return node.value


def compact(value):
    return json.dumps(value, separators=(',', ':'))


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
        algorithm, = [name for key, name in (('函数组', '分配操作'), ('参数组', '交接头'),
                                             ('新键', '块映射'), ('假时', '条件替换'), ('行组', '局部排印')) if key in row['input']]
        assert isinstance(call, Call) and call.name == algorithm, case
        args = {k.name: literal(v) for k, v in zip(call.keys, call.args, strict=True)}
        assert json.dumps(args, sort_keys=True) == json.dumps(row['input'], sort_keys=True), case
        run = simulate(analysis, case, [], [])
        assert not run.error and not run.events, run
        if algorithm == '分配操作':
            results[case] = ';'.join(','.join(map(str, group)) for group in run.result)
        elif algorithm == '局部排印':
            results[case] = LAYOUT['render'](args['行组'], run.result)
        elif type(run.result) is int:
            results[case] = {1: 'syntax_error', 2: 'duplicate_argument', 3: 'invalid_block_rule',
                             4: '块展开映射与原文不一致'}[run.result]
        else:
            results[case] = compact(run.result)
    return results


def header(data):
    names = ('库.甲', '乙')
    args = ('符="⊕"', '数=7', '开=true', '关=false', '值=外部')
    assert len(data['参数组']) <= len(names)
    calls = [names[i] + '(' + ','.join(args[k - 1] for k in group) + ')'
             for i, group in enumerate(data['参数组'])]
    text = ('language ' if data['环境'] else 'syntax ') + ','.join(calls) + (' {§' if data['开括'] else '')
    syntax = scoped.language().reader(text, '原', 0)
    if isinstance(syntax, Diagnostic):
        if not data['开括']:
            assert syntax.span == Span('原', len(text), len(text))
        return syntax.code
    assert syntax.span == Span('原', 0, len(text) - 1)
    head = syntax.value
    components = []
    for part in (head, *head.components):
        keys = []
        for key, value in part.arguments:
            index = '符数开关值'.index(key)
            expected = ('⊕', 7, True, False, '外部')[index]
            if index == 4:
                assert isinstance(value, Name)
                value = value.name
            assert type(value) is type(expected) and value == expected
            keys.append(index + 1)
        components.append([names.index(part.name) + 1, keys])
    return compact([head.environment, components])


def mapping(data):
    args = ','.join(f'源{n}={n}' for n in data['实参'])
    keys = tuple(f'键{n}' if n else '1坏' for n in data['新键'])
    lang = scoped.language(blocks=lambda _: (Span('定义', 0, 1), keys))
    syntax = lang.reader(f'例(){{return 用({args}){{7}}}}', '原', 0)
    if isinstance(syntax, Diagnostic):
        return syntax.code
    entry, = syntax.expansions
    if data['操作号'] != 1:
        syntax = replace(syntax, expansions=(replace(entry, operation=f"__块{data['操作号']}"),))
    try:
        function, = lang.expand(syntax).functions
    except ValueError as error:
        return str(error)
    block, statement = function.body
    call = statement.value
    assert block.name == call.args[-1].name == entry.operation == '__块1'
    assert tuple(key.name for key in call.keys) == entry.keys
    return compact([[int(key.removeprefix('键')) for key in entry.keys],
                    [*(arg.value for arg in call.args[:-1]), 0]])


def production(data):
    if '行组' in data:
        return LAYOUT['formatted'](data['行组'])
    if '参数组' in data:
        return header(data)
    if '新键' in data:
        return mapping(data)
    if '假时' in data:
        lang = scoped.language(condition=(data['假时'], data['真时']))
        syntax = lang.reader('例(原){统计={次数=0} 探测(){统计.次数=统计.次数+1 return 原} '
                             'if 探测(){return [true,统计.次数]} return [false,统计.次数]}', '原', 0)
        info = analyze(lang.expand(syntax), Environment('v'))
        assert not info.diagnostics, info.diagnostics
        results = [simulate(info, '例', [original], []) for original in (False, True)]
        assert all(not r.error and not r.events for r in results), results
        return compact([r.result for r in results])
    functions = []
    for i, group in enumerate(data['函数组']):
        body = ' '.join(f'__块{n}=1' if n else f'值{j}=用(){{1}}' for j, n in enumerate(group))
        functions.append(f'例{i}(){{ {body} }}')
    text = 'syntax 块(){' + '\n'.join(functions) + '} 后(){return 1}'
    rule = Span('定义', 0, 1)
    blocks = scoped.language(blocks=lambda _: (rule, ('动作',)))
    initial = scoped.language()
    reading = read_scoped(text, '原', initial, lambda *_: Selection(blocks, (rule,)))
    assert not reading.diagnostics, reading.diagnostics
    enter, *steps, leave, after = reading.steps
    assert isinstance(enter.syntax.value, Enter) and isinstance(leave.syntax.value, Leave)
    assert not after.scopes and after.version == initial.version
    groups = []
    for step, group in zip(steps, data['函数组'], strict=True):
        assert step.scopes == (enter.syntax.span,) and len(step.syntax.expansions) == group.count(0)
        assert all(e.operation.startswith('__块') for e in step.syntax.expansions)
        expansions = sorted(step.syntax.expansions, key=lambda e: e.statement.start)
        assert len({e.statement.start for e in expansions}) == len(expansions)
        groups.append(','.join(e.operation.removeprefix('__块') for e in expansions))
    return ';'.join(groups)


def observations() -> list[dict]:
    model = evaluate(MODEL.read_text(encoding='utf-8'))
    filename = scoped._operations.__code__.co_filename
    digest = sha256(Path(filename).read_bytes()).hexdigest()
    rows = []
    for row in CASES:
        tracer = Trace(count=True, trace=False)
        actual = tracer.runfunc(production, row['input'])
        hits = sorted(n for path, n in tracer.counts if path == filename and n > 0)
        rows.append({**row, 'model': model[row['case']], 'actual': actual, 'hits': hits,
                     'implementation': digest, 'expectation_source': EXPECTATION_SOURCE})
    return rows


class ScopedModel(unittest.TestCase):
    def test_versions_change_with_spelling_and_condition_then_recover(self):
        alias = (('⊕', '+'),)
        original = scoped.language(aliases=alias)
        selected = scoped.language(aliases=alias, preferred=('⊕',))
        inverted = scoped.language(aliases=alias, condition=(True, False))
        self.assertEqual(len({original.version, selected.version, inverted.version}), 3)
        self.assertEqual(original.version, scoped.language(aliases=alias).version)

    def test_operations(self):
        lines, start = getsourcelines(scoped._operations)
        targets = {n for n, line in enumerate(lines, start)
                   if line.rstrip() in ("        yield use, f'__块{index}'", '            index += 1')}
        for row in observations():
            with self.subTest(case=row['case']):
                self.assertIs(type(row['expected']), str)
                self.assertEqual(row['model'], row['expected'])
                self.assertEqual(row['actual'], row['expected'])
                self.assertTrue(row['hits'])
                self.assertEqual(row['hits'], sorted(set(row['hits'])))
                if '函数组' in row['input']:
                    self.assertEqual(len(targets.intersection(row['hits'])), 2 if row['case'] == 'Occupied' else 1)

    def test_later_names_and_fresh_function_numbering(self):
        for mask in range(64):
            busy = [i + 1 for i in range(6) if mask >> i & 1]
            free = [str(n) for n in range(1, 11) if n not in busy]
            for size in range(1, 5):
                data = {'函数组': [[0] * size + busy, [0]]}
                self.assertEqual(production(data), ','.join(free[:size]) + ';1', data)

    def test_reverse_allocation_is_visible_at_the_original_calls(self):
        allocate = scoped._operations

        def backwards(item):
            pairs = list(allocate(item))
            for (use, _), (_, name) in zip(reversed(pairs), pairs, strict=True):
                yield use, name

        with patch.object(scoped, '_operations', backwards):
            self.assertEqual(production({'函数组': [[0, 0, 0]]}), '3,2,1')

    def test_constant_results_still_expose_skipped_and_repeated_probes(self):
        data = {'假时': True, '真时': True}
        lower = scoped._lower

        def mutate(statement, condition, blocks):
            result = lower(statement, condition, blocks)
            if isinstance(result, If):
                expr = result.condition
                left = expr.right if skip else replace(expr, right=expr.left)
                return replace(result, condition=replace(expr, left=left))
            return result

        with patch.object(scoped, '_lower', mutate):
            for skip, counts in ((True, [0, 0]), (False, [2, 1])):
                self.assertEqual(json.loads(production(data)), [[True, count] for count in counts])

    def test_header_mapping_and_table_mutations(self):
        source = MODEL.read_text(encoding='utf-8')
        for old, new, case in [('环境 ∧ 序 > 1', '环境 ∧ 序 > 2', 'Environments'),
                               ('操作号 > 1', '操作号 > 2', 'Forged'),
                               ('if 探测() {', 'if ¬探测() {', 'Keep'),
                               ('深度 = 行首 + 1', '深度 = 当前.层 + 1', 'Inline')]:
            broken = evaluate(source.replace(old, new))
            self.assertNotEqual(broken[case], next(r['expected'] for r in CASES if r['case'] == case))

    def test_wrong_counter_scope_and_ignored_names(self):
        source = MODEL.read_text(encoding='utf-8')
        shared = source.replace('for 片段 in 函数组 {\n        编号 = 0', '编号 = 0\n    for 片段 in 函数组 {')
        ignored = source.replace('for 名 in 片段', 'for 名 in []')
        for mutant, case in ((shared, 'Reset'), (ignored, 'Occupied')):
            broken = evaluate(mutant)
            self.assertEqual([r['case'] for r in CASES if broken[r['case']] != r['expected']], [case])
