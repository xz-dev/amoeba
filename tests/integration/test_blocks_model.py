"""Ordinary block capture and finite source edits during recovery."""

import json
import unittest
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from trace import Trace

from amoeba_core import analyze, simulate
from amoeba_frontend import parse, scoped
from amoeba_frontend.blocks import as_functions
from amoeba_frontend.scoped import language
from amoeba_sdk import (
    Call,
    Environment,
    Function,
    Literal,
    Record,
    Return,
    Sequence,
    Span,
)
from amoeba_sdk.reading import Selection, read_scoped

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / 'self/blocks.al'
EXPECTATION_SOURCE = 'self/blocks_cases.json'
CASES = json.loads((ROOT / EXPECTATION_SOURCE).read_bytes())
RULE = Span('定义', 0, 1)
EDIT_PARTS = {
    1: '=1', 2: '=2', 3: '甲', 4: '乙', 5: '主(y){__块1() {x=', 6: 'y', 7: ' // 步\n ',
    8: 'return ', 9: '"字"', 10: '((x))', 11: '}\n', 12: 'return 用(', 13: '值=用(',
    14: ', // 实参\n ', 15: ', ', 16: '动作=__块1)', 17: ' __块2() {', 18: '值}\n ',
    19: 'return 用(动作=__块2)', 20: '}', 21: '没有块展开映射', 22: '块展开映射与原文不一致',
    23: '展开位置冲突或越界', 24: '出厂读法与展开结构不一致', 25: ' ', 26: '(y)',
}


def checked(source, filename):
    program, errors = parse(source, filename)
    assert not errors, errors
    analysis = analyze(program, Environment('v'))
    assert not analysis.diagnostics, analysis.diagnostics
    return {fn.name: fn for fn in program.functions}, analysis


def run(analysis, name, args):
    result = simulate(analysis, name, args, [])
    assert not result.error and not result.events, result
    return result.result


def literal(node):
    if isinstance(node, Sequence):
        return [literal(item) for item in node.items]
    if isinstance(node, Record):
        return {name.name: literal(value) for name, value in node.fields}
    assert isinstance(node, Literal)
    return node.value


def evaluate(source):
    functions, analysis = checked(source, str(MODEL))
    results = {}
    for row in CASES:
        case = row['case']
        example = functions[case]
        assert not example.params and len(example.body) == 1 and isinstance(example.body[0], Return), case
        call = example.body[0].value
        edit = '块数' in row['input']
        intervals = '区间' in row['input']
        name = '核对编辑' if intervals else '编辑块' if edit else '回退'
        assert isinstance(call, Call) and call.name == name, case
        args = {k.name: literal(v) for k, v in zip(call.keys, call.args, strict=True)}
        assert json.dumps(args, sort_keys=True) == json.dumps(row['input'], sort_keys=True), case
        result = run(analysis, case, [])
        if intervals:
            results[case] = '返回:' + ','.join(map(str, result)) if isinstance(result, list) else EDIT_PARTS[result]
        elif edit:
            assert isinstance(result, list), case
            results[case] = ''.join(EDIT_PARTS[n] for n in result)
        elif result == []:
            results[case] = '读法不完整'
        else:
            candidate, value = result
            assert candidate == (2 if args['占用'] else 1), case
            assert type(value) is int, case
            results[case] = f'值:{value}'
    return results


def edit_production(data, tracer):
    def resolve(call):
        names = {'a': '甲', 'b': '乙'}
        return RULE, (*[names[key.name] for key in call.keys], '动作')

    args = ', // 实参\n '.join(('a=1', 'b=2')[n - 1] for n in (data['首键'], data['次键']) if n)
    body = 'x=(y) // 步\n ((x))' if data['间隔'] else 'x=y"字"'
    call = f'用({args}){{{body}}}'
    statements = ('return y', f'return {call}', f'值={call} return 用(){{值}}')
    source = '主(y){' + statements[data['块数']] + '}'
    reading = read_scoped(source, '原', language(blocks=resolve), None)
    assert not reading.diagnostics and reading.pending is None, reading
    step, = reading.steps
    assert len(step.syntax.expansions) == data['块数']
    if data['映射偏移']:
        entry, = step.syntax.expansions
        block = replace(entry.block, start=entry.block.start + data['映射偏移'])
        step = replace(step, syntax=replace(step.syntax, expansions=(replace(entry, block=block),)))
    reading = replace(reading, steps=(step,))
    try:
        return tracer.runfunc(as_functions, reading)
    except ValueError as exc:
        assert str(exc) in ('没有块展开映射', '块展开映射与原文不一致', '展开位置冲突或越界',
                            '出厂读法与展开结构不一致'), exc
        return str(exc)


def check_edits(data, tracer):
    text = '甲(){return 用(){1}}\n乙(){return 用(){2}}'
    active = language(blocks=lambda _: (RULE, ('动作',)))
    reading = read_scoped(text, '原', active, None)
    assert not reading.diagnostics and not reading.pending
    available = {}
    for step in reading.steps:
        entry, = step.syntax.expansions
        available[entry.block.start, entry.block.end, int(text[entry.result.start:entry.result.end])] = step
    steps = tuple(available[item['起'], item['止'], item['值']] for item in data['区间'])
    functions = []
    for fn, value in zip(reading.program.functions[:len(data['原返回'])], data['原返回'], strict=True):
        local, caller = fn.body
        ret, = local.body
        changed = replace(ret, value=replace(ret.value, value=value))
        functions.append(replace(fn, body=(replace(local, body=(changed,)), caller)))
    bound = replace(reading.program, functions=tuple(functions))
    try:
        output = tracer.runfunc(as_functions, replace(reading, program=bound, steps=steps))
    except ValueError as exc:
        assert str(exc) in ('展开位置冲突或越界', '出厂读法与展开结构不一致'), exc
        return str(exc)
    program, errors = parse(output, '原')
    assert not errors and [fn.name for fn in program.functions] == ['甲', '乙']
    return '返回:' + ','.join(str(fn.body[0].body[0].value.value) for fn in program.functions)


def production(data, tracer):
    if '区间' in data:
        return check_edits(data, tracer)
    if '块数' in data:
        return edit_production(data, tracer)
    name = '__块1' if data['占用'] else '值'
    body = f'return 用() {{ {name} }}'
    if data['嵌套']:
        body = f'内({name}) {{ {body} }} return 内({name}={data["内值"]})'
    main = f'主({name}) {{ {body} }}'
    source = '用(动作) { return 动作() } syntax 例() { '
    source += '前() { return 用() { 1 } } } ' + main if data['越界'] else main + ' }'
    active = language(blocks=lambda _: (RULE, ('动作',)))
    reading = read_scoped(source, '原', language(), lambda *_: Selection(active, (RULE,)))
    try:
        output = tracer.runfunc(as_functions, reading)
    except ValueError as exc:
        assert reading.diagnostics and str(exc) == '读法不完整', exc
        assert reading.diagnostics[0].span.start >= source.index(main), reading.diagnostics
        return str(exc)
    functions, analysis = checked(output, '原')
    scope = functions['主']
    if data['嵌套']:
        scope = scope.body[0]
        assert isinstance(scope, Function) and scope.name == '内'
    local, ret = scope.body
    assert isinstance(local, Function) and not local.params
    assert local.name == ('__块2' if data['占用'] else '__块1')
    assert isinstance(local.body[0], Return) and local.body[0].value.name == name
    assert isinstance(ret, Return) and ret.value.args[0].name == local.name
    value = run(analysis, '主', [data['外值']])
    assert type(value) is int, value
    return f'值:{value}'


def observations() -> list[dict]:
    model = evaluate(MODEL.read_text(encoding='utf-8'))
    filename = as_functions.__code__.co_filename
    content = Path(filename).read_bytes()
    digest = sha256(content).hexdigest()
    lines = content.decode().splitlines()
    rows = []
    for row in CASES:
        tracer = Trace(count=True, trace=False)
        actual = production(row['input'], tracer)
        hits = sorted({n for path, n in tracer.counts if path == filename and n > 0})
        assert hits, row['case']
        if '外值' in row['input']:
            terminal = "raise ValueError('读法不完整')" if actual == '读法不完整' else 'return output'
            assert sum(lines[n - 1].strip() == terminal for n in hits) == 1, row['case']
        rows.append({**row, 'model': model[row['case']], 'actual': actual, 'hits': hits,
                     'implementation': digest, 'expectation_source': EXPECTATION_SOURCE})
        if actual == '块展开映射与原文不一致':
            peer = Path(scoped.__file__)
            raw = peer.read_bytes()
            reject, = [i for i, line in enumerate(raw.decode().splitlines(), 1)
                       if line.strip() == "raise ValueError('块展开映射与原文不一致')"]
            assert (str(peer), reject) in tracer.counts
            rows[-1]['rejection'] = {'module': 'packages/frontend/amoeba_frontend/scoped.py',
                                     'sha256': sha256(raw).hexdigest(), 'line': reject}
    return rows


class BlocksModel(unittest.TestCase):
    def test_capture_after_recovery(self):
        for row in observations():
            with self.subTest(case=row['case']):
                self.assertEqual(row['model'], row['expected'])
                self.assertEqual(row['actual'], row['expected'])

    def test_moving_the_recovered_function_changes_its_capture(self):
        active = language(blocks=lambda _: (RULE, ('动作',)))
        for occupied in ('', '__块1=29 '):
            for inner in range(6):
                source = ('用(动作){return 动作()} 主(外){' + occupied
                          + '内(外){return 用(){外}} return 内(外=' + str(inner) + ')}')
                reading = read_scoped(source, '原', active, None)
                output = as_functions(reading)
                prefix, nested = output.split('内(外){')
                local, caller = nested.split('\n', 1)
                candidate = '__块2' if occupied else '__块1'
                self.assertTrue(local.startswith(candidate + '()'))
                self.assertIn(f'用(动作={candidate})', caller)
                moved = prefix + local + ' 内(外){' + caller
                original = analyze(reading.program, Environment('v'))
                _, recovered = checked(output, '原')
                _, wrong = checked(moved, '错绑')
                for outer in range(6):
                    self.assertEqual([run(info, '主', [outer]) for info in (original, recovered, wrong)],
                                     [inner, inner, outer])

    def test_counts_alone_cannot_distinguish_edits(self):
        text = MODEL.read_text()
        counts = evaluate(text.replace('终点 > 段.起', '终点 > 0'))
        self.assertEqual(counts['Disjoint'], '展开位置冲突或越界')
        ignored = evaluate(text.replace('(新 > 旧 ∨ 旧 > 新)', 'false'))
        self.assertEqual(ignored['Altered'], '返回:1,2')
        self.assertEqual(ignored['Mismatch'], '出厂读法与展开结构不一致')

    def test_swapped_arguments(self):
        source = MODEL.read_text(encoding='utf-8')
        swapped = source.replace('键=首键', '键=临时').replace('键=次键', '键=首键').replace('键=临时', '键=次键')
        broken = evaluate(swapped)
        self.assertEqual([r['case'] for r in CASES if broken[r['case']] != r['expected']], ['Ordered'])

    def test_wrong_capture_and_leaked_activation(self):
        source = MODEL.read_text(encoding='utf-8')
        for before, after, case in [('捕获 = 内值', '捕获 = 外值', 'Shadow'),
                                    ('if 越界', 'if false', 'Escaped')]:
            broken = evaluate(source.replace(before, after))
            self.assertEqual([r['case'] for r in CASES if broken[r['case']] != r['expected']], [case])
