import unittest
from dataclasses import replace

from amoeba_core.structure import Certificate, Query
from amoeba_core.verify_structure import verify
from amoeba_sdk import Edge, Graph, Span, Vertex

GRAPH = Graph(
    (Vertex(0, (0,), (('active', True),)), Vertex(1, (0,)), Vertex(2, (1,)), Vertex(3, (1,))),
    (Edge(0, 0, 1, 0, (0,)), Edge(1, 1, 2, 1, (1,)), Edge(4, 1, 2, 0, (0,), (('ok', 1),))),
    (Span('a', 0, 1), Span('b', 1, 2)),
)
PATH = Query(GRAPH, 'v1', 'flow', 'all', 'path', (0,), 2, assumptions=('static',))


class VerifyStructureTests(unittest.TestCase):
    def test_parallel_bypass_missing_from_consistent_snapshot(self):
        q = replace(PATH, kind='mandatory_edge', cut=1)
        partial = replace(q, graph=replace(GRAPH, edges=GRAPH.edges[:2]))
        proof = Certificate(partial, 'mandatory', path=(0, 1), closed=(0, 1))
        self.assertTrue(verify(partial, proof))
        self.assertFalse(verify(q, proof))
        self.assertFalse(verify(q, replace(proof, query=q)))
        self.assertTrue(verify(q, Certificate(q, 'bypass', path=(0, 4))))
        self.assertFalse(verify(q, Certificate(q, 'bypass', path=(0, 1))))
        self.assertFalse(verify(partial, replace(proof, path=())))

    def test_complete_query_binding(self):
        edge = GRAPH.edges[-1]
        for changes in ({'id': 8}, {'source': 2, 'target': 1}, {'condition': 1},
                        {'origins': (1,)}, {'attributes': (('ok', True),)}):
            graph = replace(GRAPH, edges=(*GRAPH.edges[:2], replace(edge, **changes)))
            self.assertFalse(verify(PATH, Certificate(replace(PATH, graph=graph), 'reachable', (0, 1))))
        vertex = replace(GRAPH.vertices[0], attributes=(('active', 1),))
        for changes in (
            {'graph': replace(GRAPH, vertices=(vertex, *GRAPH.vertices[1:]))},
            {'graph': replace(GRAPH, sources=GRAPH.sources[::-1])},
            {'version': 'v2'}, {'relation': 'call'}, {'selection': 'page'}, {'assumptions': ()},
            {'gaps': ('exit',)}, {'entries': (0, 1)}, {'target': 1}, {'kind': 'impact'},
        ):
            self.assertFalse(verify(PATH, Certificate(replace(PATH, **changes), 'reachable', (0, 1))))

    def test_paths_and_unused_evidence(self):
        for path in ((0, 1), (0, 4)):
            self.assertTrue(verify(PATH, Certificate(PATH, 'reachable', path)))
        for path in ((), (1,), (1, 0), (0, 0, 1), (0, 7), (0, True), (0, 1.0)):
            self.assertFalse(verify(PATH, Certificate(PATH, 'reachable', path)))
        for extra in ({'closed': (0,)}, {'order': (0,)}, {'routes': ((0, (0, 1)),)}):
            self.assertFalse(verify(PATH, Certificate(PATH, 'reachable', (0, 1), **extra)))
        q = replace(PATH, entries=(2, 3))
        self.assertTrue(verify(q, Certificate(q, 'reachable')))

    def test_unreachable_requires_all_entries_and_successors(self):
        for kind, cut in (('path', None), ('mandatory_edge', 0), ('mandatory_vertex', 1)):
            q = replace(PATH, kind=kind, cut=cut, entries=(1, 0), target=3)
            self.assertTrue(verify(q, Certificate(q, 'unreachable', closed=(2, 1, 0))))
            for closed in ((0, 1), (1, 2), (0, 1, 2, 3), (0, 1, 2, 9), (0, True, 2)):
                self.assertFalse(verify(q, Certificate(q, 'unreachable', closed=closed)))
            self.assertFalse(verify(q, Certificate(q, 'mandatory', closed=(0,))))

    def test_vertex_removal_including_endpoints(self):
        for cut, closed in ((0, ()), (1, (0,)), (2, (0, 1))):
            q = replace(PATH, kind='mandatory_vertex', cut=cut)
            self.assertTrue(verify(q, Certificate(q, 'mandatory', (0, 1), closed)))
            self.assertFalse(verify(q, Certificate(q, 'mandatory', (0, 1), (*closed, cut))))
            self.assertFalse(verify(q, Certificate(q, 'bypass', (0, 4))))
        q = replace(q, entries=(2,))
        self.assertTrue(verify(q, Certificate(q, 'mandatory', closed=(0, 1))))
        self.assertFalse(verify(q, Certificate(q, 'bypass')))
        q = replace(q, cut=3)
        self.assertTrue(verify(q, Certificate(q, 'bypass')))

    def test_unknown_only_for_missing_references_or_no_entries(self):
        for q in (replace(PATH, entries=()), replace(PATH, entries=(0, 7)), replace(PATH, target=9),
                  replace(PATH, kind='mandatory_vertex', cut=4), replace(PATH, kind='mandatory_edge', cut=2)):
            self.assertTrue(verify(q, Certificate(q, 'unknown')))
            self.assertFalse(verify(q, Certificate(q, 'unknown', (0, 1))))
            self.assertFalse(verify(q, Certificate(q, 'reachable', (0, 1))))
        self.assertFalse(verify(PATH, Certificate(PATH, 'unknown')))

    def test_order_and_cycle(self):
        q = replace(PATH, kind='order', entries=(), target=None)
        self.assertTrue(verify(q, Certificate(q, 'topological', order=(3, 0, 1, 2))))
        for order in ((0, 1, 2), (0, 1, 2, 3, 3), (1, 0, 2, 3), (0, True, 2, 3)):
            self.assertFalse(verify(q, Certificate(q, 'topological', order=order)))
        for target, path in ((2, (8,)), (0, (0, 4, 8))):
            graph = replace(GRAPH, edges=(*GRAPH.edges, Edge(8, 2, target, 0, (0,))))
            cycle = replace(q, graph=graph, gaps=('exit',))
            self.assertTrue(verify(cycle, Certificate(cycle, 'cycle', path)))
            for invalid in ((), (0, 1), (8, 4), (9,)):
                self.assertFalse(verify(cycle, Certificate(cycle, 'cycle', invalid)))

    def test_impact_needs_predecessors_and_one_route_per_affected_entry(self):
        q = replace(PATH, kind='impact', entries=(0, 2, 3))
        proof = Certificate(q, 'impact', closed=(0, 1, 2), routes=((2, ()), (0, (0, 4))))
        self.assertTrue(verify(q, proof))
        self.assertFalse(verify(q, replace(proof, closed=(2,), routes=((2, ()),))))
        for routes in (proof.routes[:1], (*proof.routes, (2, ())), (*proof.routes, (3, ())),
                       ((2, ()), (0, (1,))), ((2, ()), (False, (0, 4))), ((2, ()), (0, (0, 4.0)))):
            self.assertFalse(verify(q, replace(proof, routes=routes)))

    def test_gaps_preserve_evidence_and_limit_conclusions(self):
        q = replace(PATH, gaps=('exit',))
        self.assertTrue(verify(q, Certificate(q, 'reachable', (0, 1))))
        edge = replace(q, kind='mandatory_edge', cut=1)
        self.assertTrue(verify(edge, Certificate(edge, 'bypass', (0, 4))))
        for proof in (
            Certificate(replace(q, target=3), 'unreachable', closed=(0, 1, 2)),
            Certificate(replace(edge, cut=0), 'mandatory', (0, 1), (0,)),
            Certificate(replace(q, kind='order', entries=(), target=None), 'topological', order=(0, 1, 2, 3)),
            Certificate(replace(q, kind='impact'), 'impact', closed=(0, 1, 2), routes=((0, (0, 1)),)),
        ):
            self.assertFalse(verify(proof.query, proof))
            self.assertTrue(verify(proof.query, replace(proof, status='incomplete')))
            self.assertFalse(verify(proof.query, Certificate(proof.query, 'incomplete')))
