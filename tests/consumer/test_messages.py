import json
import unittest
from itertools import product

from amoeba_core.messages import factor, replay


class MessageTests(unittest.TestCase):
    def test_queue_consumers(self):
        domains = ((0, 1, -1), (1, 0))
        table = {(tag, cpu): (tag, tag) if tag >= 0 else (cpu, 0)
                 for tag, cpu in product(*domains)}
        for consumer, codes in ((0, [0, 1, 2]), (1, [0, 1, 0]), (None, [0, 1, 2])):
            answers = {key: pair if consumer is None else pair[consumer]
                       for key, pair in table.items()}
            report = factor(domains, answers, observable=True, budget=24)
            self.assertEqual((report['bits'], report['count'], report['spent']), (0, 1, 24))
            self.assertEqual(report['cuts'][0]['codes'], codes)
            for key, answer in answers.items():
                self.assertEqual(replay(report, key), answer)

    def test_combining_consumers_distinguishes_absent_tag(self):
        domains = ((0, 1, -1), (1,))
        for values, labels, bits in (([0, 1, 1], 2, 1), ([0, 1, 0], 2, 1),
                                     ([(0, 0), (1, 1), (1, 0)], 3, 2)):
            table = dict(zip(product(*domains), values))
            cut = factor(domains, table, observable=True, budget=12)['cuts'][0]
            self.assertEqual((cut['axes'], cut['labels'], cut['bits']), ([0], labels, bits))

    def test_all_tied_trees_from_json(self):
        domains = ((0, 1),) * 4
        table = {key: sum(key) % 2 for key in product(*domains)}
        report = json.loads(json.dumps(factor(domains, table, observable=True, budget=640)))
        self.assertEqual((report['bits'], report['count'], len(report['cuts'])), (2, 15, 14))
        self.assertEqual(len(report['nodes'][-1]['choices']), 7)
        for rank in range(15):
            for key, value in table.items():
                self.assertEqual(replay(report, key, rank), value)
        for rank in (-1, 15, True):
            with self.assertRaises(ValueError):
                replay(report, (0,) * 4, rank)

    def test_only_cheapest_split_survives(self):
        domains = ((0, 1),) * 3
        table = {key: key[0] for key in product(*domains)}
        report = factor(domains, table, observable=True, budget=104)
        self.assertEqual((report['bits'], report['count']), (0, 1))
        for key, value in table.items():
            self.assertEqual(replay(report, key), value)

    def test_type_sensitive_answers(self):
        domains = ((0, 1, 2, 3), (0,))
        table = dict(zip(product(*domains), (1, True, (1,), (True,))))
        report = factor(domains, table, observable=True, budget=16)
        self.assertEqual(report['cuts'][0]['labels'], 4)
        for key, answer in table.items():
            self.assertEqual(repr(replay(report, key)), repr(answer))

    def test_pending_without_disclosure(self):
        domains = ((0, 1), (0,))
        for table, observable, budget, gap in (
            ({(0, 0): 9}, True, 8, 'missing'),
            ({(0, 0): 9, (1, 0): None}, True, 8, 'unknown'),
            (object(), False, 8, 'unobservable'), (object(), 1, 8, 'unobservable'),
            ({(0, 0): 9, (1, 0): 9}, True, 7, 'budget'),
        ):
            report = factor(domains, table, observable=observable, budget=budget)
            self.assertEqual((report['status'], report['gaps']), ('pending', [gap]))
            self.assertFalse({'bits', 'count', 'cuts', 'nodes', 'answers'} & report.keys())
            with self.assertRaises(ValueError):
                replay(report, (0, 0))
        report = factor((tuple(range(100)),) * 8, {}, observable=True, budget=1000)
        self.assertEqual((report['gaps'], report['spent']), (['budget'], 0))

    def test_invalid_domains_rows_and_answers(self):
        domains = ((0,), (0,))
        for invalid in (((0,),), ((0,),) * 9, ((), (0,)), ((0, 0), (0,)), ((True,), (0,))):
            with self.assertRaises(ValueError):
                factor(invalid, {}, observable=True, budget=100)
        for table in ({(False, 0): 0}, {(0, 1): 0}, {(0,): 0}, {(0, 0): ()},
                      {(0, 0): (1, None)}, {(0, 0): 1.0}, []):
            with self.assertRaises(ValueError):
                factor(domains, table, observable=True, budget=100)
        for budget in (True, -1, 1.0):
            with self.assertRaises(ValueError):
                factor(domains, {}, observable=True, budget=budget)
