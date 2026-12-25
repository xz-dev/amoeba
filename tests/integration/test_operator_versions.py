"""Reopen one file after each edit. Compare reuse against both a clean process and independent answers."""

import json
import subprocess
import sys
import unittest
from dataclasses import asdict
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

from amoeba_cli import read_project
from amoeba_core import analyze, inquire, simulate
from amoeba_core.flow import program_flow
from amoeba_core.structure import Query, prove
from amoeba_core.verify_structure import verify
from amoeba_recheck import Rechecks
from amoeba_sdk import Environment

ORIGINAL = (Path(__file__).resolve().parents[2] / 'examples/language/operators.al').read_text(encoding='utf-8')


def observe(path, cache=None):
    reading = read_project(path, path.parent)
    report = {'version': reading.version, 'rules': [s.version for s in reading.steps],
              'diagnostics': [asdict(d) for d in reading.diagnostics], 'pending': None}
    if reading.pending:
        report['pending'] = asdict(reading.pending)
    if reading.diagnostics or reading.pending:
        return report, None
    info = analyze(reading.program, Environment(reading.version))
    if info.diagnostics:
        raise AssertionError(info.diagnostics)

    def query():
        return inquire(info, '对照', args=(), responses='TS')

    answer = query() if cache is None else cache.compute('对照', (info, (), 'TS'), query)
    run = answer.simulation
    report.update(result=run.result, events=[asdict(e) for e in run.events], remaining=list(run.remaining),
                  status=answer.status, targets=[asdict(s.call.definition) for s in info.calls if s.call.definition])
    return report, answer


class OperatorVersions(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())).resolve() / '例.al'

    def test_same_text_edits_deletion_and_undo(self):
        changed = ORIGINAL.replace('运算=异或', '运算=乘方')
        renamed = ORIGINAL.replace('"^"', '"⊕"', 1)
        deleted = ORIGINAL[:ORIGINAL.index('初始(')] + ORIGINAL[ORIGINAL.index('后来('):]
        # The operation declaration and both uses keep their exact ranges.
        body = ORIGINAL.replace('位 = 1', '位 = 2')
        cache = Rechecks(verify=True)
        saved = proof = None
        for source, expected in [(ORIGINAL, [1, 8]), (changed, [8, 8]), (ORIGINAL, [1, 8]),
                                 (body, [2, 8]), (renamed, 'syntax_error'),
                                 (renamed.replace('2 ^ 3', '2 ⊕ 3', 1), [1, 8]),
                                 (deleted, 'unknown_syntax'), (ORIGINAL, [1, 8])]:
            self.path.write_text(source, encoding='utf-8')
            current, answer = observe(self.path, cache)
            cold = subprocess.check_output([sys.executable, '-B', __file__, self.path], timeout=15)
            self.assertEqual(current, json.loads(cold))
            if isinstance(expected, str):
                error, = current['diagnostics']
                self.assertEqual(error['code'], expected)
                start = source.index('^ 3') if source == renamed else source.index('syntax 初始')
                self.assertEqual(error['span']['start'], start)
                self.assertNotIn('result', current)
                continue
            self.assertEqual(current['result'], expected)
            self.assertEqual((current['events'], current['remaining']), ([], ['T', 'S']))
            flow = program_flow(answer.dependencies, ('对照',))
            question = Query(flow.calls, flow.version, 'calls', '对照', 'order')
            if saved is None:
                saved, first = answer, current
                proof = prove(question)
            if source == ORIGINAL:
                self.assertEqual(first, current)
                self.assertTrue(verify(question, proof))
            else:
                self.assertNotEqual(current['version'], first['version'])
                self.assertEqual(saved.against(answer).status, 'stale')
                self.assertFalse(verify(question, proof))
                if source == body:
                    self.assertEqual(current['targets'], first['targets'])
                    self.assertNotEqual(current['rules'], first['rules'])
        self.assertEqual((cache.hits, cache.verified, cache.recomputed), (2, 2, 4))

    def test_same_source_and_target_ranges_different_imported_implementation(self):
        library = self.path.with_name('库.al')
        definitions, start, uses = ORIGINAL.partition('初始(符号, 原写法)')
        self.path.write_text('from ./库.al import 计算\nfrom ./库.al import 乘方\n' + start
                             + uses.replace('运算=异或', '运算=计算'), encoding='utf-8')
        cache = Rechecks(verify=True)
        previous = None
        first = '异或(左=a,  右=b)'
        for op, expected in [(first, [1, 8]), ('乘方(底数=a,指数=b)', [8, 8]), (first, [1, 8])]:
            library.write_text(definitions + '计算(a,b){return ' + op + '}', encoding='utf-8')
            current, answer = observe(self.path, cache)
            self.assertEqual(current, json.loads(subprocess.check_output(
                [sys.executable, '-B', __file__, self.path], timeout=15)))
            self.assertEqual(current['result'], expected)
            if previous is not None:
                self.assertEqual(current['targets'], previous[0]['targets'])
                self.assertNotEqual(current['rules'], previous[0]['rules'])
                self.assertEqual(previous[1].against(answer).status, 'stale')
            previous = current, answer
        self.assertEqual((cache.recomputed, cache.hits, cache.verified), (2, 1, 1))

    def test_late_runtime_helper_is_not_a_compile_time_input(self):
        start = ORIGINAL.index('异或(左, 右)')
        helper = ORIGINAL[:start]
        main = ORIGINAL[start:]
        self.path.write_text(main + helper, encoding='utf-8')
        first, answer = observe(self.path)
        self.assertEqual(first.get('result'), [1, 8], first)
        self.path.write_text(main + helper.replace('余=数', '余=0'), encoding='utf-8')
        second, edited = observe(self.path)
        self.assertEqual(second['result'], [0, 8])
        self.assertEqual(second['targets'], first['targets'])
        self.assertEqual(answer.against(edited).status, 'stale')
        self.path.write_text(main, encoding='utf-8')
        reading = read_project(self.path, self.path.parent)
        self.assertFalse(reading.diagnostics)
        info = analyze(reading.program, Environment(reading.version))
        self.assertIn('unresolved_call', [d.code for d in info.diagnostics])

    def test_only_runtime_paths_may_take_a_reference_to_a_late_helper(self):
        prefix = ('助(){return 后()}\n代理(){别=助 return 别()}\n'
                  '合(甲,乙){%s}\n选(){%s return {别名=[{符号=94,原写法=43,运算=合}]}}\n'
                  'syntax 选(){例(){return 2 ^ 3}}\n后(){return 8}')
        for body in ('别=助 return 别()', 'return 代理()', 'return 助()'):
            self.path.write_text(prefix % (body, ''), encoding='utf-8')
            reading = read_project(self.path, self.path.parent)
            self.assertFalse(reading.diagnostics, reading.diagnostics)
            info = analyze(reading.program, Environment(reading.version))
            self.assertEqual(simulate(info, '例', (), ()).result, 8)
            for need in ('提前=代理()', '别=助 提前=别()'):
                self.path.write_text(prefix % (body, need), encoding='utf-8')
                self.assertTrue(read_project(self.path, self.path.parent).diagnostics)

    def test_registering_an_operator_does_not_excuse_a_transform_calling_it(self):
        source = ('助(){omit}\n合(左,右){别=助 return 别()}\n'
                  '展(尾){别=合 值=别(左=1,右=2) return {尾}}\n'
                  '试(尾){return 尾()}\n'
                  '选(){return {块={试=展},别名=[{符号=94,原写法=43,运算=合}]}}\n'
                  'syntax 选(){例(){return 试(){1}}}')
        self.path.write_text(source, encoding='utf-8')
        reading = read_project(self.path, self.path.parent)
        error, = reading.diagnostics
        self.assertEqual(error.code, 'missing_syntax_input')
        self.assertIn('例(){return 试(){1}}', source[reading.pending.start:reading.pending.end])
        for invocation in ('别', '合'):
            candidate = source.replace('值=别(', f'值={invocation}(').replace('别=助 return 别()', 'return 助()')
            self.path.write_text(candidate, encoding='utf-8')
            stopped = read_project(self.path, self.path.parent)
            self.assertEqual(stopped.diagnostics[0].code, 'missing_syntax_input')
            self.assertIsNotNone(stopped.pending)
            for ok in (candidate.replace('例(){return 试(){1}}', ''),
                       candidate.replace('值=' + invocation + '(左=1,右=2)',
                                         'if false {值=' + invocation + '(左=1,右=2)}')):
                self.path.write_text(ok, encoding='utf-8')
                complete = read_project(self.path, self.path.parent)
                self.assertFalse(complete.pending or complete.diagnostics, complete.diagnostics)
        for ok in (source.replace('助(){omit}', '助(){return 3}'),
                   source.replace('值=别(左=1,右=2)', ''),
                   source.replace('值=别(左=1,右=2)', 'if false {omit}'),
                   source.replace('值=别(左=1,右=2)', 'if false {值=别(左=1,右=2)}')):
            self.path.write_text(ok, encoding='utf-8')
            complete = read_project(self.path, self.path.parent)
            self.assertFalse(complete.pending or complete.diagnostics)
            info = analyze(complete.program, Environment(complete.version))
            self.assertEqual(simulate(info, '例', (), ()).result, 1)

    def test_ordinary_operations_and_binding_under_shadowing(self):
        source = ORIGINAL.replace('前段() { return 2 ^ 3 }', '前段(异或,乙) { return 异或 ^ 乙 }')
        source = source.replace('后段() { return 2 ^ 3 }', '后段(甲,乘方) { return 甲 ^ 乘方 }')
        self.path.write_text(source.partition('对照()')[0], encoding='utf-8')
        reading = read_project(self.path, self.path.parent)
        self.assertFalse(reading.diagnostics)
        info = analyze(reading.program, Environment(reading.version))
        self.assertFalse(info.diagnostics)
        for entry, name in (('前段', '异或'), ('后段', '乘方')):
            call = info.definition(entry).body[0].value
            self.assertIs(info.callee(call), info.definition(name))
            self.assertEqual(source[call.keys[0].span.start:call.keys[0].span.end], '^')
            for x, y in product(range(8), repeat=2):
                run = simulate(info, entry, (x, y), ())
                self.assertIsNone(run.error)
                self.assertEqual(run.result, x ^ y if entry == '前段' else x ** y)


if __name__ == '__main__':
    print(json.dumps(observe(Path(sys.argv[1]))[0]))
