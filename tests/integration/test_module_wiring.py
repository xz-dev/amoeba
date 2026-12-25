from pathlib import Path
import unittest

from amoeba_core import analyze, simulate
from amoeba_frontend import parse
from amoeba_sdk import Environment


EXAMPLE = Path(__file__).resolve().parents[2] / 'examples/reports/module_wiring.al'
LIVE, HISTORY = 1, 2


class ModuleWiring(unittest.TestCase):
    def check_run(self, entry, count, requests):
        program, errors = parse(EXAMPLE.read_text(encoding='utf-8'), str(EXAMPLE))
        self.assertEqual(errors, ())
        analysis = analyze(program, Environment('A', frozenset({'查订单'})))
        self.assertEqual(analysis.diagnostics, ())
        run = simulate(analysis, entry, [], ['S'] * len(requests) + ['D'])
        self.assertIsNone(run.error)
        self.assertEqual([(e.name, e.args) for e in run.events],
                         [('查订单', args) for args in requests])
        self.assertEqual(run.remaining, ('D',))
        self.assertEqual(run.result, count)

    def test_assembly_makes_no_requests(self):
        self.check_run('只装配', 0, [])

    def test_daily_and_monthly_share_one_client_counter(self):
        self.check_run('共享查询', 2, [(LIVE, 6, 1), (LIVE, 5, 2)])

    def test_switching_monthly_preserves_daily_report_and_live_client(self):
        self.check_run('月报换源', 2, [
            (LIVE, 6, 1), (LIVE, 5, 2),
            (HISTORY, 5, 1), (LIVE, 6, 3),
        ])

    def test_two_clients_for_the_same_source_have_independent_counters(self):
        self.check_run('同源独立', 1, [(LIVE, 6, 1), (LIVE, 6, 1), (LIVE, 6, 2)])
