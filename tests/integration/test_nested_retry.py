"""The same response stream can describe client calls or individual sends."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

import amoeba_cli
from amoeba_core import simulate


RETRY = Path(__file__).resolve().parents[2] / 'examples/retry'


class NestedRetry(unittest.TestCase):
    def test_only_the_send_bound_depends_on_the_client_implementation(self):
        demo = runpy.run_path(str(RETRY / 'layers.py'))
        model, maximum = demo['model'], demo['maximum']
        client = (RETRY / 'layers.al').read_text()
        before = maximum(model(client))
        outer = maximum(model())
        self.assertEqual((outer['calls'], outer['sends'], outer['status']), (4, None, 'pending'))
        self.assertEqual((before['calls'], before['sends']), (4, 16))
        after = model(client.replace('内层预算=3', '内层预算=1'))
        self.assertEqual(before['evidence'].against(after).status, 'stale')
        self.assertEqual(outer['evidence'].against(model()).status, 'known')
        self.assertEqual(outer['evidence'].simulation, maximum(model())['evidence'].simulation)
        fresh = maximum(after)
        self.assertEqual((fresh['calls'], fresh['sends']), (4, 8))
        self.assertEqual(fresh['evidence'].simulation.remaining, ('T',) * 8)
        with self.assertRaisesRegex(ValueError, '观察边界'):
            maximum(model(client.replace('发送(月份=月份)', '发送(月份=12)')))

    def test_shared_edit_disappears_after_unobserved_decrement(self):
        demo = runpy.run_path(str(RETRY / 'layers.py'))
        graph = demo['model']((RETRY / 'layers.al').read_text())
        allowed, compatible = demo['choices'](graph)
        self.assertEqual(allowed, {0: {1, 2, 3}, 1: {0, 1}, 2: {0}, 3: {0}})
        self.assertEqual(compatible, {1, 2, 3})
        self.assertEqual(demo['common'](allowed, compatible), {0})
        self.assertEqual(demo['common'](allowed, {c - 1 for c in compatible}), set())
        with self.assertRaisesRegex(ValueError, '矛盾'):
            demo['common'](allowed, set())

    def test_every_terminating_prefix_with_budgets_up_to_three(self):
        demo = runpy.run_path(str(RETRY / 'layers.py'))
        graph = demo['model']((RETRY / 'layers.al').read_text())
        for r in range(4):
            for c in range(4):
                cap = (r + 1) * (c + 1)
                prefixes = ['T' * n + last for n in range(cap) for last in 'SD'] + ['T' * cap]
                for prefix in prefixes:
                    run = simulate(graph, '两层', [6, r, c], prefix + 'SD')
                    self.assertIsNone(run.error)
                    self.assertEqual(run.result, {'结果': prefix[-1], '调用次数': 1 + (len(prefix) - 1) // (c + 1)})
                    self.assertEqual(''.join(e.response for e in run.events), prefix)
                    self.assertEqual(run.remaining, ('S', 'D'))

    def simulate(self, source, entry, args, operation, consumed):
        with tempfile.TemporaryDirectory(dir='/var/tmp') as root:
            scenario = Path(root) / '输入.json'
            scenario.write_text(json.dumps({'args': args, 'responses': list(consumed) + ['D']}))
            argv = ['amoeba', '--json', 'simulate', str(RETRY / source), '--entry', entry,
                    '--timeout-field', '超时', '--scenario', str(scenario)]
            with patch('sys.argv', argv), redirect_stdout(StringIO()) as out:
                self.assertEqual(amoeba_cli.main(), 0, out.getvalue())
        run = json.loads(out.getvalue())
        self.assertEqual(run['completed'], len(consumed))
        self.assertEqual([(e['operation'], e['args'], e['response']) for e in run['events']],
                         [(operation, [6], response) for response in consumed])
        self.assertEqual(run['remaining'], ['D'])
        return run['result']

    def test_timeouts_exhaust_both_budgets(self):
        for outer, inner, calls, sends in ((3, 3, 4, 16), (1, 3, 2, 8), (1, 0, 2, 2)):
            with self.subTest(outer=outer, inner=inner):
                result = self.simulate('layers.al', '两层', [6, outer, inner], '发送', 'T' * sends)
                self.assertEqual(result, {'结果': 'T', '调用次数': calls})

    def test_second_send_can_still_belong_to_first_client_call(self):
        for inner, calls in ((0, 2), (3, 1)):
            with self.subTest(inner=inner):
                result = self.simulate('layers.al', '两层', [6, 3, inner], '发送', 'TS')
                self.assertEqual(result, {'结果': 'S', '调用次数': calls})

    def test_client_responses_only_count_client_calls(self):
        self.assertEqual(self.simulate('outer.al', '只看外层', [6, 3], '客户端查询', 'TS'), 'S')
