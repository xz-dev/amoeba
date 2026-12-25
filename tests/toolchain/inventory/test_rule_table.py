"""Bounded host oracle for one key; no model, inventory or index invocation."""

import unittest
from itertools import product

from amoeba_sdk import Diagnostic, Span
from amoeba_sdk.rules import Rule, resolve_rules


def answer(flags, sealed, environment):
    # 0/1 are closed/open originals; 2/3 are overrides. Return the selected input index.
    if not flags:
        return ()
    if sealed:
        if environment is None:
            return 'sealed_rule'
        return (0,) if len(flags) == 1 else 'ambiguous_syntax'
    if len(flags) == 1:
        return 'unknown_override' if flags[0] > 1 else (0,)
    if len(flags) > 2 or (flags[0] > 1) == (flags[1] > 1):
        return 'ambiguous_syntax'
    return 'closed_rule' if 0 in flags else (1 - flags.index(1),)


class RuleTable(unittest.TestCase):
    def test_all_one_key_sequences_through_four_rules(self):
        at = Span('activation', 0, 1)
        for size in range(5):
            for flags in product(range(4), repeat=size):
                items = tuple(Rule('x', object(), Span(str(i), 0, 1), bool(c & 1), bool(c & 2))
                              for i, c in enumerate(flags))
                for sealed, environment in product((True, False), (None, '替代')):
                    actual = resolve_rules(at, items, sealed=frozenset('x') if sealed else frozenset(),
                                           environment=environment)
                    if isinstance(actual, Diagnostic):
                        self.assertEqual(actual.span, at)
                        result = actual.code
                    else:
                        result = tuple(next(i for i, value in enumerate(items) if rule is value) for rule in actual)
                    self.assertEqual(result, answer(flags, sealed, environment), (flags, sealed, environment))
