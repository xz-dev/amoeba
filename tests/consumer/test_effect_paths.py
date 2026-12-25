"""Hand-calculated effect paths through SDK programs, without a frontend."""

import unittest

from amoeba_core import analyze, effect_paths, simulate
from amoeba_sdk import Call, Effect, Environment, Function, Hole, Literal, Program, Return, Sequence, Span


def at(start):
    return Span('graph', start, start + 1)


class EffectPaths(unittest.TestCase):
    def test_pure_function(self):
        a = Function(at(0), 'A', (), (Return(at(1), Literal(at(2), 1)),))
        analysis = analyze(Program((a,)), Environment('v'))
        self.assertEqual(effect_paths(analysis, 'A'), ())

    def test_self_call_without_effects(self):
        a = Function(at(0), 'A', (), (Return(at(1), Call(at(2), 'A', ())),))
        analysis = analyze(Program((a,)), Environment('v'))
        self.assertEqual(effect_paths(analysis, 'A'), ())

    def test_mutual_recursion_reaches_each_source_once_from_either_entry(self):
        a = Function(at(0), 'A', (), (Hole(at(1)), Return(at(2), Call(at(3), 'B', ()))))
        calls = Sequence(at(6), (Call(at(7), 'A', ()), Call(at(8), 'read', ())))
        b = Function(at(4), 'B', (), (Return(at(5), calls),))
        read = Effect('read')
        analysis = analyze(Program((a, b)), Environment('v', effects=(read,)))
        self.assertFalse(analysis.diagnostics)
        sites = {site.call.name: site for site in analysis.calls}
        for entry, to_read, to_hole in (
            ('A', (sites['B'], sites['read']), ()),
            ('B', (sites['read'],), (sites['A'],)),
        ):
            with self.subTest(entry=entry):
                paths = effect_paths(analysis, entry)
                self.assertIsInstance(paths, tuple)
                self.assertCountEqual([(p.reason, p.calls, p.span, p.effect) for p in paths], [
                    ('external_call', to_read, at(8), read),
                    ('explicit_hole', to_hole, at(1), None),
                ])

    def test_shared_nodes_have_one_origin_but_distinct_nodes_can_share_a_span(self):
        read = Call(at(1), 'read', ())
        hole = Hole(at(1))
        for other, gap, count in [(read, hole, 1), (Call(at(1), 'read', ()), Hole(at(1)), 2)]:
            values = Sequence(at(1), (read, other))
            a = Function(at(0), 'A', (), (Return(at(1), values),))
            b = Function(at(0), 'B', (), (hole, gap))
            graph = analyze(Program((a, b)), Environment('v', frozenset({'read'})))
            self.assertEqual(len(effect_paths(graph, 'A')), count)
            self.assertEqual(len(effect_paths(graph, 'B')), count)
            self.assertEqual(simulate(graph, 'A', [], 'TS').result, ['T', 'S'])

    def test_misspelled_call_keeps_diagnostic_and_propagates_to_caller(self):
        a = Function(at(0), 'A', (), (Return(at(1), Call(at(2), 'B', ())),))
        b = Function(at(3), 'B', (), (Return(at(4), Call(at(5), 'raed', ())),))
        analysis = analyze(Program((a, b)), Environment('v', frozenset({'read'})))
        self.assertEqual([(d.code, d.span) for d in analysis.diagnostics],
                         [('unresolved_call', at(5))])
        sites = {site.call.name: site for site in analysis.calls}
        path, = effect_paths(analysis, 'A')
        self.assertEqual(path.reason, 'unresolved_call')
        self.assertEqual(path.calls, (sites['B'], sites['raed']))
        self.assertEqual(path.span, at(5))
        self.assertIsNone(path.effect)
