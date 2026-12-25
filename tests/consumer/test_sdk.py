"""An external consumer: no source checkout or concrete plugins required."""

import unittest

from amoeba_sdk import Call, Environment, Function, Literal, Program, Return, Span
from amoeba_core import analyze


class Consumer(unittest.TestCase):
    def test_query_program_without_running_it(self):
        first = Span('demo.al', 0, 10)
        second = Span('demo.al', 11, 25)
        operation = Call(second, '读取', (Literal(second, 2),))
        program = Program((
            Function(first, '入口', (), (Return(first, Call(first, '下一步', ())),)),
            Function(second, '下一步', (), (Return(second, operation),)),
        ))
        result = analyze(program, Environment('A', frozenset({'读取'})))
        self.assertFalse(result.diagnostics)
        self.assertEqual(result.definition('下一步').span, second)
        self.assertEqual([(e.caller, e.call.name) for e in result.calls],
                         [('入口', '下一步'), ('下一步', '读取')])
        self.assertEqual(result.direct_effects('下一步'), {'读取'})
        self.assertEqual(result.direct_effects('入口'), set())
        self.assertEqual(result.calls[1].call.args[0].value, 2)

        other = analyze(program, Environment('B'))
        self.assertEqual([(d.code, d.span) for d in other.diagnostics],
                         [('unresolved_call', second)])
        self.assertEqual(result, analyze(program, result.environment))

    def test_two_calls_do_not_collapse_to_one_edge(self):
        a = Span('m', 0, 3)
        b = Span('m', 4, 8)
        nested = Call(a, '测量', (Call(b, '测量', ()),))
        result = analyze(Program((Function(a, '测', (), (Return(a, nested),)),)),
                         Environment('A', frozenset({'测量'})))
        self.assertCountEqual([e.call.span for e in result.calls], [a, b])
