"""Final wiring only: not execution order, call counts or runtime isolation."""

import unittest
from dataclasses import replace
from pathlib import Path

from amoeba_core import simulate
from amoeba_core.assembly import assembly_graph
from amoeba_sdk import Edge, Span
from amoeba_session import capture

ROOT = Path(__file__).resolve().parents[2]
SOURCES = {1: '实时源', 2: '历史源'}


class ReportArchitecture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.subject = capture(ROOT / 'examples/reports/module_wiring.al', root=ROOT,
                              externals=['查订单'])
        cls.reader = capture(ROOT / 'examples/graph/reports.al', root=ROOT).analysis('查报表')

    def observe(self, snapshot):
        info = snapshot.analysis('月报换源')
        self.assertEqual(info.diagnostics, ())
        resources = {site.call.span: SOURCES[site.call.args[0].value] for site in info.calls
                     if site.caller in ('装配', '月报换源') and site.call.name == '订单客户端'}
        view = assembly_graph(info, '月报换源', resources=resources)
        # Completeness is an extra fixture assumption, not inferred from assembly.
        self.assertTrue({'call', 'identity'} <= {item.kind for item in view.unknown})
        graph = replace(view.graph, edges=tuple(e for e in view.graph.edges
                                               if view.edges[e.id].kind in ('capture', 'resource')))

        def unique(kind, name):
            vertex, = (v for v in graph.vertices if view.vertices[v.id].kind == kind
                       and view.vertices[v.id].name == name)
            return vertex.id

        roles = (unique('result', '日报'), unique('result', '月报'),
                 unique('resource', '实时源'), unique('resource', '历史源'),
                 unique('result', '实时订单'), unique('result', '历史订单'))
        return graph, roles

    def check(self, graph, roles, complete):
        self.assertEqual(self.reader.diagnostics, ())
        run = simulate(self.reader, '查报表', (graph, *roles, complete), ())
        self.assertIsNone(run.error)
        self.assertEqual(run.events, ())
        return run.result

    def assert_path(self, graph, path, *points):
        self.assertEqual(len(path), len(points) - 1)
        for item, source, target in zip(path, points, points[1:]):
            edge, = (e for e in graph.edges if (e.source, e.target) == (source, target))
            self.assertEqual(item, {'编号': edge.id, '起点': source, '终点': target,
                                    '条件': edge.condition, '来源': list(edge.origins),
                                    '属性': dict(edge.attributes)})

    def test_distinct_clients_of_one_definition(self):
        graph, roles = self.observe(self.subject)
        daily, monthly, live, history, first, second = roles
        self.assertNotEqual(first, second)
        result = self.check(graph, roles, True)
        for name, entry, client, target in [('日报', daily, first, live),
                                             ('月报', monthly, second, history)]:
            report = result[name]
            self.assertTrue(report['无直连'] and report['必经'] and report['目的地正确'])
            self.assert_path(graph, report['正源']['依赖']['路径'], entry, client, target)
            self.assertEqual(report['正源']['中介']['绕行'], [])

    def test_daily_direct_edge_is_a_bypass_even_with_unknown_exits(self):
        graph, roles = self.observe(self.subject)
        direct = Edge(max(e.id for e in graph.edges) + 1, roles[0], roles[2], 0,
                      (len(graph.sources),))
        copy = replace(graph, edges=(*graph.edges, direct),
                       sources=(*graph.sources, Span('daily-direct.al', 0, 1)))
        for complete in (True, False):
            daily = self.check(copy, roles, complete)['日报']
            self.assertFalse(daily['无直连'] or daily['必经'])
            self.assertIs(daily['目的地正确'], complete)
            path = daily['正源']['中介']['绕行']
            self.assertEqual(path, daily['正源']['依赖']['直连'])
            self.assert_path(copy, path, roles[0], roles[2])

    def test_monthly_wrong_source_without_bypass(self):
        original = self.subject.read(self.subject.source).decode()
        binding = '系统.月报 = 报表模块(订单=历史订单)'
        self.assertEqual(original.count(binding), 1)
        changed = original.replace(binding, '系统.月报 = 报表模块(订单=系统.实时订单)')
        graph, roles = self.observe(self.subject.with_source(changed.encode()))
        _, monthly, live, history, first, second = roles
        self.assertIn((second, history), [(e.source, e.target) for e in graph.edges])
        for complete in (True, False):
            report = self.check(graph, roles, complete)['月报']
            self.assertIs(report['必经'], complete)
            self.assertFalse(report['目的地正确'])
            self.assertEqual(report['错源']['中介']['绕行'], [])
            self.assert_path(graph, report['错源']['依赖']['路径'], monthly, first, live)

    def test_missing_information_never_proves_mediation(self):
        graph, roles = self.observe(self.subject)
        disconnected = replace(graph, edges=tuple(e for e in graph.edges if e.source != roles[0]))
        for subject, complete in [(graph, False), (disconnected, True)]:
            daily = self.check(subject, roles, complete)['日报']
            self.assertFalse(daily['必经'] or daily['目的地正确'])
        absent = max(v.id for v in graph.vertices) + 1
        for index in (0, 2, 4):
            for invalid in (absent, roles[index + 1]):
                bad = list(roles)
                bad[index] = invalid
                self.assertEqual(self.check(graph, bad, True), {'有效': False})
