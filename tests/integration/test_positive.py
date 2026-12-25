"""A lower bound under an assumption does not fill a hole."""

import unittest
from unittest.mock import patch

from amoeba_core import analyze, check_positive, inquire
from amoeba_frontend import parse
from amoeba_sdk import Environment


def bind(text):
    program, diagnostics = parse(text, 'math.al')
    assert not diagnostics, diagnostics
    return analyze(program, Environment('A'))


class Positive(unittest.TestCase):
    def test_conditional_bound_does_not_supply_a_value(self):
        a = bind('g(x){sorry} f(x){return g(x=x)+1}')
        g = a.definition('g')
        self.assertEqual([(site.caller, site.target) for site in a.calls], [('f', g)])
        with patch('amoeba_core.inquiry.simulate', side_effect=AssertionError):
            bound = check_positive(a, 'f', total_nonnegative=g)
        self.assertEqual((bound.status, bound.lower_bound), ('conditional', 1))
        self.assertTrue(bound.basis)
        self.assertTrue(bound.assumptions)
        withdrawn = check_positive(a, 'f')
        self.assertEqual(withdrawn.status, 'pending')
        stale = bound.against(withdrawn)
        self.assertEqual((stale.status, stale.lower_bound), ('stale', None))
        self.assertEqual(a.holes[0].effects, 'unknown')

        answer = inquire(a, 'f', args=(3,))
        self.assertEqual((answer.status, answer.gap), ('pending', 'explicit_hole'))
        self.assertEqual(answer.location, a.holes[0].span)
        self.assertIsNone(answer.simulation.result)
        self.assertEqual(answer.simulation.request.arguments, (('x', 3),))
        self.assertIn('goal', bound.against(answer).gap)

    def test_a_bound_needs_the_current_target_and_a_safe_argument(self):
        old = bind('g(x){sorry} f(x){return g(x=x)+1}')
        for expr in ('g(x=x)+1', 'g(x=x-1)+1', 'g(x=x)+true', 'g(x=x)-1'):
            a = bind('g(x){sorry} f(x){return ' + expr + '}')
            hypothesis = old.definition('g') if expr == 'g(x=x)+1' else a.definition('g')
            with self.subTest(expr=expr):
                self.assertEqual(check_positive(a, 'f', total_nonnegative=hypothesis).status, 'pending')

    def test_assumption_about_another_function_is_insufficient(self):
        a = bind('g(x){sorry} h(x){sorry} f(x){return g(x=x)+1}')
        self.assertEqual(check_positive(a, 'f', total_nonnegative=a.definition('h')).status, 'pending')

    def test_zero_increment_does_not_establish_strict_positivity(self):
        a = bind('g(x){sorry} f(x){return g(x=x)+0}')
        self.assertEqual(check_positive(a, 'f', total_nonnegative=a.definition('g')).status, 'pending')

    def test_misspelled_call_is_an_error(self):
        a = bind('g(x){sorry} f(x){return gg(x=x)+1}')
        self.assertEqual(check_positive(a, 'f', total_nonnegative=a.definition('g')).status, 'error')
