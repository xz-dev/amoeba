"""Check the files a reader gets, independently of Mermaid and the page planner."""

import json
import re
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from amoeba_core.selection import project
from amoeba_pages import Diagram, export
from amoeba_sdk import Edge, Graph, Span, Vertex


def diagram(pairs, **filters):
    vertices = sorted({v for pair in pairs for v in pair})
    graph = Graph(tuple(Vertex(v, (0,)) for v in vertices),
                  tuple(Edge(i, a, b, i + 1, (1,)) for i, (a, b) in enumerate(pairs)),
                  (Span('main.al', 1, 4), Span('calls.al', 7, 9), Span('unused.al', 0, 1)))
    view = project(graph, version='v3', relation='control', **filters)
    return Diagram('flow', '概览', view, '控制转移', entries=(0,))


def render(graph, *, boundary, labels, edge_labels):
    return json.dumps({'points': [v.id for v in graph.vertices],
                       'edges': [(e.id, e.source, e.target, e.condition) for e in graph.edges],
                       'boundary': [(direction, e.id) for direction, e in boundary],
                       'labels': labels, 'edge_labels': edge_labels}, ensure_ascii=False)


class PagesTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / 'pages'

    def test_reassembly_and_two_way_navigation(self):
        for name, pairs in [('chain', [(i, i + 1) for i in range(20)]),
                            ('parallel', [(0, 1)] * 33),
                            ('hub', [(0, i) for i in range(1, 501)]),
                            ('cycle', [(i, (i + 1) % 29) for i in range(29)])]:
            with self.subTest(name=name):
                folder = self.root / name
                export(folder, [diagram(pairs)], render=render)
                index = (folder / 'index.md').read_text()
                files = list(folder.glob('*.mmd'))
                self.assertGreater(len(files), 1)
                edges = []
                locations = {}
                for file in files:
                    page = json.loads(file.read_bytes())
                    self.assertLessEqual(len(page['points']), 20)
                    self.assertLessEqual(len(page['edges']), 32)
                    self.assertIn(f']({file.name})', index.split('## 分页详情')[0])
                    for v in page['points']:
                        incident = sorted(e[0] for e in page['edges'] if v in e[1:3])
                        locations.setdefault(v, {})[file.name] = incident
                    for i, a, b, c in page['edges']:
                        self.assertTrue({a, b} <= set(page['points']))
                        edges.append((i, a, b, c))
                self.assertEqual(sorted(edges), [(i, a, b, i + 1) for i, (a, b) in enumerate(pairs)])
                for v, places in locations.items():
                    if len(places) < 2:
                        continue
                    anchor = f'flow-1-v{v}'
                    summary = index.split(f'#### {anchor}\n')[1].split('####')[0]
                    for file, ids in places.items():
                        section = index.split(f'[{file}]({file})\n')[-1].split('####')[0]
                        self.assertIn(f'[点 {v}](#{anchor})', section)
                        numbers = '、'.join(map(str, ids))
                        self.assertIn(f'[点 {v} · {file}]({file})：边 {numbers}\n', summary)

    def test_black_box_reference_links_to_selected_point_on_another_page(self):
        d = diagram([(4, 8)], black_boxes=[4])
        export(self.out, [d], render=render, budget=(2, 1))
        index = (self.out / 'index.md').read_text()
        summary, first, second = index.split('##### 概览 · 第 ')
        self.assertIn('##### flow-1-v8\n', summary)
        self.assertIn('[引用点 8 · flow-1-1.mmd](flow-1-1.mmd)：边 0\n', summary)
        self.assertIn('[实点 8 · flow-1-2.mmd](flow-1-2.mmd)：边 无\n', summary)
        self.assertIn('边界（出）：边 0：点 4 → [点 8](#flow-1-v8)', first)
        self.assertIn('[点 8](#flow-1-v8)', second)
        self.assertIn('1 点、0 边（含 0 个边界引用）', second)

    def test_parallel_references_only_link_selected_points(self):
        for filters, selected in [({}, True), ({'root': 4}, False)]:
            with self.subTest(selected=selected):
                folder = self.root / str(selected)
                d = diagram([(4, 8)] * 2, black_boxes=[4], **filters)
                export(folder, [d], render=render, budget=(3, 2))
                index = (folder / 'index.md').read_text()
                if selected:
                    self.assertIn('[引用点 8 · flow-1-1.mmd](flow-1-1.mmd)：边 0、1\n', index)
                else:
                    self.assertNotIn('flow-1-v8', index)

    def test_scope_boundaries_and_labels(self):
        d = diagram([(2, 0), (0, 1), (1, 3)], root=0, depth=1, black_boxes=[1])
        scope = replace(d.view.selection, step=Span('step.al', 3, 5), module='main', call=0)
        d = replace(d, view=replace(d.view, selection=scope), groups={0: '入口函数'},
                    labels={0: '开始'}, edge_labels={1: '继续'})
        export(self.out, [d], render=render, budget=(4, 3))
        self.assertEqual((self.out / 'flow-1-1.mmd').read_text(),
                         render(d.view.graph, boundary=tuple((b.direction, b.edge) for b in d.view.boundary),
                                labels=d.labels, edge_labels=d.edge_labels))
        index = (self.out / 'index.md').read_text()
        for text in ['版本：v3', '入口：0', '控制转移', '黑盒：1', '深度：1', '步骤：step.al:3–5',
                     '模块：main', '调用点：0', '入口函数', '开始', '继续', 'main.al:1–4', 'calls.al:7–9',
                     '4 点、3 边（含 2 个边界引用）', '边界（入）：边 0：点 2 → 点 0',
                     '边界（出）：边 2：点 1 → 点 3', '边 1：点 0 → 点 1，条件 2', 'black&#95;box']:
            self.assertIn(text, index)
        self.assertNotIn('unused.al', index)

    def test_stable_grouped_files_and_safe_text(self):
        d = diagram([(0, 1)] * 33)
        bad = '../[x](https://bad)\n# <img> `!`'
        diagrams = [d, replace(d, kind='architecture', meaning='依赖'), d,
                    replace(d, kind=bad, title=bad, labels={0: bad})]
        other = self.root / 'other'
        export(self.out, diagrams, render=render, budget=None)
        export(other, iter(diagrams), render=render, budget=None)
        self.assertEqual({p.name: p.read_bytes() for p in self.out.iterdir()},
                         {p.name: p.read_bytes() for p in other.iterdir()})
        self.assertEqual(len(list(other.iterdir())), 5)
        index = (other / 'index.md').read_text()
        self.assertIn('不分页', index)
        self.assertLess(index.index('flow-1-1.mmd'), index.index('flow-3-1.mmd'))
        self.assertLess(index.index('flow-3-1.mmd'), index.index('architecture-2-1.mmd'))
        self.assertNotRegex(index, r'\[x\]|<img>|https:|\n# <')
        for target in re.findall(r'\]\(([^)]+)\)', index):
            self.assertRegex(target, '^[a-z0-9-]+[.]mmd$')
            self.assertTrue((other / target).is_file())

    def test_given_entries_do_not_expand_selection(self):
        d = diagram([(1, 2), (2, 3)], vertices=[1, 2])
        export(self.out, [replace(d, entries=(1, 3, 55))], render=render)
        index = (self.out / 'index.md').read_text()
        self.assertIn('给定入口：1、3、55（未见于选区：3、55）', index)
        page = json.loads((self.out / 'flow-1-1.mmd').read_bytes())
        self.assertEqual(page['points'], [1, 2])

    def test_invalid_metadata_before_render(self):
        d = diagram([(0, 1)])

        def unexpected_render(*args, **kwargs):
            self.fail('rendered before validating all diagrams')

        for budget in [(1,), [20, 32], (True, 32), (20, -1)]:
            with self.subTest(budget=budget), self.assertRaises(ValueError):
                export(self.out, [d], render=unexpected_render, budget=budget)
        for unordered in (set(), frozenset()):
            with self.subTest(unordered=unordered), self.assertRaises(TypeError):
                export(self.out, unordered, render=unexpected_render)
        for change in [{'kind': '  '}, {'entries': ('unknown\n[link](bad)',)}, {'entries': (True,)},
                       {'labels': {True: 'wrong'}}, {'edge_labels': {0.0: 'wrong'}},
                       {'groups': {-1: 'wrong'}}, {'title': ''}, {'meaning': ' \n'}]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                export(self.out, [d, replace(d, **change)], render=unexpected_render)
        self.assertFalse(self.out.exists())

    def test_fail_before_creating_directory(self):
        d = diagram([(0, 1)])
        with self.assertRaises(ValueError):
            export(self.out, [d], render=render, budget=(1, 1))
        self.assertFalse(self.out.exists())
        with self.assertRaises(UnicodeEncodeError):
            export(self.out, [d, replace(d, labels={0: '\ud800'})], render=render)
        self.assertFalse(self.out.exists())

    def test_no_overwrite_or_symlink_traversal(self):
        d = diagram([(0, 1)])
        self.out.mkdir()
        existing = self.out / 'index.md'
        existing.write_text('keep')
        link = self.root / 'link'
        link.symlink_to(self.out)
        for path in (self.out, link, link / 'child'):
            with self.assertRaises(OSError):
                export(path, [d], render=render)
        self.assertEqual(list(self.out.iterdir()), [existing])
        self.assertEqual(existing.read_text(), 'keep')
