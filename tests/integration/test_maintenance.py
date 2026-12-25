import unittest
from functools import cache
from itertools import product
from pathlib import Path

from amoeba_core import simulate
from amoeba_sdk import Edge, Graph, Span, Vertex
from amoeba_session import capture

ROOT = Path(__file__).resolve().parents[2]
FREE, DAILY, MONTHLY = SLOTS = (0, 1, 2)
REQUESTS = (DAILY, MONTHLY)


def moves(slot, request, flexible):
    if slot not in (FREE, request):
        return ()
    return (FREE,) if flexible else REQUESTS


@cache
def survives(slot, flexible, depth):
    return not depth or all(
        any(survives(target, flexible, depth - 1) for target in moves(slot, request, flexible))
        for request in REQUESTS
    )


def script(keys, edges=()):
    vertices = tuple(Vertex(i, (0,), (('请求', key),)) for i, key in enumerate(keys, 1))
    return Graph(vertices, edges, (Span('script', 0, 1),))


class Maintenance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = capture(ROOT / 'examples/graph/maintenance.al', root=ROOT)
        cls.entries = {name: source.analysis(name) for name in ('可选', '查清单', '查持续')}

    def check(self, name, *args):
        info = self.entries[name]
        self.assertEqual(info.diagnostics, ())
        run = simulate(info, name, args, ())
        self.assertIsNone(run.error)
        self.assertEqual(run.events, ())
        return run.result

    def test_one_edit_and_opposite_request(self):
        for flexible, slot, request in product((False, True), SLOTS, REQUESTS):
            choices = self.check('可选', slot, request, flexible)
            self.assertCountEqual(choices, moves(slot, request, flexible))
            if slot == FREE and not flexible:
                for chosen in choices:
                    opposite = MONTHLY if chosen == DAILY else DAILY
                    self.assertFalse(self.check('可选', chosen, opposite, flexible))

    def test_known_scripts(self):
        for length in range(7):
            for keys in product(REQUESTS, repeat=length):
                for flexible in (False, True):
                    with self.subTest(keys=keys, flexible=flexible):
                        result = self.check('查清单', script(keys), flexible)
                        self.assertTrue(result['有效'])
                        self.assertEqual(result['可完成'], bool(result['可达']))
                        self.assertEqual(len(result['步骤']), length)
                        slot = FREE
                        for i, step in enumerate(result['步骤']):
                            self.assertEqual((step['槽'], step['请求']), (slot, keys[i]))
                            self.assertCountEqual(step['后继'], moves(slot, keys[i], flexible))
                            # Plan the next slot with lookahead; either slot fits at the end.
                            slot = FREE if flexible else (keys + (DAILY,))[i + 1]
                            self.assertIn(slot, step['后继'])
                        self.assertIn(slot, result['可达'])

    def test_online_against_bounded_game_tree(self):
        # Each strict round loses at least one slot, so this depth suffices.
        for flexible in (False, True):
            result = self.check('查持续', flexible)
            live = {s for s in SLOTS if survives(s, flexible, len(SLOTS))}
            self.assertCountEqual(result['剩余'], live)
            self.assertEqual(result['可持续'], FREE in live)
            self.assertCountEqual([(c['槽'], c['请求']) for c in result['选择']],
                                  product(live, REQUESTS))
            for choice in result['选择']:
                options = moves(choice['槽'], choice['请求'], flexible)
                self.assertCountEqual(choice['可继续'], live.intersection(options))
            self.assertEqual({d['槽'] for d in result['删除']}, set(SLOTS) - live)
            for failure in result['删除']:
                slot, request, depth = failure['槽'], failure['请求'], failure['轮次']
                self.assertIn(request, REQUESTS)
                self.assertIn(depth, range(1, len(SLOTS) + 1))
                self.assertTrue(survives(slot, flexible, depth - 1))
                targets = moves(slot, request, flexible)
                self.assertCountEqual(failure['后继'], targets)
                self.assertFalse(any(survives(t, flexible, depth - 1) for t in targets))

    def test_bad_inputs(self):
        for keys in [(FREE,), (DAILY, 3)]:
            self.assertFalse(self.check('查清单', script(keys), False)['有效'])
        linked = script(REQUESTS, (Edge(3, 1, 2, 0, (0,)),))
        self.assertFalse(self.check('查清单', linked, True)['有效'])
        self.assertFalse(self.check('可选', FREE, 3, False))
        self.assertFalse(self.check('可选', 3, DAILY, True))
