import unittest
from pathlib import Path

from amoeba_core import analyze
from amoeba_frontend import parse
from amoeba_sdk import Environment, Unsupported

from amoeba_mermaid import Edge, generate, graph

ORDERS = Path(__file__).resolve().parents[3] / 'examples/retry/cases/orders.al'
SOURCE = ORDERS.read_text(encoding='utf-8')
ENV = Environment('seed', frozenset({'客户端.查询'}), frozenset({'超时'}))


def read(text, env=ENV):
    program, diagnostics = parse(text, ORDERS.name)
    if diagnostics:
        raise AssertionError(diagnostics)
    return analyze(program, env)


class MermaidTests(unittest.TestCase):
    def test_short_circuit_and_back_edge(self):
        analysis = read(SOURCE)
        flow = graph(analysis, '本月订单')
        self.assertEqual([n.kind for n in flow.nodes], [
            'entry', 'tail_call', 'assign', 'call', 'test', 'test', 'assign', 'call', 'return',
        ])
        self.assertCountEqual(flow.edges, [
            Edge(0, 1, None), Edge(1, 2, None), Edge(2, 3, None),
            Edge(3, 4, None), Edge(4, 5, True), Edge(4, 8, False),
            Edge(5, 6, True), Edge(5, 8, False),
            Edge(6, 7, None), Edge(7, 4, None),
        ])
        self.assertEqual(flow.nodes[4].label, '结果.超时')
        self.assertEqual(flow.nodes[5].label, '(剩余次数 > 0)')
        self.assertEqual(flow.nodes[6].label, '剩余次数 = (剩余次数 - 1)')
        artifact = generate(analysis, '本月订单')
        lines = artifact.text.splitlines()
        self.assertEqual([i for i, _ in artifact.origins], list(range(1, len(lines) + 1)))
        locations = [s for i, s in artifact.origins if '客户端.查询' in lines[i - 1]]
        self.assertEqual(locations, [site.call.span for site in analysis.calls[1:]])
        self.assertEqual([SOURCE[:s.start].count('\n') + 1 for s in locations], [8, 11])
        self.assertIn('n4 -->|false| n8', artifact.text)
        self.assertIn('n7 --> n4', artifact.text)
        self.assertEqual(artifact, generate(analysis, '本月订单'))

    def test_zero_budget_only_prunes_reachable_view(self):
        analysis = read(SOURCE.replace('月份=当前月份, 超时最多重试=3', '超时最多重试=0, 月份=当前月份'))
        generic = generate(analysis, '本月订单')
        self.assertIn('查询订单(超时最多重试=0, 月份=当前月份)', generic.text)
        self.assertEqual(generic.text.count('客户端.查询'), 2)
        self.assertIn('n7 --> n4', generic.text)
        flow = graph(analysis, '本月订单', reachable=True)
        self.assertEqual([n.span for n in flow.nodes if n.kind == 'call'],
                         [analysis.calls[1].call.span])
        self.assertCountEqual(flow.edges, [
            Edge(0, 1, None), Edge(1, 2, None), Edge(2, 3, None),
            Edge(3, 4, None), Edge(4, 5, True), Edge(4, 6, False), Edge(5, 6, False),
        ])
        self.assertEqual(generate(analysis, '本月订单', reachable=True).text.count('客户端.查询'), 1)

    def test_changed_condition_keeps_its_source(self):
        text = SOURCE.replace('> 0', '> 1')
        artifact = generate(read(text), '本月订单')
        lines = artifact.text.splitlines()
        spans = [s for i, s in artifact.origins if '> 1' in lines[i - 1]]
        self.assertEqual([text[s.start:s.end] for s in spans], ['剩余次数 > 1'])
        at_limit = read(text.replace('超时最多重试=3)', '超时最多重试=1)'))
        self.assertEqual(generate(at_limit, '本月订单', reachable=True).text.count('客户端.查询'), 1)

    def test_negation_and_disjunction_short_circuit(self):
        flow = graph(read('f(x,y) { while ¬x ∨ y { return 1 } return 0 }'), 'f')
        self.assertCountEqual(flow.edges, [Edge(0, 1, None), Edge(1, 3, False),
            Edge(1, 2, True), Edge(2, 3, True), Edge(2, 4, False)])

    def test_back_edge_can_change_a_guard_after_the_first_iteration(self):
        source = 'f(){return g(n=0)} g(n){while !(n > 0) || false {n=n+1} return n}'
        flow = graph(read(source), 'f', reachable=True)
        self.assertEqual([n.label for n in flow.nodes[2:]], ['(n > 0)', 'false', 'n = (n + 1)', 'return n'])
        self.assertCountEqual(flow.edges[2:], [Edge(2, 3, True), Edge(2, 4, False),
                                               Edge(4, 2, None), Edge(3, 5, False)])

    def test_return_in_loop_cuts_off_fallthrough(self):
        env = Environment('seed', frozenset({'send'}), frozenset({'pending'}))
        analysis = read('f() { return g(n=2) } g(n) { x = send() while x.pending && n > 0 '
                        '{ return x x = send() } return n }', env)
        flow = graph(analysis, 'f')
        self.assertEqual([n.label for n in flow.nodes], [
            'f()', 'g(n=2)', 'x = send()', 'x.pending', '(n > 0)', 'return x', 'return n',
        ])
        self.assertEqual([e for e in flow.edges if e.source >= 4],
                         [Edge(4, 5, True), Edge(4, 6, False)])

    def test_rejects_unsupported_and_invalid_operations_at_source(self):
        for text, location in [
            ('f() { return f() }', 'f()'),
            ('f() { return g() } g() {}', 'g() {}'),
            ('f() { while 2 {} return 0 }', '2'),
            ('f() { x = g() return x } g() { return 1 }', 'g()'),
            ('f() { return 客户端.查询(月份=1) + 1 }', '客户端.查询(月份=1)'),
            (SOURCE.replace('超时最多重试=3)', '超时最多重试=-1)'), '-1'),
        ]:
            with self.subTest(text=text):
                with self.assertRaises(Unsupported) as caught:
                    generate(read(text), text.split('(')[0])
                span = caught.exception.span
                self.assertEqual(text[span.start:span.end], location)


if __name__ == '__main__':
    unittest.main()
