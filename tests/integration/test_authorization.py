import runpy
import unittest
from dataclasses import replace
from pathlib import Path

from amoeba_core import simulate
from amoeba_core.structure import Query, prove
from amoeba_core.verify_structure import verify
from amoeba_sdk import Edge, Graph, Span, Vertex
from amoeba_session import capture

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / 'examples/graph/authorization.al'


class Authorization(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.info = capture(EXAMPLE, root=ROOT).analysis('查授权')

    def check_query(self, query, status):
        certificate = prove(query)
        self.assertTrue(verify(query, certificate))
        self.assertEqual(certificate.status, status)
        entries = Graph(tuple(Vertex(i, (0,)) for i in query.entries), (), (Span('entries', 0, 1),))
        self.assertEqual(self.info.diagnostics, ())
        run = simulate(self.info, '查授权', (query.graph, entries, query.target, query.cut), ())
        self.assertIsNone(run.error)
        self.assertEqual(run.events, ())
        result = run.result
        self.assertEqual(result['有效'], status != 'unknown')
        self.assertEqual(result['必经'], status == 'mandatory')
        if status != 'unknown':
            self.assertEqual(bool(result['原查']['见证']), status != 'unreachable')
        self.assertEqual(result['复查']['有效'], status in ('mandatory', 'bypass'))
        self.assertEqual(bool(result['复查']['见证']), status == 'bypass')
        if certificate.path:
            search = result['复查' if status == 'bypass' else '原查']
            paths = [tuple(e['编号'] for e in item['路径']) for item in search['见证']]
            self.assertIn(certificate.path, paths)
        return result

    def test_cases(self):
        query = runpy.run_path(str(EXAMPLE.with_suffix('.py')))['query']
        for case, status in [('normal', 'mandatory'), ('failure', 'bypass'),
                             ('unreachable', 'unreachable'), ('missing', 'unknown')]:
            with self.subTest(case=case):
                self.check_query(query(case), status)

    def test_parallel_failure_keeps_rejection(self):
        vertices = tuple(Vertex(i, (0,)) for i in range(5))
        edges = (Edge(10, 0, 2, 0, (0,)), Edge(11, 1, 2, 0, (0,)),
                 Edge(12, 2, 3, 1, (0,)), Edge(13, 2, 4, 2, (1,)))
        graph = Graph(vertices, edges, (Span('auth', 0, 1), Span('auth', 2, 3)))
        normal = Query(graph, 'v1', 'control', 'all', 'mandatory_edge', (0, 1), 3, 12)
        self.check_query(normal, 'mandatory')
        self.check_query(replace(normal, cut=99), 'unknown')
        self.check_query(replace(normal, entries=()), 'unknown')
        self.check_query(replace(normal, entries=(0, 99)), 'unknown')
        extra = replace(edges[-1], id=14, target=3)
        changed = replace(graph, edges=edges + (extra,))
        result = self.check_query(replace(normal, graph=changed), 'bypass')
        witnesses = result['复查']['见证']
        self.assertCountEqual([w['入口'] for w in witnesses], [0, 1])
        for witness in witnesses:
            self.assertEqual(witness['路径'][-1], {'编号': 14, '起点': 2, '终点': 3,
                                                  '条件': 2, '来源': [1], '属性': {}})
