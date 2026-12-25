"""Check exported pages against a hand-listed inventory, not a serializer round trip."""

import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from amoeba_core.pagination import paginate, reassemble
from amoeba_core.selection import project
from amoeba_core.structure import Query, prove
from amoeba_mermaid.pages import render_page
from amoeba_pages import Diagram, export
from amoeba_sdk import Edge, Graph, Span, Vertex
from mermaid_graph import mermaid_to_json

# Edge, source, target, condition, source offset (one edge per page).
EDGES = ((10, 0, 1, 7, 10), (11, 0, 1, 8, 20), (12, 1, 2, 9, 30), (13, 2, 0, 6, 40))
BUDGET = (2, 1)


def point(v):
    return f'[点 {v}](#flow-1-v{v})'


class ReassemblyTest(unittest.TestCase):
    def setUp(self):
        graph = Graph(tuple(Vertex(i, (4 + i,)) for i in range(4)),
                      tuple(Edge(n, a, b, c, (i,)) for i, (n, a, b, c, _) in enumerate(EDGES)),
                      tuple(Span('main.al', x, x + 1) for x in range(10, 90, 10)))
        view = project(graph, version='v1', relation='control')
        self.diagram = Diagram('flow', '流程', view, '控制转移', edge_labels={11: '失败'})
        temp = TemporaryDirectory(dir='/var/tmp')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def files(self, name, diagram):
        folder = self.root / name
        export(folder, [diagram], budget=BUDGET, render=render_page)
        return {p.name: p.read_bytes() for p in folder.iterdir()}

    def check_files(self, files, candidate=False):
        index = files['index.md'].decode()
        self.assertEqual(len(files), 6)
        for i in range(1, 6):
            name = f'flow-1-{i}.mmd'
            page = mermaid_to_json(files[name].decode())
            heading = f'##### 流程 · 第 {i} 页 [{name}]({name})\n'
            self.assertIn(heading, index)
            section = index.partition(heading)[2].partition('#####')[0]
            if i == 5 and not candidate:
                self.assertEqual([v['id'] for v in page['nodes']], ['n3'])
                self.assertEqual(page['links'], [])
                self.assertIn('点 3 ；来源：main.al:80–81', section)
                continue
            if i == 5:
                a, b, label, style, arrow = 0, 3, '候选对照 边99 条件5 似同', 'dotted', 'none'
                self.assertIn(f'候选对照 99：{point(0)} 与 点 3，似同；来源：main.al:80–81', section)
                summary = index.partition('##### flow-1-v0\n')[2].partition('#####')[0]
                self.assertIn(f'[点 0 · {name}]({name})：边 无；候选对照 99\n', summary)
            else:
                n, a, b, c, x = EDGES[i - 1]
                note = '失败' if n == 11 else ''
                label, style, arrow = f'边{n} 条件{c} {note}'.rstrip(), 'solid', 'normal'
                self.assertIn(f'边 {n}：{point(a)} → {point(b)}，条件 {c} {note}；来源：main.al:{x}–{x+1}', section)
                for v in (a, b):
                    summary = index.partition(f'##### flow-1-v{v}\n')[2].partition('#####')[0]
                    self.assertIn(f'[点 {v} · {name}]({name})：边 {n}\n', summary)
            self.assertCountEqual([v['id'] for v in page['nodes']], [f'n{a}', f'n{b}'])
            self.assertEqual([(e['source'], e['target'], e['label'], e['line_type'], e['arrow'])
                              for e in page['links']], [(f'n{a}', f'n{b}', f'"{label}"', style, arrow)])

    def test_reassembly(self):
        view = self.diagram.view
        pages = paginate(view, budget=BUDGET)
        rebuilt = reassemble(view, reversed(pages))
        self.assertEqual(rebuilt, view)
        order = prove(Query(rebuilt.graph, 'v1', 'control', 'all', 'order'))
        self.assertEqual(order.status, 'cycle')
        self.assertIn(set(order.path), ({10, 12, 13}, {11, 12, 13}))
        files = self.files('plain', self.diagram)
        self.check_files(files)
        name = 'flow-1-2.mmd'
        missing = files[name].replace('    n0 -->|"边11 条件8 失败"| n1\n'.encode(), b'')
        for key, data in [(name, missing), ('index.md', files['index.md'].decode()[:100].encode())]:
            with self.subTest(key=key), self.assertRaises(AssertionError):
                self.check_files(files | {key: data})

    def test_comparison(self):
        query = Query(self.diagram.view.graph, 'v1', 'control', 'all', 'path', (0,), 3)
        self.assertEqual(prove(query).status, 'unreachable')
        before = self.files('before', self.diagram)
        overlay = replace(self.diagram, comparisons=((Edge(99, 0, 3, 5, (7,)), '似同'),))
        self.check_files(self.files('overlay', overlay), candidate=True)
        self.assertEqual(prove(replace(query, graph=overlay.view.graph)).status, 'unreachable')
        self.assertEqual(self.files('after', replace(overlay, comparisons=())), before)
