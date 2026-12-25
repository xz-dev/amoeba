"""Explicit holes are structural facts, not syntax failures or computed values."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import amoeba_cli
from amoeba_core import analyze, simulate
from amoeba_frontend import parse
from amoeba_sdk import Environment


class ExplicitHoles(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir='/var/tmp')))
        self.source = self.root / '报表.al'
        self.helper = self.root / '订单.al'
        self.source.write_text('from ./订单.al import 汇总\n日报(月份){return 汇总(月份=月份)}\n月报(){return 1}')
        self.helper.write_text('汇总(月份) {\n    sorry\n}')
        self.scenario = self.root / '输入.json'
        self.scenario.write_text('{"args":[6],"responses":["S","T"]}')

    def invoke(self, action, *flags, entry='日报', status=0, machine=True):
        args = ['amoeba', action, str(self.source), '--entry', entry, '--external', '读取', *flags]
        if action == 'simulate':
            args += ['--scenario', str(self.scenario)]
        if machine:
            args.append('--json')
        with patch('sys.argv', args), redirect_stdout(StringIO()) as out:
            self.assertEqual(amoeba_cli.main(), status, out.getvalue())
        return json.loads(out.getvalue()) if machine else out.getvalue()

    def test_omit_is_not_an_external_call_or_a_reserved_name(self):
        self.source.write_text('日报(omit){订单=读取(月份=omit) return 汇总(订单=订单)}\n汇总(订单){omit}')
        check = self.invoke('check')
        self.assertEqual(check['status'], 'incomplete')
        self.assertEqual(check['holes'][0]['spelling'], 'omit')
        self.assertIn('omit', self.invoke('check', machine=False))
        result = self.invoke('simulate', status=1)
        self.assertEqual(result['pending']['spelling'], 'omit')
        self.assertEqual(result['completed'], 1)
        self.assertEqual(result['remaining'], ['T'])
        self.assertIsNone(result['result'])
        text = self.invoke('simulate', status=1, machine=False)
        self.assertIn('omit', text)
        self.assertNotIn('sorry', text)
        self.source.write_text('日报(omit){omti}')
        self.assertEqual(self.invoke('check', status=1)['diagnostics'][0]['code'], 'syntax_error')

    def test_structure_ok_but_implementation_incomplete(self):
        report = self.invoke('check')
        self.assertEqual(report['diagnostics'], [])
        self.assertEqual(report['status'], 'incomplete')
        hole, = report['holes']
        self.assertEqual((hole['function'], hole['source'], hole['line'], hole['column']),
                         ('汇总', str(self.helper), 2, 5))
        text = self.invoke('check', machine=False)
        for expected in ('结构检查通过', '实现未完成', '汇总', '订单.al:2:5', 'sorry'):
            self.assertIn(expected, text)
        self.assertNotIn('holes', self.invoke('check', entry='月报'))
        self.assertEqual(self.invoke('check', '--scope', 'all', entry='月报')['status'], 'incomplete')

    def test_stops_only_at_the_executed_hole(self):
        self.helper.write_text('汇总(月份){首次=读取() if 月份>5 { sorry } return 读取()}')
        report = self.invoke('simulate', status=1)
        self.assertEqual(report['status'], 'pending')
        self.assertIsNone(report['result'])
        self.assertEqual(report['diagnostics'], [])
        self.assertEqual(report['completed'], 1)
        self.assertEqual(report['remaining'], ['T'])
        self.assertEqual(report['pending']['function'], '汇总')
        self.assertEqual(report['pending']['source'], str(self.helper))
        self.assertEqual(report['pending']['code'], 'explicit_hole')
        text = self.invoke('simulate', status=1, machine=False)
        self.assertIn('未决', text)
        self.assertIn('sorry', text)
        self.assertNotIn('模拟失败', text)
        self.scenario.write_text('{"args":[5],"responses":["S","T"]}')
        report = self.invoke('simulate')
        self.assertEqual((report['result'], report['completed']), ('T', 2))
        self.assertNotIn('pending', report)

    def test_simulation_ignores_damaged_sibling_but_not_required_hole(self):
        self.source.write_text('日报(需要汇总){if 需要汇总 {return 汇总()} return 0}\n'
                               '汇总(){sorry}\n月报(){§}')
        self.assertEqual(self.invoke('check')['status'], 'incomplete')
        self.assertEqual(self.invoke('check', '--scope', 'all', status=1)['status'], 'error')
        self.scenario.write_text('{"args":[false],"responses":[]}')
        self.assertEqual(self.invoke('simulate')['result'], 0)
        self.scenario.write_text('{"args":[true],"responses":[]}')
        self.assertEqual(self.invoke('simulate', status=1)['status'], 'pending')

    def test_sorry_parameter_in_other_definition_does_not_block_entry(self):
        self.source.write_text('日报(){return 汇总()}\n汇总(){sorry}\n月报(sorry){return 1}')
        report = self.invoke('check')
        self.assertEqual(report['status'], 'incomplete')
        self.assertEqual([d['name'] for d in report['checked']], ['日报', '汇总'])
        self.assertEqual([h['function'] for h in report['holes']], ['汇总'])
        self.assertEqual(self.invoke('simulate', entry='月报')['result'], 1)

    def test_sorry_only_marks_a_standalone_statement(self):
        self.source.write_text('from ./订单.al import sorry\n日报(sorry值){return sorry(sorry=sorry值)}')
        self.helper.write_text('sorry(sorry){sorry=sorry+1 return sorry}')
        self.assertNotIn('holes', self.invoke('check', '--scope', 'all'))
        self.assertEqual(self.invoke('simulate')['result'], 7)
        self.helper.write_text('sorry(sorry){sorrry}')
        report = self.invoke('check', status=1)
        self.assertEqual(report['diagnostics'][0]['code'], 'syntax_error')
        self.assertNotIn('holes', report)

    def test_typo_does_not_turn_into_a_hole(self):
        self.helper.write_text('汇总(月份){return 拼错(月份=月份)}')
        report = self.invoke('check', status=1)
        self.assertEqual(report['diagnostics'][0]['code'], 'unresolved_call')
        self.assertNotIn('holes', report)

    def test_real_error_is_not_hidden_by_a_hole(self):
        self.source.write_text('日报(){if true {sorry} return 拼错()}')
        report = self.invoke('check', status=1)
        self.assertEqual(report['status'], 'error')
        self.assertEqual(report['diagnostics'][0]['code'], 'unresolved_call')
        self.assertEqual(report['holes'][0]['function'], '日报')

    def test_monthly_dependencies_remain_visible_without_a_summary(self):
        reports = Path(__file__).resolve().parents[2] / 'examples/reports'
        self.source = reports / 'monthly_pending.al'
        self.scenario = reports / 'four_successes.json'
        flags = ('--external', '查订单')
        check = self.invoke('check', *flags, entry='月报')
        edges = {(c['caller'], c['name']): c['target'] for c in check['call_sites']}
        self.assertTrue(edges['装配', '订单客户端']['source'].endswith('module_wiring.al'))
        self.assertIn(('装配', '月报模块'), edges)
        self.assertIn(('生成', '汇总'), edges)
        self.assertIsNone(edges['生成', '客户端.查询'])
        self.assertEqual(check['holes'][0]['effects'], 'unknown')
        assembled = self.invoke('simulate', *flags, entry='只装配')
        self.assertEqual((assembled['result'], assembled['events']), (0, []))
        monthly = self.invoke('simulate', *flags, entry='月报', status=1)
        self.assertEqual(monthly['pending']['arguments'], {'订单': 'S'})
        self.assertEqual(monthly['events'][0]['args'], [1, 5, 1])
        self.assertEqual(monthly['remaining'], ['S'] * 3)
        text = self.invoke('simulate', *flags, entry='月报', status=1, machine=False)
        self.assertIn('生成 等待 汇总(订单=success)', text)

    def test_mutable_arguments_are_not_misreported_as_initial_values(self):
        self.source.write_text('日报(n){return g(记录={数=n})} g(记录){记录.数=7 sorry}')
        pending = self.invoke('simulate', status=1)['pending']
        self.assertEqual(pending['unobserved'], ['记录'])
        self.assertEqual(pending['arguments'], {})

    def test_pending_names_the_innermost_call_and_bound_inputs(self):
        self.source.write_text('f(x){return outer(n=x)+1}\nouter(n){return g(y=n+1,x=n)}\ng(x,y){sorry}')
        self.scenario.write_text('{"args":[3],"responses":[]}')
        checked = self.invoke('check', entry='f')
        self.assertEqual(checked['holes'][0]['effects'], 'unknown')
        self.assertEqual([(c['caller'], c['name']) for c in checked['call_sites']],
                         [('f', 'outer'), ('outer', 'g')])
        pending = self.invoke('simulate', status=1, entry='f')['pending']
        self.assertEqual((pending['caller'], pending['function']), ('outer', 'g'))
        self.assertEqual(pending['arguments'], {'x': 3, 'y': 4})
        self.assertEqual((pending['call']['line'], pending['line']), (2, 3))
        text = self.invoke('simulate', status=1, entry='f', machine=False)
        self.assertIn('outer', text)
        self.assertIn('g(x=3, y=4)', text)

    def test_hole_cannot_be_used_as_a_result_or_proof_of_purity(self):
        program, errors = parse('f(x){return g(x=x)+1} g(x){sorry}', 'math.al')
        self.assertEqual(errors, ())
        info = analyze(program, Environment('v'))
        self.assertEqual(info.diagnostics, ())
        self.assertEqual(info.calls[0].target, info.definition('g'))
        run = simulate(info, 'f', [3], [])
        self.assertIsNone(run.error)
        self.assertIsNone(run.result)
        self.assertEqual(run.pending.code, 'explicit_hole')
        self.assertEqual(run.pending.span, info.holes[0].span)
