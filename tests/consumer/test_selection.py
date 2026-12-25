import unittest
from dataclasses import FrozenInstanceError, replace

from amoeba_core import analyze
from amoeba_core.flow import Point, ProgramFlow, program_flow
from amoeba_core.selection import Boundary, control_view, project
from amoeba_sdk import (
    Binary,
    Call,
    CallSite,
    Edge,
    Environment,
    Function,
    Graph,
    Literal,
    Program,
    Return,
    Span,
    Vertex,
)


def ids(view):
    return [v.id for v in view.graph.vertices]


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        self.graph = Graph(
            tuple(Vertex(i, (0,), (('值', i),)) for i in (4, 7, 9, 11, 13, 21)),
            tuple(Edge(i, a, b, i, (1, 0), (('类别', kind),)) for i, a, b, kind in (
                (10, 4, 7, 1), (20, 4, 7, 2), (30, 7, 9, 1), (40, 9, 7, 1),
                (50, 7, 11, 1), (60, 9, 13, True),
            )),
            (Span('a', 0, 1), Span('b', 1, 2)),
        )

    def view(self, **filters):
        return project(self.graph, version='v1', relation='test', **filters)

    def test_full_graph_and_parallel_identity(self):
        view = self.view()
        self.assertEqual(view.graph, self.graph)
        self.assertEqual((view.version, view.relation, view.boundary), ('v1', 'test', ()))
        with self.assertRaises(FrozenInstanceError):
            view.version = 'new'
        sub = self.view(vertices=[4, 7, 21])
        self.assertEqual(ids(sub), [4, 7, 21])
        self.assertIs(sub.graph.sources, self.graph.sources)
        self.assertEqual(sub.graph.edges, self.graph.edges[:2])
        self.assertEqual(sub.boundary, (Boundary('out', self.graph.edges[2], 9),
                                        Boundary('in', self.graph.edges[3], 9),
                                        Boundary('out', self.graph.edges[4], 11)))
        one = self.view(edges=[20])
        self.assertEqual(ids(one), [4, 7])
        self.assertEqual(one.graph.edges, self.graph.edges[1:2])
        self.assertEqual(one.boundary, (Boundary('out', self.graph.edges[2], 9),
                                        Boundary('in', self.graph.edges[3], 9),
                                        Boundary('out', self.graph.edges[4], 11)))
        boxed = self.view(edges=[20], black_boxes=[4])
        self.assertEqual(ids(boxed), [4, 7])
        self.assertFalse(boxed.graph.edges)
        self.assertEqual(boxed.boundary, (Boundary('out', self.graph.edges[0], 7),
                                          Boundary('out', self.graph.edges[1], 7), *one.boundary))
        boxed = self.view(edges=[20], edge_types=[2], black_boxes=[4])
        self.assertEqual(boxed.boundary, (Boundary('out', self.graph.edges[1], 7),))

    def test_edge_ids_limit_traversal_but_not_typed_boundaries(self):
        view = self.view(edges=[30], edge_types=[1])
        self.assertEqual(view.graph.edges, self.graph.edges[2:3])
        self.assertEqual(view.boundary, (Boundary('in', self.graph.edges[0], 4),
                                         Boundary('out', self.graph.edges[4], 11)))
        self.assertEqual(ids(self.view(edges=[30], root=9)), [9])

    def test_filtered_distances_paths_and_boxes(self):
        self.assertEqual(ids(self.view(root=4, depth=0)), [4])
        self.assertEqual(ids(self.view(root=4, depth=1)), [4, 7])
        self.assertEqual(ids(self.view(path=(4, 11))), [4, 7, 9, 11])
        self.assertFalse(ids(self.view(path=(11, 4))))
        self.assertFalse(ids(self.view(root=4, depth=1, path=(4, 11))))
        self.assertFalse(ids(self.view(path=(4, 11), black_boxes=[7])))
        box = self.view(root=4, black_boxes=[7], edge_types=[1])
        self.assertEqual(ids(box), [4, 7])
        self.assertEqual(box.gaps, ((7, 'black_box'),))
        self.assertEqual(box.graph.edges, self.graph.edges[:1])
        self.assertEqual([b.edge.id for b in self.view(vertices=[7, 9], edge_types=[1]).boundary], [10, 50])
        self.assertEqual(ids(self.view(edges=[10, 20], edge_types=[2])), [4, 7])

    def test_reject_invalid_filters_before_intersection(self):
        for filters in ({'vertices': [4, True]}, {'edges': [1]}, {'root': 0}, {'depth': 1},
                        {'root': 4, 'depth': -1}, {'root': 4, 'depth': False}, {'path': (4, 99)},
                        {'edge_types': [True]}, {'black_boxes': [8]}):
            with self.subTest(filters=filters), self.assertRaises(ValueError):
                self.view(**filters)


class ControlViewTests(unittest.TestCase):
    def setUp(self):
        span = Span('main.al', 1, 5)
        inner = Span('lib.al', 1, 5)
        fn = Function(span, 'main', (), ())
        lib = Function(inner, 'query', (), ())
        nested = CallSite('query', Call(inner, 'inner', ()), owner=lib)
        points, links = [], []
        for base in (0, 10):
            site = CallSite('main', Call(span, 'query', ()), lib, owner=fn)
            points.extend((
                Point('entry', span, fn, entry=fn),
                Point('loop', span, fn, entry=fn),
                Point('call', span, fn, site, entry=fn),
                Point('function', inner, lib, entry=fn, context=(site,)),
                Point('call', inner, lib, nested, entry=fn, context=(site,)),
                Point('failure', inner, lib, nested, 'unknown_failure', fn, (site,)),
                Point('return', inner, lib, entry=fn, context=(site, nested)),
                Point('resume', inner, lib, nested, entry=fn, context=(site,)),
                Point('return', inner, lib, entry=fn, context=(site,)),
                Point('resume', span, fn, site, entry=fn),
            ))
            links.extend((base + a, base + b) for a, b in (
                (0, 1), (1, 2), (2, 3), (3, 4), (4, 5), (4, 6), (6, 7), (7, 8), (8, 9), (9, 1)))
        graph = Graph(tuple(Vertex(i, (i,)) for i in range(len(points))),
                      tuple(Edge(i, a, b, 0, (a, b)) for i, (a, b) in enumerate(links)),
                      tuple(p.span for p in points))
        self.flow = ProgramFlow('v2', Graph((), (), ()), (), (), graph, tuple(points), ('next',) * len(links))

    def test_control_edge_keeps_both_adjacent_references(self):
        view = control_view(self.flow, call=2, edges=[2])
        edges = self.flow.control.edges
        self.assertEqual(ids(view), [2, 3])
        self.assertEqual(view.graph.edges, edges[2:3])
        self.assertEqual(view.boundary, (Boundary('in', edges[1], 1), Boundary('out', edges[3], 4)))

    def test_concrete_call_and_source_intersections(self):
        view = control_view(self.flow, call=2)
        self.assertEqual(ids(view), list(range(2, 10)))
        self.assertEqual(view.gaps, ((5, 'unknown_failure'),))
        self.assertEqual([b.other for b in view.boundary], [1, 1])
        self.assertEqual(ids(control_view(self.flow, call=4)), [4, 5, 6, 7])
        self.assertEqual(ids(control_view(self.flow, entry=10, module='lib.al')), list(range(13, 19)))
        self.assertEqual(ids(control_view(self.flow, call=2, step=Span('main.al', 0, 6))), [2, 9])
        self.assertFalse(ids(control_view(self.flow, entry=10, call=2)))
        for filters in ({'entry': False}, {'call': 1}, {'black_boxes': [0]}, {'step': 'main.al'}):
            with self.subTest(filters=filters), self.assertRaises(ValueError):
                control_view(self.flow, **filters)

    def test_reused_sdk_call_has_separate_expansions(self):
        span = Span('main.al', 0, 1)
        call = Call(span, 'g', ())
        f = Function(span, 'f', (), (Return(span, Binary(span, call, '+', call)),))
        g = Function(span, 'g', (), (Return(span, Literal(span, 2)),))
        for program, env in ((Program((f, g)), Environment('v1')),
                             (Program((f,)), Environment('v1', frozenset({'g'})))):
            with self.subTest(externals=env.externals):
                flow = program_flow(analyze(program, env), ['f'])
                self.assertIs(flow.control_points[2].site, flow.control_points[6].site)
                self.assertEqual(ids(control_view(flow, call=2)), [2, 3, 4, 5])
                self.assertEqual(ids(control_view(flow, call=6)), [6, 7, 8, 9])
                if env.externals:
                    view = control_view(flow, black_boxes=(2,))
                    self.assertEqual(view.gaps, (
                        (2, 'black_box'), (3, 'external_failure'), (4, 'black_box'), (5, 'unknown_return'),
                        (6, 'black_box'), (7, 'external_failure'), (8, 'black_box'), (9, 'unknown_return'),
                    ))
                else:
                    self.assertEqual(ids(control_view(flow, black_boxes=[2])), [0, 1, 2, 5, 6, 7, 8, 9, 10])

    def test_distinct_bound_sites_with_equal_spans_in_one_entry(self):
        points = list(self.flow.control_points)
        points[10] = replace(points[10], kind='branch')
        flow = replace(self.flow, control_points=tuple(points))
        self.assertEqual(points[2].site, points[12].site)
        self.assertIsNot(points[2].site, points[12].site)
        self.assertEqual(ids(control_view(flow, call=2)), list(range(2, 10)))
        self.assertEqual(ids(control_view(flow, call=12, black_boxes=[2])), list(range(12, 20)))
        self.assertEqual(ids(control_view(flow, call=14, black_boxes=[4])), [14, 15, 16, 17])
        self.assertEqual(ids(control_view(flow, edges=[0], edge_types=[1])), [])

    def test_boxes_remove_all_descendants_without_shortcuts(self):
        self.assertEqual(control_view(self.flow).graph, self.flow.control)
        view = control_view(self.flow, black_boxes=[2])
        self.assertEqual(ids(view), [0, 1, 2, 9, *range(10, 20)])
        self.assertEqual([(b.direction, b.other) for b in view.boundary], [('out', 3), ('in', 8)])
        self.assertFalse(any(e.source == 2 for e in view.graph.edges))
        self.assertFalse(ids(control_view(self.flow, call=4, black_boxes=[2])))
        self.assertEqual(ids(control_view(self.flow, call=2, root=2, depth=1)), [2, 3])
