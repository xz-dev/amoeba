import unittest
from dataclasses import FrozenInstanceError, replace

from amoeba_core.pagination import paginate
from amoeba_core.selection import project
from amoeba_sdk import Edge, Graph, Span, Vertex


def projection(ids, pairs, **scope):
    graph = Graph(
        tuple(Vertex(i, (0,)) for i in ids),
        tuple(Edge(n, a, b, n + 7, (0,)) for n, (a, b) in enumerate(pairs)),
        (Span('source', 1, 3),),
    )
    return project(graph, version='1', relation='flow', **scope)


def points(page):
    return tuple(v.id for v in page.graph.vertices)


class PaginationTests(unittest.TestCase):
    def test_default_chain(self):
        view = projection(range(21), ((i, i + 1) for i in range(20)))
        first, last = paginate(view)
        self.assertEqual(points(first), tuple(range(20)))
        self.assertEqual(points(last), (19, 20))
        self.assertEqual(first.graph.edges, view.graph.edges[:19])
        self.assertIs(last.graph.edges[0], view.graph.edges[19])
        self.assertIs(first.graph.vertices[-1], last.graph.vertices[0])
        self.assertIs(last.graph.sources, view.graph.sources)
        with self.assertRaises(FrozenInstanceError):
            first.boundary = ()

    def test_parallel_conditions_and_off(self):
        view = projection([5, 9], [(5, 9)] * 33)
        first, last = paginate(view)
        self.assertEqual([e.condition for e in first.graph.edges], list(range(7, 39)))
        self.assertEqual(last.graph.edges, (Edge(32, 5, 9, 39, (0,)),))
        whole, = paginate(view, budget=None)
        self.assertEqual(whole.graph, view.graph)

    def test_large_group_fanout(self):
        view = projection(range(4001), ((0, i) for i in range(1, 4001)))
        pages = paginate(view, groups=dict.fromkeys(range(4001), 'dispatch'))
        self.assertEqual(len(pages), 211)
        for n, page in enumerate(pages):
            start = 19 * n
            self.assertEqual(points(page), (0, *range(start + 1, min(start + 20, 4001))))
            self.assertEqual(page.graph.edges, view.graph.edges[start:start + 19])

    def test_local_boundaries_charge_both_budgets(self):
        view = projection(range(3), [(0, 1), (1, 2)], vertices=[1])
        for budget in ((2, 2), (3, 1)):
            left, right = paginate(view, budget=budget)
            for i, page in enumerate((left, right)):
                self.assertEqual(points(page), (1,))
                self.assertEqual(page.graph.edges, ())
                self.assertIs(page.boundary[0], view.boundary[i])
            self.assertEqual(left.boundary[0].direction, 'in')
            self.assertEqual(right.boundary[0].direction, 'out')
        whole, = paginate(view, budget=(3, 2))
        self.assertEqual(whole.boundary, view.boundary)
        with self.assertRaises(ValueError):
            paginate(view, budget=(1, 1))

    def test_box_other_is_visible_but_not_an_internal_endpoint(self):
        view = projection([4, 8], [(4, 8)], black_boxes=[4])
        box, other = paginate(view, budget=(2, 1))
        self.assertEqual(points(box), (4,))
        self.assertIs(box.boundary[0], view.boundary[0])
        self.assertEqual(points(other), (8,))
        self.assertFalse(box.graph.edges or other.graph.edges or other.boundary)
        incoming = replace(view.boundary[0], direction='in', other=4)
        target, source = paginate(replace(view, boundary=(incoming,)), budget=(2, 1))
        self.assertEqual(points(target), (8,))
        self.assertIs(target.boundary[0], incoming)
        self.assertEqual(points(source), (4,))

    def test_minimum_units_and_invalid_budgets(self):
        self.assertEqual(paginate(projection([], []), budget=(0, 0)), ())
        single = projection([3], [])
        self.assertEqual(points(paginate(single, budget=(1, 0))[0]), (3,))
        loop = projection([3], [(3, 3)])
        self.assertEqual(paginate(loop, budget=(1, 1))[0].graph, loop.graph)
        for budget in ((0, 1), (-1, 2), (1, -1), (True, 1), (1, False), (1.0, 1),
                       (1,), (1, 2, 3), [1, 2], 2):
            with self.subTest(budget=budget), self.assertRaises(ValueError):
                paginate(single, budget=budget)
        with self.assertRaises(ValueError):
            paginate(loop, budget=(1, 0))
        with self.assertRaises(ValueError):
            paginate(projection([3, 5], [(3, 5)]), budget=(1, 1))

    def test_partial_groups_move_intact_to_fresh_page(self):
        view = projection(range(6), [(0, 2), (1, 3), (3, 4)])
        groups = {0: 'a', 2: 'a', 1: 'b', 3: 'b', 4: 'b'}
        first, last = paginate(view, budget=(4, 3), groups=groups)
        self.assertEqual(points(first), (0, 2))
        self.assertEqual(points(last), (1, 3, 4, 5))
        self.assertEqual(last.graph.edges, view.graph.edges[1:])
        self.assertEqual(len(paginate(view, budget=(6, 3), groups=groups)), 1)

    def test_links_between_singleton_groups_need_no_extra_page(self):
        view = projection([1, 2, 3], [(1, 2), (2, 3)])
        groups = {1: 'a', 2: 'b'}
        first, last = paginate(view, budget=(2, 1), groups=groups)
        self.assertEqual(points(first), (1, 2))
        self.assertEqual(points(last), (2, 3))
        self.assertEqual(first.graph.edges + last.graph.edges, view.graph.edges)

    def test_cycle_by_source_then_id_independent_of_input_order(self):
        sources = (Span('z', 0, 1), Span('a', 2, 3))
        vertices = (Vertex(1, (0,)), Vertex(2, (1,)), Vertex(3, (1,)))
        edges = (Edge(1, 1, 2, 10, (0,)), Edge(7, 2, 3, 20, (1,)), Edge(4, 3, 1, 30, (1,)))
        view = project(Graph(vertices, edges, sources), version='1', relation='flow')
        pages = paginate(view, budget=(2, 1))
        self.assertEqual([points(p) for p in pages], [(3, 1), (2, 3), (2, 1)])
        self.assertEqual([p.graph.edges for p in pages], [(edges[2],), (edges[1],), (edges[0],)])
        for page in pages:
            self.assertIs(page.graph.sources, sources)
        self.assertEqual(pages, paginate(view, budget=(2, 1)))
        reversed_graph = Graph(vertices[::-1], edges[::-1], sources)
        self.assertEqual(pages, paginate(replace(view, graph=reversed_graph), budget=(2, 1)))
