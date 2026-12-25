import unittest
from dataclasses import FrozenInstanceError, replace
from itertools import permutations

from amoeba_sdk import Diagnostic, Span
from amoeba_sdk.rules import Rule, resolve_rules

USE = Span('启用', 0, 1)
BASE = Rule('运算', '+', Span('甲', 3, 4))
OTHER = Rule('运算', '-', Span('乙', 5, 6))
SEALED = frozenset({'运算'})


class RuleTests(unittest.TestCase):
    def test_rule_validation(self):
        with self.assertRaises(FrozenInstanceError):
            BASE.opened = True
        for key in ('', None, 1):
            with self.assertRaises(ValueError):
                replace(BASE, key=key)
        for flag in (0, 1, '是', None):
            with self.assertRaises(TypeError):
                replace(BASE, opened=flag)
            with self.assertRaises(TypeError):
                replace(BASE, override=flag)

    def test_single_definitions_sorted_without_calling_values(self):
        first = Rule('a', self.fail, USE, opened=True)
        self.assertEqual(resolve_rules(USE, ()), ())
        self.assertEqual(resolve_rules(USE, (BASE, first)), (first, BASE))

    def check_error(self, code, rules, **options):
        result = resolve_rules(USE, rules, **options)
        self.assertIsInstance(result, Diagnostic)
        self.assertEqual((result.span, result.code), (USE, code))
        self.assertIn(rules[0].key, result.message)
        for rule in rules:
            self.assertIn(f'{rule.span.source}:{rule.span.start}', result.message)
            self.assertIn(rule.value, result.message)
        for order in permutations(rules):
            self.assertEqual(resolve_rules(USE, order, **options), result)

    def test_open_and_override_combinations(self):
        for opened in (False, True):
            for override in (False, True):
                original = replace(BASE, opened=opened)
                incoming = replace(OTHER, override=override)
                rules = (original, incoming)
                if opened and override:
                    for order in permutations(rules):
                        self.assertEqual(resolve_rules(USE, order), (incoming,))
                else:
                    code = 'closed_rule' if override else 'ambiguous_syntax'
                    self.check_error(code, rules)

    def test_ambiguous_sources_including_equal_values(self):
        same = replace(BASE, span=OTHER.span)
        self.check_error('ambiguous_syntax', (BASE, same))
        overrides = (replace(OTHER, override=True), Rule('运算', '-', USE, override=True))
        self.check_error('ambiguous_syntax', overrides)
        self.check_error('ambiguous_syntax', (replace(BASE, opened=True), *overrides))

    def test_diagnostic_does_not_run_an_extension_printer(self):
        class Opaque:
            def __repr__(self):
                raise AssertionError('must not run')

        result = resolve_rules(USE, (BASE, replace(OTHER, value=Opaque())))
        self.assertEqual(result.code, 'ambiguous_syntax')
        self.assertIn('乙:5', result.message)

    def test_sealed_requires_named_environment_not_flags(self):
        for rule in (BASE, replace(BASE, opened=True), replace(BASE, override=True)):
            self.check_error('sealed_rule', (rule,), sealed=SEALED)
            self.assertEqual(resolve_rules(USE, (rule,), sealed=SEALED, environment='新'), (rule,))
        pair = (replace(BASE, opened=True), replace(OTHER, override=True))
        self.check_error('sealed_rule', pair, sealed=SEALED)
        self.check_error('ambiguous_syntax', pair, sealed=SEALED, environment='新')
        for invalid in ('', '  ', True, 1):
            with self.assertRaises(ValueError):
                resolve_rules(USE, (BASE,), sealed=SEALED, environment=invalid)

    def test_named_environment_does_not_relax_ordinary_rules(self):
        incoming = replace(OTHER, override=True)
        for environment in (None, '新'):
            self.check_error('unknown_override', (incoming,), environment=environment)
            self.check_error('closed_rule', (BASE, incoming), environment=environment)
