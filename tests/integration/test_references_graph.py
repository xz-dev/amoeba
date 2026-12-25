import unittest
from dataclasses import replace
from pathlib import Path

from amoeba_core import simulate
from amoeba_core.assembly import EDGE_KINDS, assembly_graph
from amoeba_session import capture

ROOT = Path(__file__).resolve().parents[2]


class ReferencesGraph(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = ROOT / 'examples/reports/module_wiring.al'
        cls.subject = capture(path, root=ROOT, externals=['查订单'])
        cls.prefix = path.read_text().split('装配()', 1)[0]
        cls.reader = capture(ROOT / 'examples/graph/references.al', root=ROOT).analysis('查指认')

    def observe(self, clients, monthly, extra=''):
        body = [f'{name} = 订单客户端(源编号=1)' for name in clients]
        exports = list(clients)
        if monthly:
            body.extend(['日报 = 报表模块(订单=A)', f'月报 = 报表模块(订单={monthly})'])
            if extra:
                body.append(extra)
            exports.extend(['日报', '月报'])
        body.append('return {' + ', '.join(exports) + '}')
        source = self.prefix + '装配() {\n' + '\n'.join(body) + '\n}\n'
        info = self.subject.with_source(source.encode()).analysis('装配')
        self.assertEqual(info.diagnostics, ())
        view = assembly_graph(info, '装配')
        self.assertTrue({'resource', 'identity'} <= {item.kind for item in view.unknown})
        # Fixture anchors only. No name or matching rule is passed to the reader.
        ids = {}
        for vertex in view.graph.vertices:
            name = view.vertices[vertex.id].name
            self.assertNotIn(name, ids)
            ids[name] = vertex.id
        return view.graph, ids

    def read_graph(self, graph, definition, original=None, monthly=None):
        self.assertEqual(self.reader.diagnostics, ())
        missing = max(v.id for v in graph.vertices) + 1
        args = (graph, EDGE_KINDS.index('constructs'), EDGE_KINDS.index('capture'),
                definition, missing if original is None else original,
                missing if monthly is None else monthly)
        run = simulate(self.reader, '查指认', args, ())
        self.assertIsNone(run.error)
        self.assertEqual(run.events, ())
        self.assertTrue(run.result['有效'])
        return run.result

    def test_rewire_and_extend(self):
        for clients, monthly in [('A', 'A'), ('AB', 'B'), ('ABC', 'B'), ('ABC', 'C')]:
            with self.subTest(clients=clients, monthly=monthly):
                graph, ids = self.observe(clients, monthly)
                self.check_wiring(graph, ids, clients, monthly)
                layout = replace(graph, vertices=graph.vertices[::-1], edges=graph.edges[::-1])
                self.check_wiring(layout, ids, clients, monthly)
                swap = {v.id: v.id for v in graph.vertices}
                swap[ids['A']], swap[ids[monthly]] = ids[monthly], ids['A']
                renamed = replace(graph,
                                  vertices=tuple(replace(v, id=swap[v.id]) for v in graph.vertices),
                                  edges=tuple(replace(e, source=swap[e.source], target=swap[e.target])
                                              for e in graph.edges))
                self.check_wiring(renamed, {k: swap[v] for k, v in ids.items()}, clients, monthly)

    def check_wiring(self, graph, ids, clients, monthly):
        result = self.read_graph(graph, ids['订单客户端'], ids['A'], ids['月报'])
        self.assertTrue(result['定义已知'])
        self.assertCountEqual(result['全体'], [ids[name] for name in clients])
        for key, name in [('原实例', 'A'), ('角色', monthly)]:
            self.assertEqual(result[key], {'已知': True, '候选': [ids[name]], '选中': [ids[name]]})
        daily = self.read_graph(graph, ids['订单客户端'], monthly=ids['日报'])
        self.assertEqual(daily['角色']['选中'], [ids['A']])

    def test_two_captures_do_not_authorize_one(self):
        graph, ids = self.observe('ABC', 'B', '月报.状态 = 日报.生成')
        role = self.read_graph(graph, ids['订单客户端'], ids['A'], ids['月报'])['角色']
        self.assertFalse(role['已知'])
        self.assertCountEqual(role['候选'], [ids['A'], ids['B']])
        self.assertEqual(role['选中'], [])

    def test_lost_anchors_even_with_one_client(self):
        graph, ids = self.observe('A', 'A')
        missing = max(ids.values()) + 1
        result = self.read_graph(graph, missing, ids['A'], ids['月报'])
        self.assertFalse(result['定义已知'])
        self.assertFalse(result['原实例']['已知'])
        self.assertFalse(result['角色']['已知'])
        result = self.read_graph(graph, ids['订单客户端'])
        for key in ('原实例', '角色'):
            self.assertEqual(result[key], {'已知': False, '候选': [ids['A']], '选中': []})

    def test_symmetric_clients_without_evidence(self):
        graph, ids = self.observe('AB', None)
        # Give both clients the same source anchor.
        graph = replace(graph, sources=graph.sources[:1],
                        vertices=tuple(replace(v, origins=(0,)) for v in graph.vertices),
                        edges=tuple(replace(e, origins=(0,)) for e in graph.edges))
        for edges in (graph.edges, graph.edges[::-1]):
            result = self.read_graph(replace(graph, edges=edges), ids['订单客户端'])
            for key in ('原实例', '角色'):
                self.assertFalse(result[key]['已知'])
                self.assertCountEqual(result[key]['候选'], [ids['A'], ids['B']])
                self.assertEqual(result[key]['选中'], [])
