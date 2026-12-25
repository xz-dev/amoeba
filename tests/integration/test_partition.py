import json
import subprocess
import sys
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / 'examples/graph/partition.py'


class Partition(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(subprocess.check_output([sys.executable, '-B', str(SCRIPT)]))
        cls.histories = cls.report['histories']
        cls.messages = cls.report['messages']

    def test_same_start_all_nonempty_histories(self):
        self.assertEqual(self.report['sha256'], '82ce29aa8d48767c4bfc1d7121705e6c14b000d0901c1d32c049e6596529239d')
        for name, depth, rows, groups in [
            ('延后', '2', 4 + 16, [['推进'], ['查看']]),
            ('延后', '3', 4 + 16 + 64, [['推进', '查看']]),
            ('纯共写', '3', 84, [['甲'], ['乙']]),
            ('共用计数', '3', 84, [['甲'], ['乙']]),
            ('消费计数', '3', 6 + 36 + 216, [['甲', '乙', '读取']]),
        ]:
            with self.subTest(name=name, depth=depth):
                result = self.histories[name]['depths'][depth]
                self.assertEqual((result['status'], result['rows']), ('complete', rows))
                self.assertCountEqual(map(set, result['groups']), map(set, groups))
                if len(groups) == 2:
                    self.assertFalse(result['witnesses'])

    def test_shortest_deletion(self):
        witness, = self.histories['延后']['depths']['3']['witnesses']
        self.assertEqual((witness['source'], witness['target']), ('推进', '查看'))
        self.assertEqual([m for m, _ in witness['word']], ['推进', '推进', '查看'])
        self.assertIn(witness['shorter'], [witness['word'][1:], witness['word'][::2]])
        value = witness['word'][-1][1]
        self.assertIn(value, (1, 2))
        self.assertCountEqual([witness['before'], witness['after']], [value + 1, value])

    def test_ownership_risk_even_without_reader(self):
        self.assertEqual(self.histories['纯共写']['reads'], {'甲': [], '乙': []})
        self.assertEqual(self.histories['共用计数']['reads'], {'甲': ['计数'], '乙': ['计数']})
        for name in ('纯共写', '共用计数', '消费计数'):
            card = self.histories[name]
            self.assertCountEqual(card['shared_writers']['计数'], ['甲', '乙'])
            self.assertIn('共写', card['state_risk'])
        witnesses = self.histories['消费计数']['depths']['3']['witnesses']
        self.assertCountEqual([w['source'] for w in witnesses], ['甲', '乙'])
        for w in witnesses:
            self.assertEqual((w['target'], len(w['word']), w['shorter']), ('读取', 2, w['word'][1:]))
            self.assertCountEqual([w['before'], w['after']], [1, 0])

    def test_missing_id_is_not_zero(self):
        queues = self.messages['queues']
        self.assertEqual(queues['联合']['rows'], [[0, 0], [1, 1], [1, 0]])
        for user, labels, bits in [('当前核', 2, 1), ('默认零', 2, 1), ('联合', 3, 2)]:
            self.assertEqual((queues[user]['bits'], queues[user]['count']), (0, 1))
            self.assertEqual(queues[user]['label_bits'], bits)
            self.assertEqual((queues[user]['labels'], queues[user]['replayed']), (labels, 3))

    def test_four_axes_change_reader(self):
        four = self.messages['four']
        ab = [[0, 1], [2, 3]]
        ac = [[0, 2], [1, 3]]
        ad = [[0, 3], [1, 2]]
        for user, bits, labels, trees in [('F', 4, 3, [ab]), ('G', 4, 3, [ac]),
                                         ('联合', 8, 9, [ab, ac, ad]), ('F加审计', 6, 6, [ab])]:
            row = four[user]
            self.assertEqual((row['bits'], row['count'], row['replayed']), (bits, len(trees), 81 * len(trees)))
            self.assertCountEqual([[c['axes'] for c in cuts] for cuts in row['trees']], trees)
            for cuts in row['trees']:
                self.assertEqual([c['labels'] for c in cuts], [labels, labels])
                self.assertEqual(sum(c['bits'] for c in cuts), bits)

    def test_limits_stay_pending(self):
        denied = self.histories['limits']['no_delete']
        self.assertEqual((denied['status'], denied['gaps'], denied['checked']), ('pending', ['permission'], 0))
        for result, gap in ((self.histories, 'permission'), (self.messages, 'unobservable')):
            for reason in ('missing', 'denied', 'budget'):
                case = result['limits'][reason]
                self.assertEqual(case['status'], 'pending')
                self.assertEqual(case['gaps'], [gap if reason == 'denied' else reason])
