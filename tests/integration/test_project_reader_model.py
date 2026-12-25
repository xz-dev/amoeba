"""Compare one scoped indentation selection and its dependency slice with read_project."""

import inspect
import json
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from trace import Trace
from unittest.mock import patch

import amoeba_cli
from amoeba_cli import read_project
from amoeba_core import analyze, simulate
from amoeba_frontend import parse
from amoeba_sdk import Call, Environment, Literal, Return, Sequence

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / 'self/project_reader.al'
EXPECTATION_SOURCE = 'self/project_reader_cases.json'
CASES = json.loads((ROOT / EXPECTATION_SOURCE).read_bytes())
FILES = '-甲乙主库'
CODES = ('ok', 'unknown_syntax', 'ambiguous_syntax', 'import_error', 'missing_syntax_input', 'private_name')
TAIL = '答():\n return 7 }'


def literal(node):
    if isinstance(node, Sequence):
        return [literal(item) for item in node.items]
    assert isinstance(node, Literal) and type(node.value) is int, node
    return node.value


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
        assert isinstance(call, Call) and call.name == '项目读法', case
        args = {k.name: literal(v) for k, v in zip(call.keys, call.args, strict=True)}
        assert json.dumps(args, sort_keys=True) == json.dumps(row['input'], sort_keys=True), case
        run = simulate(info, case, [], [])
        assert not run.error and not run.pending and not run.events, run
        code, pending, definitions, imports, conflicts = run.result
        sites = '、'.join(f'库.al:{start}' + (f' (./{FILES[n]}.al)' if n != 4 else '') for start, n in conflicts)
        results[case] = ';'.join((CODES[code], str(pending), ''.join(FILES[i] for i in definitions),
                                  ''.join(FILES[i] for i in imports), sites))
    return results


def production(data, root, tracer):
    entry = root / '主.al'
    rules = ('r(){return {缩进=true}}', 'r(){return h()}', 'r(){h=true return {缩进=h}}')
    helper = 'h(){return {缩进=true}}'
    fragments = ('', rules[0], 'from ./库.al import r', 'import ./库.al as 库',
                 'syntax r(){' + TAIL, 'syntax 库.r(){' + TAIL)
    text = '\n'.join(fragments[i] for i in data['入口'])
    entry.write_text(text, encoding='utf-8')
    imports = [helper if i == 4 else f'from ./{FILES[i]}.al import h' for i in data['候选']]
    (root / '库.al').write_text('\n'.join([*imports, rules[data['规则']]]), encoding='utf-8')
    (root / '甲.al').write_text(('', helper, 'private ' + helper, 'h=0')[data['甲']], encoding='utf-8')
    reading = tracer.runfunc(read_project, entry, root)
    pending = 0
    if tail := reading.pending:
        assert tail.source == str(entry) and tail.end == len(text) and text[tail.start:] == TAIL, tail
        pending = tail.end - tail.start
    if reading.diagnostics:
        error, = reading.diagnostics
        sites = ''
        if error.code == 'ambiguous_syntax':
            assert error.message.startswith('h 有多个定义：'), error
            sites = error.message.split('：', 1)[1].replace(f'{root}/', '')
        if error.code == 'import_error':
            assert './主.al：读法不能通过导入重新读取尚未读完的入口' in error.message, error
        return f'{error.code};{pending};;;{sites}'
    answer, = (step for step in reading.steps if step.syntax.span.start == text.index('答'))
    definitions = ''.join(Path(span.source).stem for span in answer.definitions)
    targets = ''.join(Path(item.target).stem for item in reading.program.imports)
    return f'ok;{pending};{definitions};{targets};'


def observations() -> list[dict]:
    model = evaluate(MODEL.read_text(encoding='utf-8'))
    filename = read_project.__code__.co_filename
    digest = sha256(Path(filename).read_bytes()).hexdigest()
    rows = []
    for row in CASES:
        tracer = Trace(count=True, trace=False)
        record = {**row, 'model': model[row['case']], 'implementation': digest, 'expectation_source': EXPECTATION_SOURCE}
        try:
            with (TemporaryDirectory(dir='/var/tmp') as directory,
                  patch.object(amoeba_cli, '_read_file', wraps=amoeba_cli._read_file) as read):
                record['actual'] = production(row['input'], Path(directory).resolve(), tracer)
                record['files'] = [call.args[0].name for call in read.call_args_list]
        except (AssertionError, AttributeError, LookupError, OSError, TypeError, ValueError) as error:
            record['gap'] = f'{type(error).__name__}: {error}'
        record['hits'] = sorted(n for path, n in tracer.counts if path == filename)
        rows.append(record)
    return rows


class ProjectReaderModel(unittest.TestCase):
    def test_project_reader(self):
        lines, start = inspect.getsourcelines(read_project)
        early, = (n for n, line in enumerate(lines, start) if line.strip() == 'return reading')
        for row in observations():
            with self.subTest(case=row['case']):
                self.assertNotIn('gap', row)
                self.assertTrue(row['hits'])
                self.assertIs(type(row['expected']), str)
                self.assertEqual(row['actual'], row['expected'])
                self.assertEqual(row['model'], row['expected'])
                self.assertEqual(early in row['hits'], row['case'] == 'Local' or not row['expected'].startswith('ok;'))

    def test_mutations(self):
        source = MODEL.read_text(encoding='utf-8')
        for old, new, cases in [
            ('可见 = 0', '可见 = 2', ['Late']),
            ('4 ≥ 项 ∧ 可见 ≥ 3', '4 ≥ 项 ∧ 可见 > 3', ['BareAlias']),
            ('规则 > 0', '规则 ≥ 0', ['UnusedBackEdge']),
            ('起点 + 21', '起点 + 20', ['TwoImports', 'MixedSites']),
            ('甲 > 1', '甲 > 2', ['Private']),
            ('4,16,', '4,0,', ['Variable']),
        ]:
            with self.subTest(old=old):
                broken = evaluate(source.replace(old, new))
                self.assertEqual([r['case'] for r in CASES if broken[r['case']] != r['expected']], cases)
