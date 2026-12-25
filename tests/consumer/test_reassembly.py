import unittest
from dataclasses import replace

from amoeba_core.pagination import Page, paginate, reassemble
from amoeba_core.selection import project
from amoeba_core.structure import Query, prove
from amoeba_sdk import Edge, Graph, Span, Vertex


def view(pairs, **scope):
    graph = Graph(
        tuple(Vertex(i, (0,), (('flag', True),)) for i in (3, 2, 1, 0)),
        tuple(Edge(10 - n, a, b, n, (1,), (('flag', 1),)) for n, (a, b) in enumerate(pairs)),
        (Span('a', 1, 2), Span('b', 3, 4)),
    )
    return project(graph, version='v', relation='flow', **scope)


class ReassemblyTests(unittest.TestCase):
    def test_cross_page_cycle(self):
        original = view([(1, 2), (2, 3), (3, 1)])
        pages = paginate(original, budget=(2, 1))
        restored = reassemble(original, reversed(pages))

        def status(graph):
            return prove(Query(graph, 'v', 'flow', 'all', 'order')).status

        self.assertEqual(status(original.graph), 'cycle')
        for page in pages:
            self.assertEqual(status(page.graph), 'topological')
        self.assertEqual(status(restored.graph), 'cycle')
        self.assertEqual(restored, original)

    def test_parallel_loop_isolate_and_boundaries(self):
        original = view([(1, 2), (1, 2), (1, 1), (0, 1), (2, 1)],
                        vertices=[1, 2, 3], black_boxes=[2])
        pages = paginate(original, budget=(2, 1))
        copies = [replace(p, graph=Graph(tuple(map(replace, p.graph.vertices)),
                                         tuple(map(replace, p.graph.edges)), p.graph.sources),
                          boundary=tuple(map(replace, p.boundary))) for p in pages]
        restored = reassemble(original, reversed(copies))
        self.assertEqual(restored, original)
        self.assertIsNot(restored.graph.vertices[0], original.graph.vertices[0])
        self.assertIsNot(restored.graph.edges[0], original.graph.edges[0])
        self.assertIsNot(restored.boundary[0], original.boundary[0])
        for i, page in enumerate(pages):
            with self.assertRaises(ValueError):
                reassemble(original, pages[:i] + pages[i+1:])
            if page.boundary or page.graph.edges:
                with self.assertRaises(ValueError):
                    reassemble(original, (*pages, page))
        empty = view([], vertices=[])
        self.assertEqual(reassemble(empty, paginate(empty)), empty)

    def test_damaged_contents(self):
        original = view([(1, 2), (2, 1), (0, 1)], vertices=[1, 2])
        border, first, second = paginate(original, budget=(2, 1))
        graph = first.graph
        edge, = graph.edges
        a, b = graph.vertices
        for bad in (replace(edge, condition=99), replace(edge, source=edge.target, target=edge.source),
                    replace(edge, origins=(0,)), replace(edge, attributes=(('flag', True),)),
                    replace(edge, id=99)):
            with self.assertRaises(ValueError):
                reassemble(original, [border, replace(first, graph=replace(graph, edges=(bad,))), second])
        for bad in (replace(graph, vertices=(replace(a, attributes=(('flag', 1),)), b)),
                    replace(graph, sources=graph.sources[::-1])):
            with self.assertRaises(ValueError):
                reassemble(original, [border, second, replace(first, graph=bad)])
        ref, = border.boundary
        for bad in (replace(ref, direction='out'), replace(ref, other=False),
                    replace(ref, edge=replace(ref.edge, condition=99))):
            with self.assertRaises(ValueError):
                reassemble(original, [replace(border, boundary=(bad,)), first, second])
        with self.assertRaises(ValueError):
            reassemble(original, [replace(border, graph=replace(border.graph, vertices=(b,))), first, second])

    def test_invalid_boundary_direction(self):
        original = view([(1, 2)], vertices=[1])
        page, = paginate(original)
        ref, = page.boundary
        damaged = replace(page, boundary=(replace(ref, direction='maybe'),))
        with self.assertRaisesRegex(ValueError, '^invalid boundary$'):
            reassemble(original, [damaged])

    def test_unbound_and_mixed_pages(self):
        original = view([(1, 2), (2, 1)], vertices=[1, 2])
        first, last = paginate(original, budget=(2, 1))
        with self.assertRaises(ValueError):
            reassemble(original, [first, Page(last.graph, last.boundary)])
        for other in (replace(original, version='b'), replace(original, relation='call'),
                      replace(original, gaps=((1, 'unknown'),)),
                      replace(original, selection=replace(original.selection, vertices=None)),
                      replace(original, selection=replace(original.selection, vertices=frozenset([True, 2])))):
            with self.assertRaises(ValueError):
                reassemble(original, [first, paginate(other, budget=(2, 1))[1]])
