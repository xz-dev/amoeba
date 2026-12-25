"""Exercise display-only correspondences without a Mermaid renderer."""

import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from amoeba_core.selection import project
from amoeba_pages import Diagram, export
from amoeba_sdk import Edge, Graph, Span, Vertex


class ComparisonsTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        graph = Graph(tuple(Vertex(i, (0,)) for i in range(7)),
                      (Edge(10, 0, 1, 3, (0,)), Edge(11, 1, 2, 4, (0,)),
                       Edge(12, 3, 4, 5, (0,)), Edge(13, 4, 6, 6, (0,))),
                      (Span('main.al', 1, 3), Span('match.al', 4, 7)))
        view = project(graph, version='v1', relation='control', vertices=range(1, 6))
        self.base = Diagram('flow', '流程', view, '控制转移')
        self.pairs = ((Edge(21, 1, 4, 0, (1,)), '同出口'),
                      (Edge(20, 2, 3, 0, (1,)), '同入口'))
        self.shown = replace(self.base, comparisons=self.pairs)

    def dump(self, name, diagram, budget):
        pages = []

        def render(graph, *, boundary, labels, edge_labels, **extra):
            comparisons = extra.get('comparisons', ())
            self.assertEqual(set(extra), {'comparisons'} if comparisons else set())
            self.assertIsInstance(comparisons, tuple)
            self.assertIs(graph.sources, self.base.view.graph.sources)
            pages.append((graph, boundary, comparisons))
            return repr(pages[-1])

        folder = self.root / name
        export(folder, [diagram], render=render, budget=budget)
        return pages, {p.name: p.read_bytes() for p in folder.iterdir()}

    def test_same_page_does_not_connect_components(self):
        original = self.base.view.graph
        pages, files = self.dump('shown', self.shown, None)
        (graph, _, comparisons), = pages
        self.assertIs(self.shown.view.graph, original)
        self.assertEqual(graph.edges, original.edges)
        self.assertEqual(comparisons, self.pairs[::-1])
        for g in (original, graph):
            reachable = project(g, version='v1', relation='control', root=1)
            self.assertEqual({v.id for v in reachable.graph.vertices}, {1, 2})
        index = files['index.md'].decode()
        self.assertIn('候选对照 20：点 2 与 点 3，同入口；来源：match.al:4–7', index)
        self.assertIn('没有执行方向', index)
        self.assertIn('边 11：点 1 → 点 2，条件 4', index)

    def test_cross_page_budget_order_and_removal(self):
        budget = (2, 1)
        _, before = self.dump('before', self.base, budget)
        pages, files = self.dump('shown', self.shown, budget)
        reversed_pairs = replace(self.shown, comparisons=self.pairs[::-1])
        self.assertEqual(files, self.dump('reversed', reversed_pairs, budget)[1])
        hidden = replace(self.shown, comparisons=())
        self.assertEqual(before, self.dump('hidden', hidden, budget)[1])
        vertices, edges, refs, pairs = set(), [], [], []
        for graph, boundary, comparisons in pages:
            local = {v.id for v in graph.vertices}
            self.assertLessEqual(len(local) + len(boundary), 2)
            self.assertLessEqual(len(graph.edges) + len(boundary) + len(comparisons), 1)
            for edge, _ in comparisons:
                self.assertEqual(local, {edge.source, edge.target})
            vertices.update(local)
            edges.extend(graph.edges)
            refs.extend(boundary)
            pairs.extend(comparisons)
        self.assertEqual(vertices, set(range(1, 6)))
        self.assertCountEqual(edges, self.base.view.graph.edges)
        self.assertCountEqual(refs, [(b.direction, b.edge) for b in self.base.view.boundary])
        self.assertEqual(pairs, list(self.pairs[::-1]))
        index = files['index.md'].decode()
        self.assertIn('边界（入）：边 10', index)
        self.assertIn('边界（出）：边 13', index)
        self.assertIn('候选对照 20：[点 2](#flow-1-v2) 与 [点 3](#flow-1-v3)', index)
        self.assertIn('2 点、1 边（含 0 个边界引用、1 条候选对照）', index)

    def test_invalid_comparisons(self):
        edge, note = self.pairs[0]
        for i in (10, 11, 20):
            with self.subTest(i=i), self.assertRaisesRegex(ValueError, f'conflicting.*{i}'):
                pairs = ((replace(edge, id=i), note), self.pairs[1])
                self.dump('invalid', replace(self.base, comparisons=pairs), None)
        for pair in [(edge, '  '), (replace(edge, source=0), note),
                     (replace(edge, target=6), note), (replace(edge, origins=(2,)), note)]:
            with self.subTest(pair=pair), self.assertRaises(ValueError):
                self.dump('invalid', replace(self.base, comparisons=(pair,)), None)
        self.assertFalse((self.root / 'invalid').exists())
