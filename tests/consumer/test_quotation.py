import unittest
from dataclasses import replace
from unittest.mock import patch

from amoeba_core.quotation import KINDS, quote
from amoeba_sdk import (
    Analysis,
    Binary,
    Call,
    CallSite,
    Diagnostic,
    Effect,
    Environment,
    Function,
    If,
    Import,
    Literal,
    Name,
    Program,
    Record,
    RecordType,
    Requirement,
    Return,
    Sequence,
    Span,
    TypeAlias,
    TypeRef,
    Variable,
)


def at(offset):
    return Span('订单', offset, offset + 1)


def links(graph, kind):
    return [(edge.source, edge.target) for edge in graph.edges if dict(edge.attributes)[kind]]


class TestQuotation(unittest.TestCase):
    def test_lookup_is_static_and_versioned(self):
        call = Call(at(3), '查询订单', ())
        var = Variable(at(2), '数据', call)
        effect = Effect('查询订单')
        info = Analysis(Program((), root='订单', variables=(var,)), Environment('甲', effects=(effect,)),
                        (CallSite(var.name, call, effect=effect, owner=var),), ())
        length = len('  值查 #尾')
        with patch.object(Program, 'initializers', side_effect=AssertionError('unexpected initialization')):
            value = quote(info, length=length)
            self.assertEqual(value.names, ('', '数据', '查询订单'))
            for _ in range(2):
                self.assertEqual(value.names.index('查询订单'), 2)
                self.assertEqual(value, quote(info, length=length))
        graph = value.graph
        self.assertEqual(graph.sources, (Span('订单', 0, length), at(2), at(3)))
        self.assertEqual(links(graph, '包含'), [(0, 1), (1, 2)])
        self.assertFalse(links(graph, '绑定'))
        self.assertTrue(dict(graph.vertices[2].attributes)['外部'])
        self.assertEqual(value.version, '甲')
        stamp = dict(graph.vertices[0].attributes)['版本']
        self.assertIs(type(stamp), int)
        self.assertGreaterEqual(stamp, 0)
        for i, vertex in enumerate(graph.vertices):
            attrs = dict(vertex.attributes)
            self.assertEqual((vertex.id, vertex.origins), (i, (i,)))
            self.assertIs(attrs['顶层'], i == 1)
            self.assertIs(attrs['主文件'], True)
            self.assertEqual((attrs['起'], attrs['止']), (graph.sources[i].start, graph.sources[i].end))
            self.assertEqual(attrs['版本'], stamp)
        changed = quote(replace(info, environment=replace(info.environment, version='\x00甲')), length=length)
        self.assertNotEqual(value.version, changed.version)
        self.assertNotEqual(value.graph.vertices, changed.graph.vertices)
        longer = quote(info, length=length + 1).graph
        self.assertNotEqual(graph.sources, longer.sources)
        self.assertNotEqual(stamp, dict(longer.vertices[0].attributes)['版本'])
        self.assertIsInstance(graph.expression(at(0)), Record)

    def test_stamp_tracks_numbered_projection(self):
        def stamp(root='订单', source='库', name='f', value=True, bindings=()):
            body = Return(Span(source, 1, 2), Literal(Span(source, 2, 3), value))
            fn = Function(Span(source, 0, 3), name, (), (body,))
            info = Analysis(Program((fn,), root=root), Environment('甲'), (), (), bindings)
            return dict(quote(info, length=3).graph.vertices[0].attributes)['版本']

        original = stamp()
        self.assertEqual(original, stamp())
        for different in (stamp(root='报表'), stamp(source='库二'), stamp(name='g'), stamp(value=1),
                          stamp(bindings=((at(2), at(1)),))):
            self.assertNotEqual(original, different)

    def test_equal_calls_bind_by_identity_and_keys_by_analysis(self):
        param = Name(at(2), '数')
        first = Function(at(1), '取', (param,), ())
        other = Function(Span('库', 90, 99), '取', (Name(Span('库', 91, 92), '数'),), ())
        a = Call(at(5), '取', (Literal(at(7), 0),), (Name(at(6), '数'),))
        b = replace(a, args=(Literal(at(7), 0),), keys=(Name(at(6), '数'),))
        c = Call(at(8), '取', (Literal(at(10), True),), (Name(at(9), '数'),))
        owner = Function(at(3), '运行', (), (Return(at(4), Sequence(at(4), (a, b, c))),))
        info = Analysis(Program((first, other, owner), root='订单'), Environment('甲'), (
            CallSite('运行', a, first, owner=owner), CallSite('运行', b, other, owner=owner),
            CallSite('运行', c, first, owner=owner),
        ), (), ((at(5), first.span), (at(5), other.span), (at(8), first.span),
                (at(6), param.span), (at(6), other.params[0].span), (at(9), param.span)))
        graph = quote(info, length=11).graph
        self.assertEqual(links(graph, '绑定'), [(8, 1), (11, 3), (14, 1), (16, 2)])
        self.assertTrue(dict(graph.vertices[0].attributes)['绑定缺口'])
        self.assertIs(dict(graph.vertices[3].attributes)['主文件'], False)
        self.assertEqual(links(graph, '实参'), [(8, 9), (11, 12), (14, 15)])
        self.assertEqual(links(graph, '键'), [(8, 10), (11, 13), (14, 16)])
        self.assertIs(dict(graph.vertices[9].attributes)['自然数'], True)
        self.assertIs(dict(graph.vertices[15].attributes)['自然数'], False)
        for edge in graph.edges:
            self.assertIs(type(dict(edge.attributes)['绑定']), bool)

    def test_nested_return_and_dynamic_reference(self):
        param = Name(at(1), '动作')
        call = Call(at(6), '动作', ())
        inner = Function(at(2), '内部', (), (If(at(3), Literal(at(4), True), (Return(at(5), call),)),))
        outer = Function(at(0), '运行', (param,), (inner, Return(at(7), Literal(at(8), 42))))
        info = Analysis(Program((outer,), root='订单'), Environment('乙'),
                        (CallSite('内部', call, dynamic=True, owner=inner),), (), ((call.span, param.span),))
        graph = quote(info, length=9).graph
        self.assertEqual(links(graph, '出口'), [(6, 3), (8, 1)])
        self.assertEqual(links(graph, '绑定'), [(7, 2)])
        attrs = [dict(v.attributes) for v in graph.vertices]
        self.assertFalse(attrs[0]['绑定缺口'])
        self.assertFalse(attrs[3]['顶层'])
        self.assertTrue(attrs[7]['动态'])
        self.assertEqual(KINDS[attrs[7]['类别']], 'Call')
        self.assertEqual(attrs[9]['数值'], 42)

    def test_top_level_lookup_returns_binding_targets_not_imports_or_wrappers(self):
        alias = TypeAlias(at(1), Name(at(2), 'T'), TypeRef(at(3), '自然数'))
        arg, result = TypeRef(at(5), 'T'), TypeRef(at(6), 'T')
        fn = Function(at(4), 'f', (Name(at(7), 'x'),), (), (arg,), result)
        imported = Function(Span('库', 0, 2), '查', (), ())
        imp = Import(at(8), './cfg.al', Name(at(9), '查'), target='库')
        program = Program((fn, imported), (imp,), root='订单', type_aliases=(alias,),
                          effects=(Effect('读', (), at(10)),), requirements=(Requirement(at(11), 'a', 'b'),))
        info = Analysis(program, Environment('甲'), (), (),
                        ((arg.span, alias.name.span), (result.span, alias.name.span), (imp.name.span, imported.span)),
                        type_bindings=((arg, alias), (result, alias)))
        value = quote(info, length=12)
        graph = value.graph
        local = [(value.names[a['名号']], graph.sources[v.id]) for v in graph.vertices
                 if (a := dict(v.attributes))['主文件'] and a['顶层']]
        self.assertEqual(local, [('f', fn.span), ('读', at(10)), ('T', alias.name.span)])
        self.assertEqual(tuple((graph.sources[s], graph.sources[t]) for s, t in links(graph, '绑定')), info.bindings)

    def test_operators_and_literal_values(self):
        items = (Binary(at(2), Name(at(3), 'x'), '+', Literal(at(4), 1)),
                 Binary(at(5), Name(at(6), 'x'), '-', Literal(at(7), 1)),
                 Literal(at(8), True), Literal(at(9), False), Literal(at(10), -3))
        fn = Function(at(0), 'f', (Name(at(11), 'x'),), (Return(at(12), Sequence(at(1), items)),))
        info = Analysis(Program((fn,), root='订单'), Environment('甲'), (), (), ((at(3), at(11)), (at(6), at(11))))
        value = quote(info, length=13)
        attrs = [dict(v.attributes) for v in value.graph.vertices]
        self.assertEqual([value.names[a['运算']] for a in attrs if a['运算']], ['+', '-'])
        self.assertEqual([a['真值'] for a in attrs if a['布尔']], [True, False])
        self.assertEqual([a['绝对值'] for a in attrs if a['负数']], [3])
        self.assertEqual([a['数值'] for a in attrs if a['自然数']], [1, 1])

    def test_shared_record_key_and_value_bind_only_the_value(self):
        name = Name(at(3), 'x')
        record = Record(at(2), ((name, name),))
        fn = Function(at(0), 'f', (Name(at(1), 'x'),), (Return(at(4), record),))
        info = Analysis(Program((fn,), root='订单'), Environment('甲'), (), (), ((name.span, at(1)),))
        graph = quote(info, length=5).graph
        self.assertFalse(dict(graph.vertices[0].attributes)['绑定缺口'])
        self.assertEqual(links(graph, '键'), [(4, 5)])
        self.assertEqual(links(graph, '绑定'), [(6, 2)])

    def test_record_type_label_does_not_compete_with_definition(self):
        param = Name(at(1), 'x')
        result = RecordType(at(4), ((param, TypeRef(at(5), '自然数')),))
        fn = Function(at(0), 'f', (param,), (Return(at(2), Name(at(3), 'x')),), result_type=result)
        info = Analysis(Program((fn,), root='订单'), Environment('甲'), (), (), ((at(3), param.span),))
        graph = quote(info, length=6).graph
        self.assertEqual(links(graph, '键'), [(5, 6)])
        self.assertEqual(links(graph, '绑定'), [(4, 2)])

    def test_repeated_reference_marks_all_candidate_targets_without_guessing(self):
        name = Name(at(3), 'x')
        x, y = Name(at(1), 'x'), Name(at(1), 'y')
        for params, affected in (((x,), [2]), ((x, y), [2, 3])):
            fn = Function(at(0), 'f', params, (Return(at(4), Sequence(at(2), (name, name))),))
            info = Analysis(Program((fn,), root='订单'), Environment('甲'), (), (), ((name.span, at(1)),))
            graph = quote(info, length=5).graph
            self.assertTrue(dict(graph.vertices[0].attributes)['绑定缺口'])
            self.assertEqual([v.id for v in graph.vertices if dict(v.attributes)['使用处缺口']], affected)
            self.assertFalse(links(graph, '绑定'))

    def test_invalid_input(self):
        info = Analysis(Program((Function(at(2), '查', (), ()),), root='订单'), Environment('甲'), (), ())
        for length in (-1, 2, 3.0, True):
            with self.subTest(length=length), self.assertRaises(ValueError):
                quote(info, length=length)
        with self.assertRaises(ValueError):
            quote(replace(info, program=Program(())), length=3)
        with self.assertRaises(ValueError):
            quote(replace(info, diagnostics=(Diagnostic(at(0), 'error', '错'),)), length=3)
