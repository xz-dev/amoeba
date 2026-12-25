"""A second query does not replace evidence from the first."""

from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

from amoeba_core import analyze, inquire
from amoeba_frontend import parse
from amoeba_sdk import Environment


REPORTS = Path(__file__).resolve().parents[2] / 'examples/reports'


def bind(text, version='A'):
    program, diagnostics = parse(text, '报表.al')
    assert not diagnostics, diagnostics
    return analyze(program, Environment(version))


class Evidence(unittest.TestCase):
    def test_same_source_different_questions_then_new_source(self):
        text = (REPORTS / 'unfinished.al').read_text()
        a = bind(text)
        b = bind(text.replace('omit', 'return 17'), 'B')
        skip = inquire(a, '日报', args=(False,))
        need = inquire(a, '日报', args=(True,))
        self.assertEqual((skip.status, skip.simulation.result), ('known', 0))
        self.assertEqual((need.status, need.gap), ('pending', 'explicit_hole'))
        self.assertEqual(need.location, a.holes[0].span)
        self.assertNotEqual(skip.question, need.question)
        self.assertEqual(skip.against(need).status, 'stale')
        with patch('amoeba_core.inquiry.simulate', side_effect=AssertionError):
            self.assertEqual(inquire(a, '日报').status, 'not_computed')
            self.assertIs(need.against(bind(text)), need)
            old = need.against(b)
        self.assertEqual((old.status, old.version, old.simulation), ('stale', 'A', None))
        self.assertIn('program', old.gap)
        self.assertIn('version', old.gap)
        self.assertEqual(need.status, 'pending')
        fresh = inquire(b, '日报', args=(True,))
        self.assertEqual((fresh.status, fresh.version, fresh.simulation.result), ('known', 'B', 17))

    def test_typed_arguments_assumptions_and_entry_are_part_of_the_question(self):
        a = bind('f(x){return x} g(x){return x}')
        first = inquire(a, 'f', args=(True,))
        for key, other in [('entry', inquire(a, 'g', args=(True,))),
                           ('args', inquire(a, 'f', args=(1,))),
                           ('responses', inquire(a, 'f', args=(True,), responses='S')),
                           ('assumptions', inquire(a, 'f', args=(True,), assumptions=('仅一次',)))]:
            self.assertIn(key, first.against(other).gap)

    def test_comparison_handles_deep_programs_and_same_span_typed_literals(self):
        text = 'f(){return 1' + '+1' * 550 + '}'
        old = inquire(bind(text), 'f', args=())
        self.assertEqual(old.simulation.result, 551)
        self.assertIs(old.against(bind(text)), old)
        self.assertEqual(old.against(bind(text[:-2] + '2}')).status, 'stale')
        # Same offsets, same version, Python considers True == 1.
        one = bind('f(){return 0001}')
        yes = bind('f(){return true}')
        self.assertEqual(inquire(one, 'f', args=()).against(yes).status, 'stale')

    def test_a_new_error_requires_new_evidence(self):
        a = bind('f(){return 1}')
        b = bind('f(){return 拼错()}')
        self.assertEqual(inquire(a, 'f', args=()).against(b).status, 'stale')
        new = inquire(b, 'f', args=())
        self.assertEqual((new.status, new.gap), ('error', 'unresolved_call'))
        self.assertEqual(new.location, b.diagnostics[0].span)
        self.assertEqual(inquire(a, '拼错').gap, 'unresolved_entry')

    def test_removing_a_contract_preserves_only_the_supported_goals(self):
        demo = runpy.run_path(str(REPORTS / 'evidence.py'))
        q = demo['payment']('S')
        for keep, supported in [(1, True), (0, False)]:
            other = inquire(q.dependencies, q.entry, args=q.args, responses=q.responses,
                            assumptions=q.assumptions[:keep])
            self.assertEqual(q.against(other).status, 'stale')
            self.assertEqual((other.status, other.simulation.result), ('known', 'S'))
            r = demo['conclusions'](other)
            self.assertEqual(r['status'], 'pending')
            self.assertEqual('within_range' in r, supported)
            self.assertNotIn('charge_bounds', r)
            self.assertNotIn('at_most_once', r)
            self.assertIn(q.assumptions[keep], r['gap'])

    def test_send_bounds_do_not_establish_any_ledger_event(self):
        demo = runpy.run_path(str(REPORTS / 'evidence.py'))
        payment, conclusions = demo['payment'], demo['conclusions']
        q = payment('TS')
        self.assertEqual([(e.args, e.response) for e in q.simulation.events],
                         [((42,), 'T'), ((42,), 'S')])
        report = conclusions(q)
        self.assertEqual(report['subgoals'], {'已首次发送': True, '最多四次': True})
        self.assertTrue(report['within_range'])
        self.assertEqual(report['status'], 'pending')
        self.assertNotIn('at_most_once', report)
        # Success only, or timeout committed and then success: same visible trace.
        self.assertEqual(report['charge_bounds'], (1, 2))
        self.assertIn('扣款', report['gap'])
        self.assertIn('入账', report['next_step'])
        self.assertTrue(q.assumptions)
        success = conclusions(payment('S'))
        self.assertEqual((success['status'], success['at_most_once']), ('conditional', True))
        self.assertEqual(conclusions(payment('TTTTS'))['sends'], 4)
        missing = payment('T')
        self.assertEqual((missing.status, missing.gap), ('missing', 'responses_exhausted'))
        self.assertEqual(missing.simulation.next_request, 2)
        self.assertNotIn('within_range', conclusions(missing))
        self.assertNotIn('within_range', conclusions(q.against(missing)))
