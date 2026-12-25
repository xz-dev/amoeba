import unittest
from pathlib import Path

from amoeba_core import analyze, simulate
from amoeba_core.protocol import MODES, OUTCOMES, protocol_graph, simulated_protocol
from amoeba_frontend import parse
from amoeba_sdk import Environment

EXAMPLES = Path(__file__).resolve().parents[2] / 'examples'


def bound(text, source='test.al'):
    program, errors = parse(text, source)
    assert not errors, errors
    return analyze(program, Environment('v1', frozenset({'客户端.查询'}), frozenset({'超时'})))


def example(source):
    return bound((EXAMPLES / source).read_text(encoding='utf-8'), source)


class ProtocolTests(unittest.TestCase):
    def test_close_possibilities_and_prefixes_are_graph_arguments(self):
        analysis = example('cleanup/close.al')
        static = protocol_graph(analysis, ['处理'])
        flow = static.flow
        self.assertEqual(static.version, 'v1')
        self.assertEqual(static.graph.sources, flow.control.sources)
        self.assertEqual(len(static.graph.vertices), len(flow.control_points))
        events = []
        for edge in static.graph.edges:
            attrs = dict(edge.attributes)
            original = flow.control.edges[attrs['原边']]
            self.assertEqual((edge.source, edge.target, edge.condition, edge.origins),
                             (original.source, original.target, original.condition, original.origins))
            self.assertEqual(MODES[attrs['模式']], 'static')
            if attrs['操作']:
                events.append((static.operations[attrs['操作']], OUTCOMES[attrs['结果']]))
        self.assertEqual(events, [(name, code) for name in ('读取', '关闭') for code in 'TSD'])
        self.assertEqual({dict(e.attributes)['原边'] for e in static.graph.edges},
                         {e.id for e in flow.control.edges})
        run = simulated_protocol(analysis, '处理', (), 'ST')
        self.assertEqual(run.simulation.result, 2)
        self.assertEqual(run.simulation.remaining, ())
        short = simulated_protocol(analysis, '处理', (), 'T')
        self.assertEqual(short.simulation.next_request, 2)
        self.assertEqual(len(short.graph.edges), 1)
        self.assertEqual(short.simulation.error.code, 'responses_exhausted')
        self.assertIsNone(short.simulation.result)
        query = bound('计数(图){数=0 for 边 in 图.边 {if 边.属性.结果>0 {数=数+1}} return 数}')
        for view, count in ((static, 6), (run, 2), (short, 1)):
            self.assertEqual(simulate(query, '计数', (view.graph,), ()).result, count)

    def test_retry_preserves_context_and_separate_visits(self):
        analysis = example('retry/cases/orders.al')
        static = protocol_graph(analysis, ['本月订单', '查询订单'])
        points = static.flow.control_points
        self.assertEqual({len(p.context) for p in points if p.kind == 'event'}, {0, 1})
        self.assertTrue(any(p.reason == 'external_failure' for p in points))
        self.assertEqual({e.condition for e in static.graph.edges}, {0, 1, 2})
        run = simulated_protocol(analysis, '本月订单', (5,), 'TTS')
        self.assertEqual(len(run.graph.edges), 3)
        for index, edge in enumerate(run.graph.edges):
            event = run.simulation.events[index]
            self.assertEqual((edge.id, edge.source, edge.target), (index, index, index + 1))
            self.assertEqual(run.graph.sources[edge.origins[0]], event.span)
            self.assertEqual(event.args, (5,))
            attrs = dict(edge.attributes)
            self.assertEqual(OUTCOMES[attrs['结果']], 'TTS'[index])
            self.assertEqual(run.operations[attrs['操作']], '客户端.查询')
        self.assertEqual(run.graph.sources[2], run.graph.sources[3])

    def test_boundaries_and_empty_prefix(self):
        analysis = bound('入口(){omit}\n循环(){return 循环()}')
        static = protocol_graph(analysis, ['入口', '循环'])
        self.assertTrue({'explicit_hole', 'unknown_recursive_summary'} <=
                        {p.reason for p in static.flow.control_points})
        run = simulated_protocol(analysis, '入口', (), 'D')
        self.assertIsNotNone(run.simulation.pending)
        self.assertEqual(run.simulation.remaining, ('D',))
        self.assertFalse(run.graph.edges)
        self.assertEqual(MODES[dict(run.graph.vertices[0].attributes)['模式']], 'simulated')
