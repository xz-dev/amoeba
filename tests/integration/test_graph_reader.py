import unittest
from pathlib import Path

from amoeba_core import analyze, assembly, flow, simulate
from amoeba_frontend import parse
from amoeba_sdk import Environment
from amoeba_session import capture

ROOT = Path(__file__).resolve().parents[2]


class GraphReader(unittest.TestCase):
    def subject(self, text):
        program, errors = parse(text, 'subject.al')
        self.assertEqual(errors, ())
        info = analyze(program, Environment('test', frozenset({'请求'})))
        self.assertEqual(info.diagnostics, ())
        return info

    def check_kinds(self, module, graph, points, edges):
        for items, table, expected in ((graph.vertices, module.POINT_KINDS, points),
                                       (graph.edges, module.EDGE_KINDS, edges)):
            self.assertEqual([item.attributes for item in items],
                             [(('类别', table.index(kind)),) for kind in expected.split()])

    def test_generated_categories(self):
        info = self.subject('甲(){return 递归(x=1)} 递归(x){return 递归(x=x)}')
        view = flow.program_flow(info, '甲')
        self.check_kinds(flow, view.calls,
                         'definition call definition actual formal call actual formal',
                         'uses calls argument binds uses calls argument binds')
        self.check_kinds(flow, view.control,
                         'entry function call function call reference failure resume return resume return',
                         'next next enter next next failure next next return next')

        info = self.subject('装配(){return 外()} 外(){return {内层=内()}} 内(){return {值=1}}')
        graph = assembly.assembly_graph(info, '装配').graph
        self.check_kinds(assembly, graph, 'result definition result definition',
                         'constructs field constructs')

    def test_reader_finds_entries_and_edge_paths(self):
        reader = capture(ROOT / 'examples/graph/read_flow.al', root=ROOT).analysis('查上游')
        self.assertEqual(reader.diagnostics, ())
        code = flow.POINT_KINDS.index
        for entries, extra, expected in [
            (['甲', '乙'], '', {'event': (0, 4, [0, 1, 3]), 'failure': (0, 3, [0, 1, 2]),
                             'unknown': (7, 9, [6, 7])}),
            (['乙', '甲'], '无关=1', {'event': (3, 8, [2, 3, 4, 6]), 'failure': (3, 7, [2, 3, 4, 5]),
                                 'unknown': (0, 2, [0, 1])}),
        ]:
            info = self.subject('甲(){' + extra + ' return 请求()} 乙(){omit}')
            graph = flow.program_flow(info, entries).control
            for kind, (entry, target, path) in expected.items():
                with self.subTest(entries=entries, kind=kind):
                    run = simulate(reader, '查上游', (graph, code('entry'), code(kind)), ())
                    self.assertIsNone(run.error)
                    self.assertEqual(run.events, ())
                    result, = run.result
                    self.assertEqual(result['目标'], target)
                    self.assertTrue(result['上游']['有效'])
                    witness, = result['上游']['见证']
                    self.assertEqual(witness['入口'], entry)
                    self.assertEqual([edge['编号'] for edge in witness['路径']], path)
                    self.assertEqual(witness['路径'][-1]['属性']['类别'], flow.EDGE_KINDS.index(kind))
