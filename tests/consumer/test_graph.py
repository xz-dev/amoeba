import unittest

from amoeba_sdk import Edge, Graph, Literal, Name, Record, Sequence, Span, Vertex


class GraphSnapshotTests(unittest.TestCase):
    def test_expression_preserves_order_parallel_edges_and_self_loops(self):
        span = Span('graph.al', 2, 8)
        graph = Graph(
            (Vertex(4, (0,), (('active', True),)), Vertex(9, (1,))),
            (Edge(2, 4, 9, 0, (0,)), Edge(3, 4, 9, 1, (1,)), Edge(5, 9, 9, 0, (0,))),
            (span, Span('graph.al', 9, 12)),
        )

        expression = graph.expression(span)
        self.assertIsInstance(expression, Record)
        self.assertEqual([name.name for name, _ in expression.fields], ['顶点', '边'])
        vertices = expression.fields[0][1]
        edges = expression.fields[1][1]
        self.assertIsInstance(vertices, Sequence)
        self.assertIsInstance(edges, Sequence)
        self.assertEqual([record.fields[0][1].value for record in vertices.items], [4, 9])
        self.assertEqual([record.fields[0][1].value for record in edges.items], [2, 3, 5])
        self.assertEqual([(record.fields[1][1].value, record.fields[2][1].value)
                          for record in edges.items], [(4, 9), (4, 9), (9, 9)])
        self.assertTrue(all(isinstance(node, (Literal, Name, Record, Sequence))
                            for node in _walk(expression)))

    def test_rejects_invalid_or_mutable_graph_data(self):
        span = Span('graph.al', 0, 1)
        with self.assertRaises(ValueError):
            Vertex(True, (0,))
        with self.assertRaises(ValueError):
            Vertex(0, [0])
        with self.assertRaises(ValueError):
            Vertex(0, (0,), (('x', -1),))
        with self.assertRaises(ValueError):
            Vertex(0, (0,), (('x', 1), ('x', False)))
        with self.assertRaises(ValueError):
            Edge(0, True, 0, 0, (0,))
        with self.assertRaises(ValueError):
            Graph((Vertex(0, (1,)),), (), (span,))
        with self.assertRaises(ValueError):
            Graph((Vertex(0, (0,)),), (Edge(0, 0, 1, 0, (0,)),), (span,))
        with self.assertRaises(ValueError):
            Graph([Vertex(0, (0,))], (), (span,))

    def test_expression_uses_only_the_supplied_span_and_sdk_nodes(self):
        span = Span('consumer.al', 3, 7)
        expression = Graph((Vertex(0, (0,), (('n', 2),)),), (), (span,)).expression(span)
        self.assertEqual(expression.span, span)
        self.assertTrue(all(node.span == span for node in _walk(expression)))


def _walk(expression):
    yield expression
    if isinstance(expression, Record):
        for name, value in expression.fields:
            yield name
            yield from _walk(value)
    elif isinstance(expression, Sequence):
        for item in expression.items:
            yield from _walk(item)


if __name__ == '__main__':
    unittest.main()
