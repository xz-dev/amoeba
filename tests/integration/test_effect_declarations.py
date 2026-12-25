"""Source-declared effects consume simulated responses; omitted bodies do not."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import amoeba_cli


DECLARATION = 'effect 查询订单(月份)\n'
REPORT = '汇总(订单){omit}\n月报(月份){订单=查询订单(月份=月份) return 汇总(订单=订单)}'


class EffectDeclarations(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir='/var/tmp')))
        self.source = root / '月报.al'
        self.scenario = root / '输入.json'
        self.scenario.write_text('{"args":[6],"responses":["S","D"]}')

    def invoke(self, action, *flags, status=0):
        args = ['amoeba', action, str(self.source), '--entry', '月报', '--json', *flags]
        if action == 'simulate':
            args += ['--scenario', str(self.scenario)]
        with patch('sys.argv', args), redirect_stdout(StringIO()) as out:
            self.assertEqual(amoeba_cli.main(), status, out.getvalue())
        return json.loads(out.getvalue())

    def assert_declared_query(self):
        for flags in ((), ('--scope', 'all')):
            with self.subTest(flags=flags):
                check = self.invoke('check', *flags)
                self.assertEqual(check['status'], 'incomplete')
                self.assertEqual(check['diagnostics'], [])
                effect, = check['possible_effects']
                self.assertEqual(effect['signature'], 'declared')
                self.assertEqual(effect['keys'], ['月份'])
        run = self.invoke('simulate', status=1)
        self.assertEqual(run['status'], 'pending')
        self.assertEqual(run['pending']['function'], '汇总')
        self.assertEqual(run['pending']['arguments'], {'订单': 'S'})
        event, = run['events']
        self.assertEqual((event['args'], event['response']), ([6], 'S'))
        self.assertEqual(run['remaining'], ['D'])

    def test_local_effect_before_omitted_summary(self):
        self.source.write_text(DECLARATION + REPORT)
        self.assert_declared_query()

    def test_imported_effect_before_omitted_summary(self):
        self.source.with_name('服务.al').write_text(DECLARATION)
        for statement, query in (('from ./服务.al import 查询订单', '查询订单'),
                                 ('import ./服务.al as 客户端', '客户端.查询订单')):
            with self.subTest(statement=statement):
                self.source.write_text(statement + '\n' + REPORT.replace('查询订单', query))
                self.assert_declared_query()

    def test_selected_effect_conflicts_with_an_import_in_its_own_file(self):
        self.source.write_text('import ./api.al as api\n月报(月份){return api.q()}')
        self.source.with_name('api.al').write_text('from ./other.al import q\neffect q()')
        self.source.with_name('other.al').write_text('q(){omit}')
        for action, flags in [('check', ()), ('check', ('--scope', 'all')), ('simulate', ())]:
            with self.subTest(action=action, flags=flags):
                report = self.invoke(action, *flags, status=1)
                error = report['diagnostics'][0]
                self.assertEqual((error['code'], Path(error['source']).name),
                                 ('duplicate_definition', 'api.al'))
                if action == 'simulate':
                    self.assertEqual((report['events'], report['completed']), ([], 0))
                elif not flags:
                    self.assertNotIn(str(self.source.with_name('other.al')), report['sources'])

    def test_omitted_query_consumes_no_response(self):
        self.source.write_text('查询订单(月份){omit}\n' + REPORT)
        self.assertEqual(self.invoke('check')['possible_effects'], [])
        run = self.invoke('simulate', status=1)
        self.assertEqual(run['status'], 'pending')
        self.assertEqual(run['pending']['function'], '查询订单')
        self.assertEqual(run['events'], [])
        self.assertEqual(run['remaining'], ['S', 'D'])

    def test_unknown_argument_rejected_before_simulation(self):
        self.source.write_text(DECLARATION + REPORT.replace('月份=月份', '天数=月份'))
        for action in ('check', 'simulate'):
            with self.subTest(action=action):
                report = self.invoke(action, status=1)
                self.assertIn('unknown_argument', [d['code'] for d in report['diagnostics']])
                if action == 'simulate':
                    self.assertEqual(report['events'], [])
