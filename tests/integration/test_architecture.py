"""Architecture queries operate on selected dependencies, not execution order."""

import unittest
from pathlib import Path

from amoeba_core import analyze, simulate
from amoeba_frontend import parse
from amoeba_sdk import Edge, Environment, Graph, Span, Vertex

LIBRARY = Path(__file__).resolve().parents[2] / 'packages/core/amoeba_core/graph.al'


def graph(*pairs):
    return Graph(tuple(Vertex(i, (0,)) for i in range(1, 6)),
                 tuple(Edge(i, a, b, i, (0,), (('证据', i),))
                       for i, (a, b) in enumerate(pairs, 10)),
                 (Span('subject.al', 1, 2),))


def ids(path):
    return [edge['编号'] for edge in path]


class Architecture(unittest.TestCase):
    def run_query(self, subject, via=None, complete=True, entry=1, target=5, invalid=False):
        source = '构图(顶点=图.顶点,边=图.边.接上(元素={编号=99,起点=1,终点=9}))' if invalid else '图'
        args = f'图={source},入口=入口,目标=目标,完整=完整'
        call = f'查依赖({args})' if via is None else f'查中介({args},中介号={via})'
        wrapper = '测试(图,入口,目标,完整){结果=' + call + ' return {结果,图}}'
        program, errors = parse(LIBRARY.read_text() + '\n' + wrapper, 'graph.al')
        self.assertEqual(errors, ())
        info = analyze(program, Environment('test', frozenset()))
        self.assertEqual(info.diagnostics, ())
        return simulate(info, '测试', (subject, entry, target, complete), ())

    def query(self, subject, via=None, complete=True, **options):
        run = self.run_query(subject, via, complete, **options)
        self.assertIsNone(run.error)
        self.assertEqual(run.events, ())
        self.assertEqual(ids(run.result['图']['顶点']), [v.id for v in subject.vertices])
        self.assertEqual(ids(run.result['图']['边']), [e.id for e in subject.edges])
        return run.result['结果']

    def test_complete_requires_boolean(self):
        subject = graph((1, 2), (2, 3))
        for via in (None, [2]):
            for complete in (1, 2):
                with self.subTest(via=via, complete=complete):
                    run = self.run_query(subject, via, complete, target=3)
                    self.assertIsNone(run.result)
                    self.assertEqual(run.error.code, 'parameter_type')

    def test_parallel_direct_edges_survive_incomplete_scope(self):
        subject = graph((1, 5), (1, 2), (1, 5), (2, 5))
        result = self.query(subject, complete=False)
        self.assertTrue(result['有效'] and result['可达'])
        self.assertFalse(result['无直连'] or result['不可达'])
        self.assertEqual(ids(result['直连']), [10, 12])
        self.assertEqual(result['路径'], [{'编号': 10, '起点': 1, '终点': 5, '条件': 10,
                                        '来源': [0], '属性': {'证据': 10}}])
        check = self.query(subject, [2], complete=False)
        self.assertEqual(check['绕行'], result['路径'])
        self.assertFalse(check['必经'])

    def test_indirect_bypass_and_multiple_allowed_instances(self):
        subject = graph((1, 2), (2, 5), (1, 3), (3, 4), (4, 5))
        check = self.query(subject, [2], complete=False)
        self.assertEqual(ids(check['路径']), [10, 11])
        self.assertEqual(ids(check['绕行']), [12, 13, 14])
        self.assertFalse(check['必经'])
        for complete in (True, False):
            check = self.query(subject, [2, 3], complete)
            self.assertTrue(check['有效'] and check['可达'])
            self.assertEqual(check['绕行'], [])
            self.assertIs(check['必经'], complete)
            result = self.query(subject, complete=complete)
            self.assertEqual(result['直连'], [])
            self.assertIs(result['无直连'], complete)
            self.assertFalse(result['不可达'])
            self.assertEqual(ids(result['路径']), [10, 11])

    def test_unreachable_never_proves_mediation(self):
        subject = graph((1, 2), (5, 2))
        for complete in (True, False):
            self.assertEqual(self.query(subject, complete=complete),
                             {'有效': True, '直连': [], '可达': False, '路径': [],
                              '无直连': complete, '不可达': complete})
            self.assertEqual(self.query(subject, [2], complete),
                             {'有效': True, '可达': False, '路径': [], '绕行': [], '必经': False})

    def test_invalid_graph_endpoints_and_mediators(self):
        subject = graph((1, 2), (2, 5))
        for options in ({'entry': 9}, {'target': 9}, {'entry': 5}, {'invalid': True}):
            for via in (None, [2]):
                self.assertFalse(any(self.query(subject, via, **options).values()))
        for via in ([], [2, 9], [1], [5]):
            self.assertFalse(any(self.query(subject, via).values()))
