"""Rule selection is static. Only a separately requested simulation runs the business code."""

import json
import subprocess
import sys
import unittest
from dataclasses import replace
from itertools import permutations
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import amoeba_cli
from amoeba_cli import read_project
from amoeba_core import analyze, inquire, simulate
from amoeba_core.flow import program_flow
from amoeba_core.structure import Query, prove
from amoeba_core.verify_structure import verify
from amoeba_recheck import Rechecks
from amoeba_sdk import Environment

EXAMPLE = Path(__file__).resolve().parents[2] / 'examples/language/rules.al'


class LanguageProject(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.main = self.root / 'main.al'
        self.lib = self.root / '库.al'

    def bound(self):
        reading = read_project(self.main, self.root)
        self.assertFalse(reading.diagnostics or reading.pending, reading.diagnostics)
        info = analyze(reading.program, Environment(reading.version))
        self.assertFalse(info.diagnostics, info.diagnostics)
        return info

    def test_reopen_example_and_report_actual_origin(self):
        reading = read_project(EXAMPLE, EXAMPLE.parent)
        self.assertFalse(reading.diagnostics, reading.diagnostics)
        info = analyze(reading.program, Environment(reading.version))
        run = simulate(info, '对照', (), 'TS')
        self.assertEqual(run.result, [4, 2, 4, 0, 1, 0])
        self.assertEqual(run.remaining, ('T', 'S'))
        report = json.loads(subprocess.check_output([
            sys.executable, '-B', '-m', 'amoeba_cli', 'read', EXAMPLE, '--root', EXAMPLE.parent, '--json',
        ], timeout=15))
        self.assertEqual(report['version'], reading.version)
        heads = [s for s in report['steps'] if s['kind'] == 'enter']
        self.assertEqual([h['environment'] for h in heads], [False, False, True])
        self.assertEqual({Path(d['source']).name for d in heads[1]['definitions']},
                         {'arithmetic.al', 'extension.al'})

    def test_competing_imports_never_select_by_order(self):
        self.lib.write_text('加(符号){return {别名=[{符号,原写法=43,开放=true}]}}')
        for name, op in [('甲', 45), ('乙', 62)]:
            (self.root / f'{name}.al').write_text(f'改(符号){{return {{别名=[{{符号,原写法={op},覆盖=true}}]}}}}')
        imports = ['from ./库.al import 加', 'import ./甲.al as 甲', 'import ./乙.al as 乙']
        head = 'syntax 加(符号="⊕"), 甲.改(符号="⊕"), 乙.改(符号="⊕") {'
        messages = set()
        for order in permutations(imports):
            self.main.write_text('\n'.join((*order, head, '未读 § }')))
            read = read_project(self.main, self.root)
            error, = read.diagnostics
            self.assertEqual(error.code, 'ambiguous_syntax')
            self.assertEqual(read.text[read.pending.start:], '\n未读 § }')
            for file in ('库.al', '甲.al', '乙.al'):
                self.assertIn(file, error.message)
            messages.add(error.message)
        self.assertEqual(len(messages), 1)

    def test_conflict_in_rule_helper_identifies_both_imports_without_loading_them(self):
        self.main.write_text('import ./库.al as 库\nsyntax 库.r(){ @')
        for left, right in (('甲', '乙'), ('乙', '甲')):
            self.lib.write_text(f'from ./{left}.al import h\nfrom ./{right}.al import h\nr(){{return h()}}')
            reading = read_project(self.main, self.root)
            error, = reading.diagnostics
            self.assertEqual(error.code, 'ambiguous_syntax')
            for site in ('库.al:0', '库.al:21', './甲.al', './乙.al'):
                self.assertIn(site, error.message)
            self.assertEqual(reading.text[reading.pending.start:], ' @')

    def test_imported_rule_uses_one_image_without_starting_the_library(self):
        self.lib.write_text('effect 读()\n初值=读()\n反向(){return {条件=[true,false]}}')
        self.main.write_text('import ./库.al as 甲\nimport ./库.al as 乙\n'
                             'language 甲.反向(){答(){if false{return 1} return 0}}')
        with patch('amoeba_cli._read_file', wraps=amoeba_cli._read_file) as read:
            info = self.bound()
        self.assertCountEqual([call.args[0] for call in read.call_args_list], [self.main, self.lib])
        result = simulate(info, '答', (), 'SD')
        self.assertEqual((result.result, result.remaining), (1, ('D',)))
        self.assertEqual([e.name for e in result.events], ['读'])
        self.lib.write_text('private 反向(){return {条件=[true,false]}}')
        self.assertEqual(read_project(self.main, self.root).diagnostics[0].code, 'private_name')
        self.lib.write_text('effect 读()\n初值=读()\n反向(){return 初值}')
        with patch('amoeba_language.simulate', side_effect=AssertionError):
            self.assertTrue(read_project(self.main, self.root).diagnostics)

    def test_assignment_shadows_an_imported_function_but_writes_an_imported_variable(self):
        rule = 'from ./库.al import h\nr(){h=true return {缩进=h}}\n'
        (self.root / '中间.al').write_text(rule)
        for prefix in (rule, 'from ./中间.al import r\n'):
            self.main.write_text(prefix + 'syntax r(){答():\n return 7 }\n调用(){return r()}')
            for declaration in ('v=true\nh(){return v}', 'effect h()', 'h:=布尔'):
                self.lib.write_text(declaration)
                info = self.bound()
                self.assertEqual(simulate(info, '答', (), ()).result, 7)
                self.assertEqual(simulate(info, '调用', (), ()).result, {'缩进': True})
            self.lib.write_text('h=0')
            with patch('amoeba_language.simulate', side_effect=AssertionError):
                rejected = read_project(self.main, self.root)
            self.assertEqual(rejected.diagnostics[0].code, 'missing_syntax_input')

    def test_later_import_only_changes_the_ordinary_runtime_binding(self):
        self.lib.write_text('h=0')
        self.main.write_text('r(){h=true return {缩进=h}}\nsyntax r(){答():\n return 7 }\n'
                             'from ./库.al import h\n')
        info = self.bound()
        self.assertEqual(simulate(info, '答', (), ()).result, 7)
        run = simulate(info, 'r', (), ())
        self.assertEqual([access.kind for access in run.accesses], ['initialize', 'write', 'read'])

    def test_new_semantics_cannot_validate_an_old_certificate_or_its_own_claim(self):
        self.main.write_text('from ./库.al import 判法\nlanguage 判法(){\n'
                             '通过(){if false{return true} return false}\n}')
        reuse = Rechecks(verify=True)

        def inspect(condition):
            self.lib.write_text('判法(){return {条件=[' + condition + ']}}')
            info = self.bound()
            answer = reuse.compute('claim', (info, '通过'), lambda: inquire(info, '通过', args=()))
            flow = program_flow(info, ('通过',))
            query = Query(flow.control, flow.version, 'control', '通过', 'order')
            return answer, query

        original, first = inspect('false,true')
        certificate = prove(first)
        self.assertTrue(verify(first, certificate))
        self.assertIs(original.simulation.result, False)
        changed, second = inspect('true,false')
        self.assertIs(changed.simulation.result, True)
        self.assertEqual(original.against(changed).status, 'stale')
        self.assertFalse(verify(second, certificate))
        fresh = prove(second)
        self.assertTrue(verify(second, fresh))
        self.assertFalse(verify(second, replace(fresh, order=())))
        self.assertEqual(inspect('false,true'), (original, first))
        self.assertEqual((reuse.recomputed, reuse.hits, reuse.verified), (2, 1, 1))

    def test_syntax_changes_reading_but_not_the_enclosing_if_rule(self):
        self.main.write_text('反(){return {条件=[true,false]}}\n'
                             '加(符号){return {别名=[{符号,原写法=43}]}}\n'
                             'language 反(){ syntax 加(符号="⊕"){\n'
                             '内(){if false{return 3 ⊕ 1} return 0}}}\n'
                             '外(){if false{return 1} return 0}\n'
                             '对照(){return [内(),外()]}')
        self.assertEqual(simulate(self.bound(), '对照', (), ()).result, [4, 0])

    def test_local_function_name_and_writable_file_binding_are_different(self):
        self.lib.write_text('原价(){return 8}\n计费=原价\n结算(){return 计费()}')
        self.main.write_text('import ./库.al as 库\n免费(){return 0}\n'
                             '本地(){计费=免费 return [计费(),库.结算()]}\n'
                             '改库(){旧=库.计费 库.计费=免费 return [库.计费(),库.结算(),旧()]}')
        info = self.bound()
        self.assertEqual(simulate(info, '本地', (), ()).result, [0, 8])
        self.assertEqual(simulate(info, '改库', (), ()).result, [0, 0, 8])
