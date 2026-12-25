"""Graph arguments and reference-preserving sequence construction."""

import unittest
from dataclasses import replace

from amoeba_core import analyze, simulate
from amoeba_frontend import parse
from amoeba_sdk import Edge, Environment, Graph, Literal, Span, Vertex

SOURCE = Span('source.al', 0, 1)
GRAPH = Graph((Vertex(1, (0,)),), (Edge(2, 1, 1, 3, (0,)),), (SOURCE,))
ENV = Environment('v', frozenset({'读'}))


def program(text):
    parsed, errors = parse(text, 'graph.al')
    if errors:
        raise AssertionError(errors)
    return parsed


def run(text, *args, responses=(), **options):
    return simulate(analyze(program(text), ENV), '入口', args, responses, **options)


class GraphValues(unittest.TestCase):
    def test_identity_is_local_to_one_run(self):
        info = analyze(program('''入口(甲,乙){
            for 边 in 甲.边 { 边.条件=边.条件+1 }
            for 边 in 乙.边 { return 边.条件 }
            return 0
        }'''), ENV)
        for other, expected in ((GRAPH, 4), (replace(GRAPH), 3), (GRAPH, 4)):
            self.assertEqual(simulate(info, '入口', (GRAPH, other), ()).result, expected)
        self.assertEqual(GRAPH.edges[0].condition, 3)

    def test_graph_expression_ticks_once_per_identity(self):
        empty = Graph((), (), ())
        text = '入口(甲,乙){return 1}'
        self.assertEqual(run(text, empty, empty, max_steps=5).result, 1)
        self.assertEqual(run(text, empty, replace(empty), max_steps=5).error.code, 'step_limit')
        self.assertEqual(run(text, empty, empty, max_steps=4).error.code, 'step_limit')

    def test_entry_rejects_expressions_and_host_values(self):
        for invalid in (Literal(SOURCE, 1), GRAPH.expression(SOURCE), {}, [], object(), -1):
            self.assertEqual(run('入口(甲){return 甲}', invalid).error.code, 'expected_nat')
        self.assertEqual(run('入口(甲){return 甲+1}', GRAPH).error.code, 'expected_nat')
        self.assertEqual(run('入口(甲){return 甲}', GRAPH, GRAPH).error.code, 'arity_mismatch')

    def test_append_keeps_old_and_new_references_and_duplicates(self):
        result = run('''入口(图){
            新={编号=4}
            合=图.顶点.接上(元素=新)
            双=合.接上(元素=新)
            for 点 in 双 { 点.编号=点.编号+1 }
            return {旧=图.顶点,合,双,新}
        }''', GRAPH)
        old, new = {'编号': 2, '来源': [0], '属性': {}}, {'编号': 6}
        self.assertEqual(result.result, {'旧': [old], '合': [old, new], '双': [old, new, new], '新': new})

    def test_readonly_input_and_explicit_deep_clone(self):
        text = '''入口(图){
            readonly 图
            合=图.边.接上(元素={条件=5})
            clone 副本=合
            for 边 in 副本 { 边.条件=9 }
            for 边 in 图.边 { return 边.条件 }
            return 0
        }'''
        self.assertEqual(run(text, GRAPH).result, 3)
        self.assertEqual(run(text.replace('in 副本', 'in 合'), GRAPH).error.code, 'readonly')

    def test_keys_and_arity_precede_effects(self):
        for args, code in [('值=读()', 'unknown_argument'), ('元素=读(),值=读()', 'unknown_argument'),
                           ('', 'arity_mismatch')]:
            result = run(f'入口(图){{return 图.边.接上({args})}}', GRAPH, responses=('S',))
            self.assertEqual(result.error.code, code)
            self.assertEqual(result.events, ())
        result = run('入口(图){return 图.边.接上(元素=读())}', Graph((), (), ()), responses=('S', 'T'))
        self.assertEqual(result.result, ['S'])
        self.assertEqual(len(result.events), 1)

    def test_sdk_positional_call(self):
        parsed = program('入口(图){return 图.边.接上(元素=1)}')
        fn, = parsed.functions
        ret, = fn.body
        positional = replace(ret.value, keys=())
        fn = replace(fn, body=(replace(ret, value=positional),))
        info = analyze(replace(parsed, functions=(fn,)), ENV)
        self.assertEqual(simulate(info, '入口', (Graph((), (), ()),), ()).result, [1])

    def test_only_final_sequence_member_is_special(self):
        text = '入口(){接上(值){return 值+1} 对象={接上} return 对象.接上(值=2)}'
        self.assertEqual(run(text).result, 3)
        for name in ('图.接上', '图.边.接上.其他', '图.边.其他'):
            result = run(f'入口(图){{return {name}(元素=读())}}', GRAPH)
            self.assertEqual(result.error.code, 'unresolved_field')
            self.assertEqual(result.events, ())
