import runpy
import unittest
from dataclasses import replace
from pathlib import Path

from amoeba_core.structure import prove
from amoeba_core.verify_structure import verify

query = runpy.run_path('examples/graph/authorization.py')['query']


class Authorization(unittest.TestCase):
    def check_case(self, case, status, vertices, edges):
        question = query(case)
        self.assertEqual((question.version, question.relation, question.selection),
                         ('authorization-v1', '手写有向图', '全图，全部条件边'))
        self.assertEqual((question.kind, question.entries, question.target, question.cut),
                         ('mandatory_edge', (0,), 2, 11))
        graph = question.graph
        self.assertEqual(tuple(v.id for v in graph.vertices), vertices)
        self.assertEqual(tuple((e.id, e.source, e.target, e.condition) for e in graph.edges), edges)
        names = ('入口', '检查', '付款', '拒绝')
        conditions = ('无条件', '授权成功', '授权失败')
        labels = [f'{v} {names[v]}' for v in vertices]
        labels.extend(f'{i} {names[a]} → {names[b]}（{conditions[c]}）' for i, a, b, c in edges)
        source = Path('examples/graph/authorization.py')
        text = source.read_text(encoding='utf-8')
        for item, label in zip((*graph.vertices, *graph.edges), labels, strict=True):
            origin, = item.origins
            span = graph.sources[origin]
            self.assertEqual(Path(span.source).resolve(), source.resolve())
            self.assertEqual(text[span.start:span.end], label)
        result = prove(question)
        self.assertEqual(result.status, status)
        self.assertTrue(verify(question, result))
        return result

    def test_normal(self):
        result = self.check_case('normal', 'mandatory', (0, 1, 2, 3),
                                 ((10, 0, 1, 0), (11, 1, 2, 1), (12, 1, 3, 2)))
        self.assertEqual(result.path, (10, 11))
        self.assertEqual(set(result.closed), {0, 1, 3})
        self.assertFalse(verify(query('failure'), result))

    def test_failure(self):
        result = self.check_case('failure', 'bypass', (0, 1, 2, 3),
                                 ((10, 0, 1, 0), (11, 1, 2, 1), (12, 1, 2, 2)))
        self.assertEqual(result.path, (10, 12))
        check = replace(query('failure'), kind='mandatory_vertex', cut=1)
        certificate = prove(check)
        self.assertEqual(certificate.status, 'mandatory')
        self.assertTrue(verify(check, certificate))

    def test_unreachable(self):
        result = self.check_case('unreachable', 'unreachable', (0, 1, 2, 3),
                                 ((11, 1, 2, 1), (12, 1, 3, 2)))
        self.assertEqual(result.closed, (0,))

    def test_missing(self):
        self.check_case('missing', 'unknown', (1, 2, 3), ((11, 1, 2, 1), (12, 1, 3, 2)))
