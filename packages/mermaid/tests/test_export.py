"""Export the two real example snapshots through the Mermaid plugin."""

import runpy
import unittest
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

from amoeba_mermaid.pages import render_page
from amoeba_pages import export

EXAMPLES = Path(__file__).resolve().parents[3] / 'examples'
diagrams = runpy.run_path(str(EXAMPLES / 'graph/export.py'))['diagrams']


class ExportExamples(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(dir='/var/tmp')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_default_export_is_repeatable(self):
        first = self.root / 'first'
        second = self.root / 'second'
        export(first, diagrams(), render=render_page)
        export(second, diagrams(), render=render_page)
        self.assertEqual({p.name: p.read_bytes() for p in first.iterdir()},
                         {p.name: p.read_bytes() for p in second.iterdir()})
        index = (first / 'index.md').read_text()
        architecture, = first.glob('architecture-*.mmd')
        wiring = architecture.read_text()
        self.assertEqual(wiring.count('capture 订单'), 2)
        self.assertEqual(wiring.count('resource 实时源'), 1)
        self.assertIn('日报', wiring)
        self.assertIn('月报', wiring)
        self.assertIn('identity', index)
        self.assertIn('module&#95;wiring.al', index)
        self.assertIn('daily.al', index)
        self.assertIn('重试预算为 0', index)
        self.assertIn('不代表实测执行', index)
        pages = list(first.glob('control-*.mmd'))
        self.assertGreater(len(pages), 1)
        control = ''.join(p.read_text() for p in pages)
        self.assertIn('调用 查询订单', control)
        self.assertIn('失败出口', control)
        self.assertIn(' back', control)
        self.assertNotIn('月报', control)
        for page in [architecture, *pages]:
            self.assertIn(f']({page.name})', index)

    def test_copied_examples_use_bound_arguments(self):
        examples = self.root / 'examples'
        for path in ('graph/export.py', 'reports/module_wiring.al', 'retry/daily.al', 'retry/cases/orders.al'):
            (examples / path).parent.mkdir(parents=True, exist_ok=True)
            copyfile(EXAMPLES / path, examples / path)
        copied = runpy.run_path(str(examples / 'graph/export.py'))['diagrams']
        daily = examples / 'retry/daily.al'
        reordered = daily.read_text().replace('月份=当前月份, 超时最多重试=0', '超时最多重试=2, 月份=当前月份')
        daily.write_text(reordered)
        out = self.root / 'reordered'
        export(out, copied(), render=render_page)
        self.assertIn('重试预算为 2', (out / 'index.md').read_text())

        daily.write_text(reordered.replace('超时最多重试=2', '超时最多重试=当前月份'))
        with self.assertRaisesRegex(ValueError, '自然数字面量'):
            copied()
        daily.write_text(reordered)
        wiring = examples / 'reports/module_wiring.al'
        wiring.write_text(wiring.read_text().replace('订单客户端(源编号=1)', '订单客户端(源编号=2)'))
        with self.assertRaisesRegex(ValueError, '源编号=1'):
            copied()

    def test_larger_budget_keeps_call_boundary(self):
        architecture, daily = diagrams()
        self.assertNotEqual(architecture.view.version, daily.view.version)
        self.assertEqual([architecture.labels[i] for i in architecture.entries], ['日报', '月报'])
        self.assertEqual(daily.entries, (daily.view.selection.call,))
        self.assertEqual(set(daily.groups.values()), {'日报', '查询订单'})
        out = self.root / 'local'
        export(out, [daily], render=render_page, budget=(32, 40))
        page, = out.glob('*.mmd')
        text = page.read_text()
        self.assertEqual(text.count(' -->'), 22)
        self.assertEqual(text.count(' -.->'), 2)
        self.assertEqual(text.count('未展开 点'), 2)
        self.assertEqual(len(daily.view.graph.vertices), 21)
        for ref in daily.view.boundary:
            self.assertIn(f'未展开 边{ref.edge.id} 条件{ref.edge.condition} next', text)
        back, = (e for e in daily.view.graph.edges if daily.edge_labels[e.id] == 'back')
        self.assertIn('重试循环', daily.labels[back.target])
        self.assertIn(' back', text)
        self.assertNotIn('月报', (out / 'index.md').read_text())
