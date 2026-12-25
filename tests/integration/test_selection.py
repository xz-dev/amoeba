import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import amoeba_frontend
from amoeba_core import analyze, simulate
from amoeba_core.flow import program_flow
from amoeba_core.selection import control_view
from amoeba_sdk import Environment
from amoeba_session import capture


class StepTests(unittest.TestCase):
    def test_step_titles_do_not_change_semantics(self):
        def control_relations(title):
            text = f'入口(x) {{\n    {title}\n    return 加一(y=x)\n}}\n加一(y) {{ return y + 1 }}\n'
            program, errors = amoeba_frontend.parse(text, 'steps.al')
            self.assertFalse(errors)
            self.assertEqual(len(amoeba_frontend.steps(text, 'steps.al')), 1 if title else 0)
            info = analyze(program, Environment('v1'))
            self.assertFalse(info.diagnostics)
            site, = info.calls
            self.assertIs(site.target, info.definition('加一'))
            run = simulate(info, '入口', [4], [])
            self.assertIsNone(run.error)
            self.assertEqual(run.result, 5)
            flow = program_flow(info, ['入口'])
            kinds = [point.kind for point in flow.control_points]
            edges = [(e.source, flow.control_edges[e.id], e.target) for e in flow.control.edges]
            return kinds, edges

        original = control_relations('// step 1 加一')
        self.assertEqual(control_relations(''), original)
        self.assertEqual(control_relations('// step 7 加一'), original)


class SelectionTests(unittest.TestCase):
    def setUp(self):
        work = Path(self.enterContext(tempfile.TemporaryDirectory(dir='/var/tmp')))
        root = work / 'retry'
        shutil.copytree(Path(__file__).resolve().parents[2] / 'examples/retry', root)
        app = root / 'app.al'
        app.write_text('from ./daily.al import 日报\nfrom ./monthly.al import 月报\n'
                       '独立() { return 1 }\n', encoding='utf-8')
        (root / 'broken.al').write_bytes(b'\xff')
        (work / 'neighbor.al').write_bytes(b'\xff')
        self.orders = root / 'cases/orders.al'
        self.enterContext(patch('amoeba_session.simulate', side_effect=AssertionError('unexpected execution')))
        with patch.object(Path, 'read_bytes', autospec=True, side_effect=Path.read_bytes) as reads:
            self.snapshot = capture(app, root=root, externals=['客户端.查询'], timeout_field='超时')
            info = self.snapshot.analysis()
            self.assertFalse(info.diagnostics)
            self.flow = program_flow(info, info.program.functions)
            self.assertEqual({call.args[0] for call in reads.call_args_list},
                             {app, root / 'daily.al', root / 'monthly.al', self.orders})
        self.points = self.flow.control_points

    def test_project_and_entry(self):
        project = control_view(self.flow)
        self.assertEqual(project.graph, self.flow.control)
        self.assertFalse(project.boundary)
        entries = {p.entry.name: i for i, p in enumerate(self.points) if p.kind == 'entry'}
        self.assertEqual(set(entries), {'独立', '日报', '月报', '本月订单', '查询订单'})
        daily = control_view(self.flow, entry=entries['日报'])
        self.assertEqual({v.id for v in daily.graph.vertices},
                         {i for i, p in enumerate(self.points) if p.entry.name == '日报'})

    def test_daily_call_and_black_box(self):
        call, = (i for i, p in enumerate(self.points)
                 if p.entry.name == '日报' and p.kind == 'call' and not p.context)
        daily = control_view(self.flow, call=call)
        ids = {v.id for v in daily.graph.vertices}
        self.assertIn(call, ids)
        self.assertTrue(daily.boundary)
        self.assertEqual({self.points[i].entry.name for i in ids}, {'日报'})
        events = [self.points[i] for i in ids if self.points[i].kind == 'event']
        self.assertEqual(len(events), 2)
        self.assertTrue(all(p.context == (self.points[call].site,) for p in events))
        self.assertTrue(any(self.flow.control_edges[e.id] == 'back' for e in daily.graph.edges))
        boxed = control_view(self.flow, call=call, black_boxes=(call,))
        self.assertIn(call, {v.id for v in boxed.graph.vertices})
        self.assertFalse(any(self.points[v.id].context for v in boxed.graph.vertices))

    def test_module_and_step(self):
        source = str(self.orders)
        module = control_view(self.flow, module=source)
        self.assertEqual({v.id for v in module.graph.vertices},
                         {i for i, p in enumerate(self.points) if p.span.source == source})
        (_, group), = amoeba_frontend.steps(self.snapshot.read(self.orders).decode(), source)
        step = control_view(self.flow, step=group)
        points = [self.points[v.id] for v in step.graph.vertices]
        self.assertEqual({p.entry.name for p in points}, {'本月订单'})
        self.assertTrue(any(p.kind == 'call' and not p.context for p in points))
        self.assertTrue(step.boundary)
