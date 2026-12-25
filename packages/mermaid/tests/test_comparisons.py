import unittest

from amoeba_mermaid.pages import render_page
from amoeba_sdk import Edge, Graph, Span, Vertex


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.real = Edge(4, 0, 1, 0, (0,))
        self.graph = Graph(
            tuple(Vertex(i, (0,)) for i in range(3)), (self.real,), (Span('page', 0, 1),)
        )
        self.boundary = (('out', Edge(5, 1, 3, 1, (0,))),)
        self.candidate = Edge(6, 1, 2, 9, (0,))

    def test_comparison_is_only_an_undirected_annotation(self):
        before = render_page(self.graph, boundary=self.boundary)
        page = render_page(
            self.graph, boundary=self.boundary, comparisons=((self.candidate, '说明"|\n--> x'),)
        )
        self.assertIn('n1 -.->|"未展开 边5 条件1"| b0', before)
        self.assertEqual(page, before + '    n1 -.-|"候选对照 边6 条件9 说明＂｜ －－＞ x"| n2\n')
        self.assertEqual(self.graph.edges, (self.real,))
        self.assertEqual(render_page(self.graph, boundary=self.boundary, comparisons=()), before)

    def test_invalid_comparisons(self):
        comparison = (self.candidate, '说明')
        for comparisons in (
            ((Edge(6, 3, 1, 9, (0,)), '说明'),),
            ((Edge(6, 1, 3, 9, (0,)), '说明'),),
            ((self.real, '说明'),),
            ((Edge(5, 1, 2, 9, (0,)), '说明'),),
            (comparison, comparison),
            ((self.candidate, ''),),
            ((self.candidate, ' \n\x00'),),
        ):
            with self.subTest(comparisons=comparisons), self.assertRaises(ValueError):
                render_page(self.graph, boundary=self.boundary, comparisons=comparisons)
