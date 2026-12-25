"""Finite histories only: no threads, failure probabilities or service guarantees."""

import unittest
from itertools import permutations, product
from pathlib import Path

from amoeba_core import simulate
from amoeba_sdk import Graph, Span, Vertex
from amoeba_session import capture

ROOT = Path(__file__).resolve().parents[2]
CALLS = (0, 1, 2)
KEYS = (0, 0, 1)


def serial_explanation(order, replies, final):
    before = [(i, j) for i, j in permutations(CALLS, 2)
              if order.index((i, True)) < order.index((j, False))]
    for serial in permutations(CALLS):
        if any(serial.index(i) > serial.index(j) for i, j in before):
            continue
        remaining = [5, 5]
        expected = {}
        for call in serial:
            key = KEYS[call]
            expected[call] = remaining[key] >= 4
            if expected[call]:
                remaining[key] -= 4
        if replies == expected and final == remaining:
            return True
    return False


class AccountHistories(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = capture(ROOT / 'examples/graph/histories.al', root=ROOT)
        cls.models = {name: source.analysis(name) for name in ('顺序历史', '交错历史')}

    def replay(self, name, actions, *args):
        vertices = tuple(Vertex(i, (0,), tuple(action.items())) for i, action in enumerate(actions))
        graph = Graph(vertices, (), (Span('history.al', 0, 1),))
        info = self.models[name]
        self.assertEqual(info.diagnostics, ())
        run = simulate(info, name, (graph, *args), ())
        self.assertIsNone(run.error)
        self.assertEqual(run.events, ())
        return run.result

    def check_history(self, limits, actions):
        requests = [{'乙户': key, '金额': amount} for key, amount in actions]
        history = self.replay('顺序历史', requests, *limits, False)
        remaining = list(limits)
        for step, request in zip(history, requests, strict=True):
            self.assertEqual(step['调用'], request)
            key, amount = request['乙户'], request['金额']
            reply = remaining[key] >= amount if amount else remaining[key]
            write = reply is True
            if write:
                remaining[key] -= amount
            for model in ('参照', '候选'):
                self.assertIs(type(step[model]['回复']), type(reply))
                self.assertEqual(step[model]['回复'], reply)
                self.assertIs(step[model]['写'], write)
            self.assertEqual(step['剩余'], remaining)
            for balance, used, limit in zip(step['剩余'], step['已用'], limits, strict=True):
                self.assertEqual(balance + used, limit)

    def test_each_small_successor(self):
        # Reach each of the 36 related states by a prefix, then try all six requests.
        for limits in product(range(3), repeat=2):
            for used in product(*(range(limit + 1) for limit in limits)):
                prefix = [(key, used[key]) for key in (False, True) if used[key]]
                for action in product((False, True), range(3)):
                    self.check_history(limits, [*prefix, action])

    def test_shared_slot(self):
        self.check_history((5, 5), [(False, 3), (True, 0), (False, 4), (True, 4), (False, 0)])
        debit, read = self.replay('顺序历史', [{'乙户': False, '金额': 3}, {'乙户': True, '金额': 0}],
                                  5, 5, True)
        self.assertIs(debit['候选']['回复'], True)
        self.assertEqual(debit['已用'], [3, 3])
        self.assertEqual(read['参照'], {'回复': 5, '写': False})
        self.assertEqual(read['候选'], {'回复': 2, '写': False})

    def test_completed_call_must_precede_later_call(self):
        order = tuple(product(CALLS, (False, True)))
        # Only reversing the two calls on 甲 could explain these replies.
        self.assertFalse(serial_explanation(order, {0: False, 1: True, 2: True}, [1, 1]))

    def test_invalid_interleavings(self):
        read, reply, *rest = product(CALLS, (False, True))
        for order in (
            [], [reply], [read, reply, *rest[:-1]], [reply, read, *rest],
            [read, read, reply, *rest], [read, reply, reply, *rest],
            [read, reply, read, reply, *rest],
            [read, reply, *rest[:2], (3, False), (3, True)],
        ):
            with self.subTest(order=order):
                result = self.replay('交错历史', [{'号': i, '答': end} for i, end in order])
                self.assertEqual(result, {'有效': False})

    def test_ordered_interleavings(self):
        total = unexplained = 0
        for order in permutations(product(CALLS, (False, True))):
            if any(order.index((i, True)) < order.index((i, False)) for i in CALLS):
                continue
            result = self.replay('交错历史', [{'号': i, '答': end} for i, end in order])
            self.assertIs(result['有效'], True)
            remaining = [5, 5]
            seen = {}
            replies = {}
            for (i, end), event in zip(order, result['历史'], strict=True):
                key = KEYS[i]
                if not end:
                    self.assertEqual(event, {'号': i, '读数': remaining[key]})
                    seen[i] = event['读数']
                else:
                    replies[i] = event['回复']
                    self.assertIs(replies[i], seen[i] >= 4)
                    writes = [seen[i] - 4] if replies[i] else []
                    self.assertEqual(event, {'号': i, '回复': replies[i], '写入': writes})
                    if writes:
                        remaining[key] = writes[0]
            self.assertEqual(result['剩余'], remaining)
            self.assertEqual(result['剩余'], [1, 1])
            total += 1
            if not serial_explanation(order, replies, result['剩余']):
                unexplained += 1
        self.assertEqual((total, unexplained), (90, 60))
