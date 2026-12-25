"""Compare scoped reader selection and ordered retry block references with the host."""

import inspect
import json
import runpy
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from trace import Trace

from amoeba_cli import read_project
from amoeba_core import analyze, simulate
from amoeba_frontend import parse
from amoeba_language import _transform, read_module
from amoeba_sdk import Call, Environment, Literal, Return, Sequence

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / 'examples/language'
MODEL = ROOT / 'self/transform.al'
EXPECTATION_SOURCE = 'self/transform_cases.json'
CASES = json.loads((ROOT / EXPECTATION_SOURCE).read_bytes())
CLIENT = '客户端.查询'
CODES = ('ok', 'syntax_error', 'unknown_syntax', 'private_name', 'missing_syntax_input',
         'ambiguous_syntax', 'sealed_rule')


def selection(values, code, pending):
    return f'{",".join(map(str, values))};{code};{pending}'


def literal(node):
    if isinstance(node, Sequence):
        return [literal(item) for item in node.items]
    assert isinstance(node, Literal) and type(node.value) is int, node
    return node.value


def responses(codes):
    return ''.join({0: 'T', 1: 'S', 2: 'D'}[code] for code in codes)


def summary(stats, consumed, remaining):
    return f"取预算:{stats['取预算']} 尝试:{stats['尝试']} 已消费:{consumed} 余项:{remaining}"


def evaluate(source):
    program, errors = parse(source, str(MODEL))
    assert not errors, errors
    info = analyze(program, Environment('v'))
    assert not info.diagnostics, info.diagnostics
    functions = {fn.name: fn for fn in program.functions}
    results = {}
    for row in CASES:
        case = row['case']
        fn = functions[case]
        assert not fn.params and len(fn.body) == 1 and isinstance(fn.body[0], Return), case
        call = fn.body[0].value
        reader = '片段' in row['input']
        named = '书写' in row['input']
        algorithm = '具名引用' if named else '选择读法' if reader else '块引用'
        assert isinstance(call, Call) and call.name == algorithm, case
        args = {k.name: literal(v) for k, v in zip(call.keys, call.args, strict=True)}
        assert json.dumps(args, sort_keys=True) == json.dumps(row['input'], sort_keys=True), case
        run = simulate(info, case, [], [])
        assert not run.error and not run.pending and not run.events, run
        result = run.result
        if named:
            errors = {1: 'unknown_argument', 2: 'duplicate_argument', 3: 'missing_argument', 4: 'invalid_syntax_rule'}
            results[case] = errors[result] if type(result) is int else ','.join(map(str, result))
            continue
        if reader:
            values, code, pending = result
            results[case] = selection(values, CODES[code], pending)
            continue
        results[case] = ('invalid_syntax_rule' if result is False else
                         summary(result, responses(result['已消费']), responses(result['余项'])))
    return results


def production(reading, data):
    if reading.diagnostics:
        error, = reading.diagnostics
        assert error.code == 'invalid_syntax_rule' and '按书写顺序' in error.message, error
        return error.code
    assert not reading.pending, reading.pending
    info = analyze(reading.program, Environment(reading.version, frozenset({CLIENT}), frozenset({'超时'})))
    assert not info.diagnostics, info.diagnostics
    run = simulate(info, '局部', (6, data['预算']), responses(data['响应']))
    assert not run.error and all(e.name == CLIENT and e.args == (6,) and tuple(k.name for k in e.keys) == ('月份',)
                                 for e in run.events), run
    return summary(run.result['统计'], ''.join(e.response for e in run.events), ''.join(run.remaining))


def read_selection(data, root, tracer, evidence):
    items = data['片段']
    rule = '数学(符号,原写法){return {别名=[{符号,原写法,首选=true}]}}'
    alias = '库.' if 3 in items or 4 in items else ''
    head = f'syntax {alias}数学(符号="⊕",原写法='
    pair = head + '"+"),数学(符号="⊖",原写法='
    fragments = (
        '}', rule, 'from ./库.al import 数学', 'import ./库.al as 库', 'import ./库.al as 库',
        '数学(符号,原写法){return 助手(符号=符号,原写法=原写法)}', rule.replace('数学', '助手'),
        head + '"+"){', head + '"-"){', head + '选择){', '例#(){return 3 ⊕ 1}',
        '反向(){return {条件=[true,false]}}', 'syntax 反向(){', 'language 反向(){',
        '例#(){if false {return 1} return 0}', pair + '"+"){', pair + '"-"){',
    )
    pieces = [fragments[n].replace('#', str(i)) for i, n in enumerate(items)]
    text = '\n'.join(pieces)
    source = root / 'main.al'
    if alias or 2 in items:
        (root / '库.al').write_text(('private ' if 4 in items else '') + rule, encoding='utf-8')
        source.write_text(text, encoding='utf-8')
        reading = tracer.runfunc(read_project, source, root)
    else:
        inputs = {'选择': ('+', '-')[data['选择'] - 1]} if data['选择'] else {}
        reading = tracer.runfunc(read_module, text, str(source), inputs=inputs)
    pending = 0
    if reading.pending:
        tail = reading.pending
        assert tail.source == str(source) and tail.end == len(text)
        pending, = (i + 1 for i in range(1, len(pieces)) if text[tail.start:] == '\n' + '\n'.join(pieces[i:]))
    if reading.diagnostics:
        error, = reading.diagnostics
        if error.code == 'syntax_error':
            fn, = reading.program.functions
            assert error.span.source == fn.span.source == str(source)
            evidence['inactive'] = [fn.name, fn.span.start, fn.span.end, error.span.start, error.span.end]
        if error.code == 'unknown_syntax':
            assert ('助手' if 5 in items else '数学') in error.message, error
        if error.code == 'ambiguous_syntax':
            assert ('首选.+' if 15 in items else '助手') in error.message, error
        return selection([], error.code, pending)
    info = analyze(reading.program, Environment(reading.version))
    assert not info.diagnostics, info.diagnostics
    values = []
    for i, item in enumerate(items):
        if item in (10, 14):
            run = simulate(info, f'例{i}', (), ())
            assert not run.error and not run.pending and not run.events, run
            values.append(run.result)
    return selection(values, 'ok', pending)


def observations() -> list[dict]:
    model = evaluate(MODEL.read_text(encoding='utf-8'))
    filename = _transform.__code__.co_filename
    digest = sha256(Path(filename).read_bytes()).hexdigest()
    lines, first = inspect.getsourcelines(_transform)
    callback, = [i for i, line in enumerate(Path(filename).read_text().splitlines(), 1)
                 if line.strip() == 'names = defaultdict(list)']
    selection_line, = [i for i, line in enumerate(Path(filename).read_text().splitlines(), 1)
                       if line.strip().startswith('return Selection(')]
    original = (EXAMPLES / 'retry.al').read_text(encoding='utf-8')
    rule = 'return {最多重试, 操作=块}'
    assert original.count(rule) == 1
    named = runpy.run_path(str(Path(__file__).with_name('test_named_transform.py')))['observe']
    rows = []
    with TemporaryDirectory(dir='/var/tmp') as directory:
        root = Path(directory).resolve()
        (root / 'operation.al').write_bytes((EXAMPLES / 'operation.al').read_bytes())
        source = root / 'retry.al'
        for row in CASES:
            data = row['input']
            tracer = Trace(count=True, trace=False)
            counts = {}
            if '书写' in data:
                actual = tracer.runfunc(named, data)
                hits = sorted(n for path, n in tracer.counts if path == filename and first <= n < first + len(lines))
            elif '片段' in data:
                actual = read_selection(data, root, tracer, counts)
                counts['callbacks'] = tracer.counts.get((filename, callback), 0)
                counts['selections'] = tracer.counts.get((filename, selection_line), 0)
                hits = sorted(n for path, n in tracer.counts if path == filename)
            else:
                fields = {(1, 2): '最多重试, 操作=块', (2, 1): '操作=块, 最多重试',
                          (1, 1): '最多重试, 操作=最多重试', (1,): '最多重试'}[tuple(data['引用'])]
                source.write_text(original.replace(rule, 'return {' + fields + '}'), encoding='utf-8')
                reading = tracer.runfunc(read_project, source, root)
                hits = sorted(n for path, n in tracer.counts if path == filename and first <= n < first + len(lines))
                actual = production(reading, data)
            assert hits, row['case']
            rows.append({**row, **counts, 'model': model[row['case']], 'actual': actual, 'hits': hits,
                         'implementation': digest, 'expectation_source': EXPECTATION_SOURCE})
    return rows


class TransformModel(unittest.TestCase):
    def test_transform(self):
        for row in observations():
            with self.subTest(case=row['case']):
                self.assertIs(type(row['expected']), str)
                self.assertEqual(row['model'], row['expected'])
                self.assertEqual(row['actual'], row['expected'])

    def test_mutations(self):
        source = MODEL.read_text(encoding='utf-8')
        for old, new, cases in [
            ('槽 = 乙位', '槽 = 2', ['Reverse']),
            ('if 编号 > 位置 ∨ 位置 > 编号 { return false }', '', ['Swap', 'Copy']),
            ('剩余 = 读取预算()', '剩余 = 读取预算() + 读取预算() - 预算', ['First', 'Retry', 'Exhaust', 'Zero']),
            ('层 = 层.外', '层 = 层', ['Reselect', 'EnvironmentIf']),
            ('取反=层.取反', '取反=0', ['EnvironmentIf']),
            ('运算 = 选择', '运算 = 1', ['InputSub']),
            ('if 助手数 > 1', 'if 助手数 > 2', ['DuplicateHelper']),
            ('if 运算 ≥ 次选运算', 'if 运算 > 次选运算', ['PreferredClash']),
        ]:
            with self.subTest(old=old):
                broken = evaluate(source.replace(old, new))
                self.assertEqual([r['case'] for r in CASES if broken[r['case']] != r['expected']], cases)
