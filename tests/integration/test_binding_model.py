"""Compare single-file and cross-file bindings and rejection spans with analyze."""

import json
import unittest
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from trace import Trace
from unittest.mock import patch

from amoeba_core import analyze, simulate
from amoeba_frontend import parse
from amoeba_sdk import Call, Environment, Literal, Program, Return, Sequence

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / 'self/binding.al'
EXPECTATION_SOURCE = 'self/binding_cases.json'
CASES = json.loads((ROOT / EXPECTATION_SOURCE).read_bytes())
FILES = ('', '主.al', '库.al', '另.al')
NAMES = (*'函甲乙丙', '库', '库.函', './缺.al')
CODES = ('unresolved_name', 'unresolved_call', 'duplicate_argument', 'unknown_argument',
         'arity_mismatch', 'missing_argument', 'duplicate_definition', 'unresolved_import', 'private_name')


def literal(node):
    if isinstance(node, Sequence):
        return [literal(item) for item in node.items]
    assert isinstance(node, Literal) and type(node.value) is int, node
    return node.value


def prepare(source):
    program, errors = parse(source, str(MODEL))
    assert not errors, errors
    info = analyze(program, Environment('v'))
    assert not info.diagnostics, info.diagnostics
    return info


def evaluate(info, row):
    case = row['case']
    fn = info.definition(case)
    assert not fn.params and len(fn.body) == 1 and isinstance(fn.body[0], Return), case
    call = fn.body[0].value
    cross = '导入' in row['input']
    assert isinstance(call, Call) and call.name == ('跨文件绑定' if cross else '绑定'), case
    args = {k.name: literal(v) for k, v in zip(call.keys, call.args, strict=True)}
    assert json.dumps(args, sort_keys=True) == json.dumps(row['input'], sort_keys=True), case
    run = simulate(info, case, [], [])
    assert not run.error and not run.pending and not run.events, run
    bindings, errors = run.result
    if cross:
        parts = [f'{FILES[u]}[{a},{b})->{FILES[target]}[{c},{d})' for u, a, b, target, c, d in bindings]
        parts.extend(f'{CODES[code]}:{NAMES[name]}@{FILES[file]}[{a},{b})' for code, name, file, a, b in errors)
        return ';'.join(parts)
    parts = [f'[{a},{b})->[{c},{d})' for a, b, c, d in bindings]
    parts.extend(f'{CODES[code]}:{NAMES[name]}[{a},{b})' for code, name, a, b in errors)
    return ';'.join(parts)


def cross_program(data):
    headers = ('', 'from ./库.al import 函\n', 'from ./另.al import 函\n', 'import ./库.al as 库\n',
               'import ./另.al as 库\n', 'from ./缺.al import 函\n')
    header = ''.join(headers[item] for item in data['导入'])
    use = ('', '函', '函()', '库.函()', '库.函')[data['使用']]
    param = use[0] if data['遮蔽'] == 1 else ''
    local = f'{use[0]}=0 ' if data['遮蔽'] == 2 else ''
    main = f'{header}主({param}){{{local}return {use}}}'
    third = '函(){return 0}'
    library = ('辅(){return 0}', third, 'private ' + third, headers[2] + '辅(){return 函()}')[data['库']]
    targets = {'./库.al': '库.al', './另.al': '另.al', './缺.al': None}
    functions, imports = [], []
    for source, text in zip(FILES[1:], (main, library, third), strict=True):
        unit, errors = parse(text, source)
        assert not errors, errors
        functions.extend(unit.functions)
        imports.extend(replace(imp, target=targets[imp.path]) for imp in unit.imports)
    return Program(tuple(functions), tuple(imports), root='主.al')


def production(data, tracer):
    if '导入' in data:
        info = tracer.runfunc(analyze, cross_program(data), Environment('v'))
        parts = [f'{u.source}[{u.start},{u.end})->{d.source}[{d.start},{d.end})' for u, d in info.bindings]
        parts.extend(f'{e.code}:{e.message}@{e.span.source}[{e.span.start},{e.span.end})' for e in info.diagnostics)
        return ';'.join(parts)
    origin = data['来源']
    prefix = '//😀\n' * data['前缀']
    param = '函' if origin == 3 else ''
    local = '函=0 ' if origin == 2 else ''
    args = ','.join(f'{NAMES[key]}=1' for key in data['键'])
    call = f'({args})' if data['调用'] else ''
    target = '函(甲,乙){return 0}' if origin else ''
    text = f'{prefix}主({param}){{{local}return 函{call}}}{target}'
    program, errors = parse(text, '主.al')
    assert not errors, errors
    info = tracer.runfunc(analyze, program, Environment('v'))
    assert all(u.source == d.source == '主.al' for u, d in info.bindings)
    assert all(e.span.source == '主.al' for e in info.diagnostics)
    parts = [f'[{u.start},{u.end})->[{d.start},{d.end})' for u, d in info.bindings]
    parts.extend(f'{e.code}:{e.message}[{e.span.start},{e.span.end})' for e in info.diagnostics)
    return ';'.join(parts)


def observations() -> list[dict]:
    info = prepare(MODEL.read_text(encoding='utf-8'))
    filename = analyze.__code__.co_filename
    digest = sha256(Path(filename).read_bytes()).hexdigest()
    rows = []
    for row in CASES:
        tracer = Trace(count=True, trace=False)
        record = {**row, 'implementation': digest, 'expectation_source': EXPECTATION_SOURCE}
        try:
            record['actual'] = production(row['input'], tracer)
            record['model'] = evaluate(info, row)
        except (AssertionError, AttributeError, LookupError, TypeError, ValueError) as error:
            if 'actual' in record:
                record['unpaired_actual'] = record.pop('actual')
            record['gap'] = f'{type(error).__name__}: {error}'
        record['hits'] = sorted(n for path, n in tracer.counts if path == filename)
        rows.append(record)
    return rows


class BindingModel(unittest.TestCase):
    def test_binding(self):
        for row in observations():
            with self.subTest(case=row['case']):
                self.assertNotIn('gap', row)
                self.assertTrue(row['hits'])
                self.assertIs(type(row['expected']), str)
                self.assertEqual(row['actual'], row['expected'])
                self.assertEqual(row['model'], row['expected'])

    def test_mutations(self):
        source = MODEL.read_text(encoding='utf-8')
        for old, new, cases in [
            ('基 = 4', '基 = 5', ['Shifted']),
            ('基 + 4,基 + 5', '基 + 2,基 + 3', ['Local', 'Dynamic']),
            ('函首 + 名 + 名', '函首 + 2', ['Ordered', 'Reversed', 'Missing']),
            ('if 缺 {', 'if 缺 ∧ 形 > 1 {', ['Missing', 'RepeatedWrong']),
            ('if 重复 {', 'if 静态 ∧ 重复 {', ['DynamicDuplicate']),
            ('if 名 > 2', 'if 名 > 3', ['Wrong', 'Shifted', 'RepeatedWrong']),
            ('别名 = 文件', '别名 = 2', ['ThirdAlias', 'DuplicateAlias']),
            ('私有 = 库 ≥ 2 ∧ 2 ≥ 库', '私有 = false', ['PrivateCall', 'PrivateRead']),
            ('if 0 ≥ 库 ∨ 库 > 2 { 目标 = 0 }', 'if 0 ≥ 库 { 目标 = 0 }', ['IndirectAlias']),
            ('定 = 基 + 4', '定 = 基 + 2', ['NamedLocal', 'AliasLocal']),
            ('if 0 ≥ 别名 { 别名 = 文件 }', '别名 = 文件', ['DuplicateAlias']),
            ('[7,6,1,基,位 + 1]', '[7,6,1,位,位 + 1]', ['MissingFile']),
            ('[2,32,35,3,0,13]', '[1,32,35,3,0,13]', ['IndirectNamed', 'IndirectAlias']),
        ]:
            with self.subTest(old=old):
                broken = prepare(source.replace(old, new))
                self.assertEqual([r['case'] for r in CASES if evaluate(broken, r) != r['expected']], cases)

    def test_single_gap(self):
        for case, change, actual in [
            ('Forward', {'来源': 0}, 'unresolved_name:函[11,12)'),
            ('ThirdAlias', {'导入': [3]}, '主.al[30,35)->库.al[0,13)'),
        ]:
            with self.subTest(case=case):
                example = next(r for r in CASES if r['case'] == case)
                with patch.dict(example, input={**example['input'], **change}):
                    rows = observations()
                gap, = (r for r in rows if 'gap' in r)
                self.assertEqual(gap['case'], case)
                self.assertTrue(gap['hits'])
                self.assertNotIn('actual', gap)
                self.assertEqual(gap['unpaired_actual'], actual)
                self.assertEqual(len(rows), len(CASES))
