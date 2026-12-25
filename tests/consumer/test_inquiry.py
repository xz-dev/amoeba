"""Ask questions about SDK programs without a frontend or target."""

import unittest

from amoeba_sdk import Call, Environment, Function, Hole, Name, Program, Return, Span
from amoeba_core import analyze, inquire


class Inquiry(unittest.TestCase):
    def setUp(self):
        span = Span('demo.al', 0, 10)
        read = Return(span, Call(span, '读取', ()))
        self.program = Program((Function(span, '入口', (), (read,)),))
        self.analysis = analyze(self.program, Environment('A', frozenset({'读取'})))

    def test_only_explicit_simulation_answers_the_question(self):
        q = inquire(self.analysis, '入口')
        self.assertEqual(q.status, 'not_computed')
        self.assertIsNone(q.simulation)

        q = inquire(self.analysis, '入口', args=(), responses=('S',))
        self.assertEqual(q.status, 'known')
        self.assertEqual(q.simulation.result, 'S')
        self.assertTrue(q.question)
        self.assertIsNotNone(q.assumptions)
        self.assertTrue(q.basis)
        self.assertTrue(q.dependencies)
        self.assertTrue(q.next_step)

    def test_hole_is_visible_before_execution_but_pending_only_when_reached(self):
        span = Span('demo.al', 0, 10)
        program = Program((Function(span, '入口', (), (Hole(span),)),))
        analysis = analyze(program, Environment('A'))
        self.assertEqual([site.span for site in analysis.holes], [span])
        q = inquire(analysis, '入口')
        self.assertEqual(q.status, 'not_computed')
        self.assertIsNone(q.simulation)

        q = inquire(analysis, '入口', args=(), responses=())
        self.assertEqual(q.status, 'pending')
        self.assertEqual(q.simulation.pending, analysis.holes[0])

    def test_hole_uses_the_executing_definition_not_the_first_matching_span(self):
        span = Span('generated', 0, 1)
        a = analyze(Program((Function(span, 'other', (), (Hole(span),)),
                             Function(span, 'g', (), (Hole(span),)),
                             Function(span, 'f', (), (Return(span, Call(span, 'g', ())),)))),
                    Environment('A'))
        for entry in ('f', 'g'):
            q = inquire(a, entry, args=())
            self.assertEqual(q.simulation.pending.function, 'g')

    def test_unknown_call_is_an_error(self):
        analysis = analyze(self.program, Environment('A'))
        q = inquire(analysis, '入口', args=(), responses=('S',))
        self.assertEqual(q.status, 'error')

    def test_shared_call_with_conflicting_bindings_is_not_reusable(self):
        span = Span('shared.al', 0, 5)
        read = Call(span, '读取', ())
        first = Function(span, '入口', (), (Return(span, read),))

        def bind(other):
            shadow = Function(Span('shared.al', 6, 16), '另一个', (Name(span, '读取'),),
                              (Return(span, other),))
            return analyze(Program((first, shadow)), self.analysis.environment)

        separate = bind(Call(span, '读取', ()))
        shared = bind(read)
        old = inquire(separate, '入口', args=(), responses='S')
        self.assertEqual(old.simulation.result, 'S')
        self.assertEqual(old.against(shared).status, 'stale')
        fresh = inquire(shared, '入口', args=(), responses='S')
        self.assertEqual((fresh.status, fresh.gap), ('error', 'ambiguous_call_binding'))
        self.assertIsNone(fresh.simulation)

    def test_invalid_unused_response_is_an_error_before_the_first_event(self):
        q = inquire(self.analysis, '入口', args=(), responses='SX')
        self.assertEqual((q.status, q.gap), ('error', 'invalid_response'))
        self.assertIn('2', q.next_step)
        self.assertEqual(q.location, self.analysis.definition('入口').span)
        self.assertIsNone(q.simulation)

    def test_environment_changes_invalidate_without_recomputing(self):
        q = inquire(self.analysis, '入口', args=(), responses=('S',))
        newer = analyze(self.program, Environment('B', frozenset({'读取'})))
        undeclared = analyze(self.program, Environment('A'))
        for other in (newer, undeclared):
            with self.subTest(environment=other.environment):
                stale = q.against(other)
                self.assertEqual(stale.status, 'stale')
                if stale.simulation is not None:
                    self.assertIs(stale.simulation, q.simulation)

        fresh = inquire(newer, '入口', args=(), responses=('T',))
        self.assertEqual(fresh.status, 'known')
        self.assertEqual(fresh.simulation.result, 'T')
        self.assertEqual(q.status, 'known')
        self.assertEqual(q.simulation.result, 'S')
