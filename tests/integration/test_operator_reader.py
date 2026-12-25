"""Independent checks for the opt-in reader's continuation and validation boundaries."""

import unittest

from amoeba_frontend import parse, read_derived
from amoeba_sdk import Call, Span


class OperatorReader(unittest.TestCase):
    def test_continuation_depends_on_the_active_grammar(self):
        for head, tail, accepted in (('x=1', '2', '+-∧∨>≥'), ('x:=A', 'B', '∪∩')):
            for trivia in (' ', '\r\n// } ⊕\n\t', ' // "⊕"\n'):
                text = head + trivia + '⊕' + tail
                for target in '+-∧∨>≥∪∩':
                    with self.subTest(text=text, target=target):
                        item = read_derived(text, 'src', aliases=(('⊕', target),))
                        self.assertFalse(item.diagnostics)
                        self.assertEqual(item.next_pos, len(text) if target in accepted else len(head))
                        if target in accepted:
                            operation = {'∧': 'and', '∨': 'or', '≥': '>='}.get(target, target)
                            self.assertEqual((item.variable or item.type_alias).value.operator, operation)

    def test_infix_uses_definition_and_original_operand_positions(self):
        fn, = parse('合(左,右){return 左}', 'rule')[0].functions
        item = read_derived('x=1⊕2⊕3', 'src', infix=(('⊕', '+', fn),))
        self.assertFalse(item.diagnostics)
        outer = item.variable.value
        self.assertIsInstance(outer, Call)
        inner, third = outer.args
        self.assertIsInstance(inner, Call)
        self.assertEqual([outer.definition, inner.definition], [fn.span, fn.span])
        self.assertEqual([arg.span for arg in (*inner.args, third)], [Span('src', n, n + 1) for n in (2, 4, 6)])
        self.assertEqual([k.name for k in outer.keys], ['左', '右'])

    def test_invalid_configuration_never_reads_even_an_empty_source(self):
        unary, = parse('单(左){return 左}', 'rule')[0].functions
        for options in ({'infix': (('⊕', '+', unary),)}, {'infix': (('⊕', '-', unary),)},
                        {'aliases': (('⊕', '+'), ('⊕', '-'))}, {'aliases': (('x', '+'),)},
                        {'aliases': (('⊕', '?'),)}, {'aliases': (('⊕⊕', '+'),)}, {'aliases': (('+', '-'),)}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                read_derived('', 'src', **options)
