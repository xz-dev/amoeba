"""A third-party reader can describe contracts without importing a concrete language."""

import unittest

from amoeba_core import analyze, simulate
from amoeba_sdk import (
    Environment,
    Function,
    Import,
    Literal,
    Name,
    Program,
    RecordType,
    Return,
    Span,
    TypeAlias,
    TypeBinary,
    TypeRef,
    Unsupported,
)


class TypeContract(unittest.TestCase):
    def test_alias_scope_and_value_collision(self):
        lib = Span('ids', 0, 12)
        main = Span('main', 0, 25)
        alias = TypeAlias(lib, Name(lib, '用户号'), TypeRef(lib, '自然数'))
        signature = TypeRef(Span('main', 10, 13), '用户号')
        fn = Function(main, '月份', (), (Return(main, Literal(main, 13)),), result_type=signature)
        env = Environment('A')
        isolated = Program((fn,), root='main', type_aliases=(alias,))
        self.assertIn('unknown_type', [d.code for d in analyze(isolated, env).diagnostics])
        link = Import(main, './ids.al', Name(main, '用户号'), False, 'ids')
        imported = Program((fn,), imports=(link,), root='main', type_aliases=(alias,))
        info = analyze(imported, env)
        self.assertFalse(info.diagnostics)
        self.assertIn((signature, alias), info.type_bindings)
        self.assertIn(signature.span, info.uses_of(lib))
        self.assertEqual(simulate(info, '月份', (), ()).result, 13)
        with self.assertRaises(Unsupported):
            imported.check_requirements('untyped generator')
        conflict = Program((Function(lib, '用户号', (), ()),), type_aliases=(alias,))
        self.assertIn('duplicate_definition', [d.code for d in analyze(conflict, env).diagnostics])

    def test_cycle_inside_a_record_is_not_a_value(self):
        span = Span('a', 0, 10)
        a, b = TypeRef(span, '甲'), TypeRef(span, '乙')
        aliases = (TypeAlias(span, Name(span, '甲'), RecordType(span, ((Name(span, 'x'), b),))),
                   TypeAlias(span, Name(span, '乙'), a))
        info = analyze(Program((), type_aliases=aliases), Environment('A'))
        self.assertIn('cyclic_type', [d.code for d in info.diagnostics])

    def test_parameter_and_normal_return_are_different_checks(self):
        span = Span('a', 0, 40)
        nat = TypeRef(span, '自然数')
        flag = TypeRef(span, '布尔')
        ret = Return(Span('a', 28, 38), Literal(Span('a', 35, 38), 100))
        fn = Function(span, '免运费', (Name(span, '金额'),), (ret,), (nat,), flag)
        info = analyze(Program((fn,)), Environment('A'))
        self.assertFalse(info.diagnostics)
        invalid = simulate(info, '免运费', [True], ())
        self.assertEqual(invalid.error.code, 'parameter_type')
        wrong = simulate(info, '免运费', [100], ())
        self.assertEqual((wrong.error.code, wrong.error.span), ('return_type', ret.span))
        self.assertIsNone(wrong.result)
        self.assertEqual(wrong.contracts[-1].path[-1], ret.span)

    def test_public_signature_keeps_locations_and_omissions(self):
        loc = Span('orders', 0, 40)
        field = Name(Span('orders', 6, 8), '金额')
        nat = TypeRef(Span('orders', 10, 13), '自然数')
        record = RecordType(loc, ((field, nat),))
        alias = TypeAlias(loc, Name(Span('orders', 0, 2), '订单'), record)
        order = TypeRef(Span('orders', 24, 26), '订单')
        both = TypeBinary(loc, order, '∩', record)
        params = Name(loc, '单'), Name(loc, '其他')
        fn = Function(loc, '查', params, (), param_types=(both, None), result_type=nat)
        program = Program((fn,), type_aliases=(alias,))
        self.assertEqual(program.type_aliases[0].value.fields[0][0].span, field.span)
        self.assertIs(fn.param_types[0].left, order)
        self.assertIsNone(fn.param_types[1])
        self.assertEqual(fn.result_type, nat)
        self.assertIsNone(Function(loc, '旧', (), ()).result_type)
        with self.assertRaises(ValueError):
            Function(loc, '坏', params, (), param_types=(nat,))
        with self.assertRaises(ValueError):
            TypeBinary(loc, nat, 'and', nat)
