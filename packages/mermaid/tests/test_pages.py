import unittest

from amoeba_mermaid.pages import render_page
from amoeba_sdk import Edge, Graph, Span, Vertex


class RenderPageTests(unittest.TestCase):
    def setUp(self):
        self.graph = Graph(
            (Vertex(9, (0,)), Vertex(0, (0,))),
            (Edge(7, 9, 0, 2, (0,)), Edge(3, 9, 0, 4, (0,)), Edge(1, 0, 0, 0, (0,))),
            (Span('page', 0, 1),),
        )

    def test_graph_order_parallel_edges_and_loop(self):
        labels = {0: '同名', 9: '同名'}
        page = render_page(self.graph, labels=labels, edge_labels={3: '返回'})
        self.assertEqual(page, '''flowchart TD
    n9["点9 同名"]
    n0["点0 同名"]
    n9 -->|"边7 条件2"| n0
    n9 -->|"边3 条件4 返回"| n0
    n0 -->|"边1 条件0"| n0
''')
        self.assertEqual(page, render_page(self.graph, labels=labels, edge_labels={3: '返回'}))

    def test_boundary_keeps_separate_stubs_even_for_visible_peers(self):
        incoming = Edge(13, 42, 9, 1, (0,))
        parallel = Edge(14, 42, 9, 2, (0,))
        outgoing = self.graph.edges[0]
        boundary = (('in', incoming), ('in', parallel), ('out', outgoing), ('out', outgoing))
        page = render_page(self.graph, boundary=boundary, edge_labels={14: '返回"|'})
        self.assertEqual(page, '''flowchart TD
    n9["点9"]
    n0["点0"]
    b0["未展开 点42"]
    b1["未展开 点42"]
    b2["未展开 点0"]
    b3["未展开 点0"]
    n9 -->|"边7 条件2"| n0
    n9 -->|"边3 条件4"| n0
    n0 -->|"边1 条件0"| n0
    b0 -.->|"未展开 边13 条件1"| n9
    b1 -.->|"未展开 边14 条件2 返回＂｜"| n9
    n9 -.->|"未展开 边7 条件2"| b2
    n9 -.->|"未展开 边7 条件2"| b3
''')

    def test_invalid_boundary(self):
        for direction, source, target in (('in', 0, 42), ('out', 42, 0), ('other', 9, 0)):
            with self.subTest(direction=direction), self.assertRaises(ValueError):
                render_page(self.graph, boundary=((direction, Edge(8, source, target, 1, (0,))),))

    def test_titles_cannot_end_labels_or_add_statements(self):
        title = '标题"] --> x\nclick x "https://a"\r%%{init: {}}%%\u2028`<a>|#quot;&lt;'
        safe = '标题＂］ －－＞ x click x ＂https：／／a＂ ％％｛init： ｛｝｝％％ ｀＜a＞｜＃quot；＆lt；'
        page = render_page(self.graph, labels={9: title}, edge_labels={7: title})
        self.assertEqual(page.splitlines()[1], f'    n9["点9 {safe}"]')
        self.assertEqual(page.splitlines()[3], f'    n9 -->|"边7 条件2 {safe}"| n0')
        self.assertEqual(len(page.splitlines()), 6)
