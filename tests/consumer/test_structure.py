import unittest
from dataclasses import FrozenInstanceError, replace

from amoeba_core.structure import Certificate, Query, prove
from amoeba_sdk import Edge, Graph, Span, Vertex


def graph(vertices, edges):
    return Graph(tuple(Vertex(v, (0,)) for v in vertices),
                 tuple(Edge(i, a, b, i, (0,)) for i, a, b in edges),
                 (Span('graph.al', 0, 1),))


DAG = graph((0, 4, 9, 20, 33), ((40, 0, 4), (52, 4, 9), (63, 4, 20)))
PATH = Query(DAG, 'v1', 'calls', 'all', 'path', (33, 0), 9, assumptions=('static',))
ORDER = Query(DAG, 'v1', 'calls', 'all', 'order')


class StructureTests(unittest.TestCase):
    def test_query_shape(self):
        for fields in ({'graph': None}, {'version': ''}, {'relation': ''}, {'selection': ''},
                       {'kind': 'other'}, {'kind': 'order'}, {'target': None}, {'cut': 0},
                       {'kind': 'mandatory_edge'}, {'entries': (0, 0)}, {'entries': [0]},
                       {'entries': (False,)}, {'target': True}, {'target': -1},
                       {'kind': 'mandatory_vertex', 'cut': False}, {'assumptions': (1,)},
                       {'gaps': 'missing'}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                replace(PATH, **fields)
        with self.assertRaises(ValueError):
            replace(ORDER, entries=(0,))
        with self.assertRaises(FrozenInstanceError):
            PATH.target = 4
        with self.assertRaises(FrozenInstanceError):
            prove(PATH).status = 'unknown'

    def test_missing_identity_or_entries(self):
        for fields in ({'entries': ()}, {'entries': (0, 1)}, {'target': 1},
                       {'kind': 'mandatory_vertex', 'cut': 52}, {'kind': 'mandatory_edge', 'cut': 4}):
            query = replace(PATH, gaps=('missing',), **fields)
            self.assertEqual(prove(query), Certificate(query, 'unknown'))

    def test_path_and_original_unreachability(self):
        self.assertEqual(prove(PATH), Certificate(PATH, 'reachable', (40, 52)))
        zero = replace(PATH, target=0)
        self.assertEqual(prove(zero), Certificate(zero, 'reachable'))
        for kind, cut in [('path', None), ('mandatory_vertex', 4), ('mandatory_edge', 52)]:
            query = replace(PATH, kind=kind, entries=(0, 20), target=33, cut=cut)
            result = prove(query)
            self.assertEqual(result.status, 'unreachable')
            self.assertEqual(set(result.closed), {0, 4, 9, 20})
            self.assertFalse(result.path)

    def test_delete_one_edge_not_all_parallel_edges(self):
        query = replace(PATH, kind='mandatory_edge', cut=52)
        result = prove(query)
        self.assertEqual(result.status, 'mandatory')
        self.assertEqual(result.path, (40, 52))
        self.assertEqual(set(result.closed), {0, 4, 20, 33})
        parallel = replace(DAG, edges=DAG.edges + (Edge(73, 4, 9, 0, (0,)),))
        bypass = replace(query, graph=parallel)
        self.assertEqual(prove(bypass), Certificate(bypass, 'bypass', (40, 73)))

    def test_delete_vertex_including_endpoints(self):
        for cut, closed in [(0, {33}), (4, {33, 0}), (9, {33, 0, 4, 20})]:
            query = replace(PATH, kind='mandatory_vertex', cut=cut)
            result = prove(query)
            self.assertEqual(result.status, 'mandatory')
            self.assertEqual(result.path, (40, 52))
            self.assertEqual(set(result.closed), closed)
        query = replace(PATH, kind='mandatory_vertex', cut=0, entries=(0, 4))
        self.assertEqual(prove(query), Certificate(query, 'bypass', (52,)))

    def test_order_and_cycles(self):
        result = prove(ORDER)
        self.assertEqual(result.status, 'topological')
        self.assertCountEqual(result.order, (0, 4, 9, 20, 33))
        for edge in DAG.edges:
            self.assertLess(result.order.index(edge.source), result.order.index(edge.target))
        loop = replace(ORDER, graph=graph((0, 9), ((12, 9, 9),)))
        self.assertEqual(prove(loop), Certificate(loop, 'cycle', (12,)))
        cycle = replace(ORDER, graph=graph((0, 4, 9), ((51, 0, 4), (52, 4, 9), (53, 9, 0))))
        result = prove(cycle)
        self.assertEqual(result.status, 'cycle')
        self.assertIn(result.path, ((51, 52, 53), (52, 53, 51), (53, 51, 52)))

    def test_impact(self):
        query = replace(PATH, kind='impact', entries=(20, 4, 0, 9))
        result = prove(query)
        self.assertEqual(result.status, 'impact')
        self.assertCountEqual(result.closed, (0, 4, 9))
        self.assertCountEqual(result.routes, ((4, (52,)), (0, (40, 52)), (9, ())))

    def test_gaps_keep_evidence(self):
        for query in (PATH, replace(PATH, target=33, entries=(0,)),
                      replace(PATH, kind='mandatory_edge', cut=52),
                      replace(PATH, kind='mandatory_vertex', cut=20),
                      replace(PATH, kind='impact'), ORDER,
                      replace(ORDER, graph=graph((0,), ((0, 0, 0),)))):
            original = prove(query)
            partial = replace(query, gaps=('external',))
            status = original.status if original.status in ('reachable', 'bypass', 'cycle') else 'incomplete'
            self.assertEqual(prove(partial), replace(original, query=partial, status=status))

    def test_long_chain(self):
        chain = graph(range(3001), ((i, i, i + 1) for i in range(3000)))
        query = replace(PATH, graph=chain, entries=(0,), target=3000)
        self.assertEqual(prove(query).path, tuple(range(3000)))
        self.assertEqual(prove(replace(query, kind='impact')).routes, ((0, tuple(range(3000))),))
