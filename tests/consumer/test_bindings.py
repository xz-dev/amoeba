from dataclasses import replace
import unittest

from amoeba_core import analyze, simulate
from amoeba_sdk import (
    Assign, Call, Environment, Field, Function, Literal, Name, Program, Return,
    Span, While,
)


def at(start):
    return Span('program.al', start, start + 1)


class Bindings(unittest.TestCase):
    def test_forward_call_and_local_uses(self):
        param = Name(at(10), '输入')
        arg = Name(at(14), '输入')
        result = Name(at(11), '结果')
        read = Name(at(16), '结果')
        start = Call(at(3), '检查', (Literal(at(4), 1),))
        query = Call(at(12), '服务.读', (arg,))
        field = Field(at(15), read, '完成')
        check = Function(at(9), '检查', (param,), (
            Assign(at(11), result, query), Return(at(15), field),
        ))
        program = Program((Function(at(1), '开始', (), (Return(at(2), start),)), check))
        env = Environment('A', frozenset({'服务.读'}), fields=frozenset({'完成'}))
        info = analyze(program, env)
        self.assertEqual(info.diagnostics, ())
        self.assertEqual(info.uses_of(check.span), (start.span,))
        self.assertEqual(info.uses_of(param.span), (arg.span,))
        self.assertEqual(info.uses_of(result.span), (read.span,))
        self.assertEqual(info.calls[1].call.span, query.span)

    def test_expansion_preserves_the_visible_file_binding_not_the_local_spelling(self):
        target = Function(at(1), '算', (), (Return(at(2), Literal(at(3), 7)),))
        expanded = Call(at(7), '算', (), definition=target.span)
        entry = Function(at(4), '试', (Name(at(5), '算'),), (Return(at(6), expanded),))
        env = Environment('A')
        info = analyze(Program((entry, target)), env)
        self.assertIs(info.callee(expanded), target)
        self.assertEqual(simulate(info, '试', (0,), ()).result, 7)
        moved = analyze(Program((entry, replace(target, span=at(8)))), env)
        self.assertEqual(moved.diagnostics[0].code, 'ambiguous_call_binding')
        self.assertIsNone(moved.calls[0].target)
        absent = analyze(Program((entry,)), env)
        self.assertEqual(absent.diagnostics[0].code, 'unresolved_call')
        external = analyze(Program((entry,)), Environment('A', frozenset({'算'})))
        self.assertEqual(external.diagnostics[0].code, 'ambiguous_call_binding')
        self.assertFalse(simulate(external, '试', (0,), 'S').events)

    def test_loop_local_is_not_visible_outside(self):
        temp = Name(at(4), '临时')
        fn = Function(at(0), '测试', (), (
            While(at(1), Literal(at(2), False), (
                Assign(at(3), temp, Literal(at(5), 1)),
            )),
            Return(at(6), Name(at(7), '临时')),
        ))
        info = analyze(Program((fn,)), Environment('A'))
        self.assertEqual([(d.code, d.span) for d in info.diagnostics],
                         [('unresolved_name', at(7))])

    def test_arity_and_field_errors_point_to_source(self):
        fn = Function(at(0), '运行', (), (
            Assign(at(5), Name(at(6), '结果'), Call(at(3), '运行', (Literal(at(4), 0),))),
            Return(at(1), Field(at(2), Call(at(7), '服务.读', ()), '错别字')),
        ))
        info = analyze(Program((fn,)), Environment('A', frozenset({'服务.读'}), frozenset({'完成'})))
        self.assertCountEqual([(d.code, d.span) for d in info.diagnostics],
                              [('arity_mismatch', at(3)), ('unresolved_field', at(2))])
