"""The external sample is fixed data. Only the Amoeba models run in these tests."""

from hashlib import sha256
import json
from pathlib import Path
import unittest

from amoeba_core import simulate
from amoeba_session import capture


FEES = Path(__file__).resolve().parents[2] / 'examples/fees'


class Settlement(unittest.TestCase):
    def test_recorded_candidates_against_prior_predictions(self):
        source = (FEES / 'original/fees.awk').read_bytes()
        data = json.loads((FEES / 'awk-observations.json').read_bytes())
        proposals = json.loads((FEES / 'notes.json').read_bytes())['predictions']
        variants = data['variants']
        self.assertEqual(set(variants), {'>= next', '>= exit', '> next', '> exit'})
        self.assertEqual(data['inputs'], ['99\n', '101\n', '100\n', '101\n99\n'])
        self.assertEqual(data['inputs'], [p['input'] for p in proposals])
        for name, log in variants.items():
            op, jump = name.encode().split()
            raw = source.replace(b'>=', op).replace(b'next', jump)
            self.assertEqual(sha256(raw).hexdigest(), log['source_sha256'])
            self.assertEqual(log['exit_codes'], [0] * 4)
            self.assertEqual(log['stdout'], [f"{p['answers'][name]}\n" for p in proposals])
        actual = variants['>= next']['stdout']
        self.assertEqual(actual, ['8\n', '0\n', '0\n', '8\n'])
        survivors = set(variants)
        for i, count in enumerate([4, 4, 2, 1]):
            survivors = {v for v in survivors if variants[v]['stdout'][i] == actual[i]}
            self.assertEqual(len(survivors), count)
        self.assertEqual(survivors, {'>= next'})

    def evaluate(self, snapshot, entry, *args):
        run = simulate(snapshot.analysis(entry), entry, args, [])
        self.assertIsNone(run.error)
        self.assertEqual(run.events, ())
        return run.result

    def test_reachable_pending_amounts_and_settled_differences(self):
        model = capture(FEES / 'settlement.al')
        source = model.read(model.source)

        def settle(*amounts):
            rows = ','.join(f'{{金额={x}}}' for x in amounts)
            entry = f'\n本批(){{return 核对(订单=[{rows}])}}'
            return self.evaluate(model.with_source(source + entry.encode()), '本批')

        # [] reaches 0. [99] reaches 8. Every successor must have a checked row.
        prefixes = {0: (), 8: (99,)}
        reached = {0}
        for pending, prefix in prefixes.items():
            before = settle(*prefix)
            for amount, fee in ((99, 8), (100, 0), (101, 0)):
                step = self.evaluate(model, '延迟一步', pending, amount)
                self.assertEqual(step, {'记入': pending, '后继': fee})
                reached.add(step['后继'])
                self.assertEqual(step['记入'] + step['后继'] - pending, fee)
                after = settle(*prefix, amount)
                for algorithm in ('逐笔', '先计后减', '延迟入账'):
                    self.assertEqual(after[algorithm] - before[algorithm], fee)
        self.assertEqual(reached, set(prefixes))

    def test_empty_singleton_and_two_failures_of_splitting(self):
        empty, hundred, stopped, combined = self.evaluate(capture(FEES / 'settlement.al'), '入口')
        self.assertEqual(set(empty.values()), {0})
        self.assertEqual((hundred['逐笔'], hundred['漏等号']), (0, 8))
        for batch, expected in [(stopped, 8), (combined, 16)]:
            for algorithm in ('逐笔', '先计后减', '延迟入账'):
                self.assertEqual(batch[algorithm], expected)
        self.assertEqual(stopped['提前结束'], 0)  # [100, 99]
        self.assertEqual(combined['整批凑单'], 0)  # [60, 60]
