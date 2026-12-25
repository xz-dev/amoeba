import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from amoeba_core.flow import program_flow
from amoeba_graph_edit import adopt, fold_bindings, preview
from amoeba_session import capture

DAILY = '日报(月){return 查(月份=月,预算=3)}\n'
MONTHLY = '月报(月){return 查(预算=3,月份=月)}\n'
QUERY = '查(月份,预算){return 预算}\n'
ENTRIES = ('日报', '月报')


class GraphEdit(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(dir='/var/tmp')
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / '报表.al'
        self.before = (DAILY + MONTHLY + QUERY).encode()
        self.path.write_bytes(self.before)
        self.snapshot = capture(self.path)
        self.rows = fold_bindings(self.snapshot, ENTRIES)
        self.row, = (r for r in self.rows if r.parameter.name == '预算')
        self.daily, self.monthly = self.row.actuals

    def test_select_bound_argument_after_key_reordering(self):
        row = self.row
        self.assertEqual(row.version, self.snapshot.version)
        self.assertEqual(row.definition.name, '查')
        self.assertIs(row.parameter, row.definition.params[1])
        self.assertEqual(tuple(p.site.owner.name for p in row.actuals), ENTRIES)
        for p in row.actuals:
            self.assertIs(p.site.target, row.definition)
            self.assertEqual(self.before.decode()[p.span.start:p.span.end], '3')
        flow = program_flow(self.snapshot.analysis(), ENTRIES)
        draft = preview(self.snapshot, row, [(self.monthly, 12)])
        self.assertIn('-' + MONTHLY.strip(), draft.diff)
        changed = '月报(月){return 查(预算=12,月份=月)}\n'
        self.assertIn('+' + changed.strip(), draft.diff)
        revised = adopt(self.snapshot, draft)
        self.assertNotEqual(revised.version, self.snapshot.version)
        self.assertEqual(revised.read(self.path), (DAILY + changed + QUERY).encode())
        self.assertFalse(revised.analysis().diagnostics)
        self.assertEqual(self.path.read_bytes(), self.before)
        self.assertEqual(self.snapshot.read(self.path), self.before)
        self.assertEqual(flow, program_flow(self.snapshot.analysis(), ENTRIES))
        with self.assertRaises(ValueError):
            adopt(revised, draft)

    def test_refuse_projections_duplicates_and_wrong_targets(self):
        row, p = self.row, self.monthly
        graph = program_flow(self.snapshot.analysis(), ENTRIES).calls
        for bad in (graph, replace(row, actuals=(p,)), replace(row, actuals=(p, p)),
                    replace(row, parameter=row.definition.params[0])):
            with self.assertRaises(ValueError):
                preview(self.snapshot, bad, [(p, 1)])
        months, = (r for r in self.rows if r.parameter.name == '月份')
        for point in (3, p.span, replace(p, span=self.daily.span), months.actuals[0]):
            with self.assertRaises(ValueError):
                preview(self.snapshot, row, [(point, 1)])
        for requests in ([], [(p, 1), (p, 1)], [(p, 1), (self.daily, 1)], [(p, True)], [(p, '1')]):
            with self.assertRaises(ValueError):
                preview(self.snapshot, row, requests)
        with self.assertRaisesRegex(ValueError, '冲突'):
            preview(self.snapshot, row, [(p, 3), (p, 1)])
        with self.assertRaises(ValueError):
            adopt(self.snapshot, graph)

    def test_one_shared_location_cannot_take_two_budgets(self):
        source = ('日报(){return 共用()}\n月报(){return 共用()}\n'
                  '共用(){return 查(月份=6,预算=3)}\n' + QUERY)
        snapshot = self.snapshot.with_source(source.encode())
        row, = (r for r in fold_bindings(snapshot, ENTRIES) if r.parameter.name == '预算')
        point, = row.actuals
        with self.assertRaisesRegex(ValueError, '冲突'):
            preview(snapshot, row, [(point, 3), (point, 1)])

    def test_rederive_reviewed_edit_from_pinned_source(self):
        draft = preview(self.snapshot, self.row, [(self.monthly, 1)])
        for bad in (replace(draft, actual=self.daily), replace(draft, value=2), replace(draft, diff='')):
            with self.assertRaises(ValueError):
                adopt(self.snapshot, bad)
        for fake in (replace(self.monthly, site=self.daily.site),
                     replace(self.monthly, span=replace(self.monthly.span))):
            with self.assertRaises(ValueError):
                preview(self.snapshot, replace(self.row, actuals=(self.daily, fake)), [(fake, 1)])
        self.path.unlink()
        self.assertIn('预算=1', adopt(self.snapshot, draft).read(self.path).decode())

    def test_same_names_in_distinct_definitions_do_not_merge(self):
        self.path.with_name('子.al').write_text(QUERY, encoding='utf-8')
        self.path.write_text('import ./子.al as 子\n' + DAILY +
                             '月报(月){return 子.查(预算=3,月份=月)}\n' + QUERY, encoding='utf-8')
        snapshot = capture(self.path)
        rows = [r for r in fold_bindings(snapshot, ENTRIES) if r.parameter.name == '预算']
        self.assertEqual({Path(r.definition.span.source).name for r in rows}, {'报表.al', '子.al'})
        imported, = (r for r in rows if r.definition.span.source != str(self.path))
        point, = imported.actuals
        revised = adopt(snapshot, preview(snapshot, imported, [(point, 1)]))
        self.assertIn(DAILY + '月报(月){return 子.查(预算=1,月份=月)}', revised.read(self.path).decode())
        self.assertEqual(revised.read(Path('子.al')), QUERY.encode())

    def test_reject_nonliteral_and_imported_argument(self):
        month, = (r for r in self.rows if r.parameter.name == '月份')
        with self.assertRaisesRegex(ValueError, '整数字面量'):
            preview(self.snapshot, month, [(month.actuals[0], 1)])
        self.path.with_name('子.al').write_text(MONTHLY + QUERY, encoding='utf-8')
        self.path.write_text('import ./子.al as 子\n入口(){return 子.月报(月=6)}', encoding='utf-8')
        snapshot = capture(self.path)
        row, = (r for r in fold_bindings(snapshot, ['入口']) if r.parameter.name == '预算')
        with self.assertRaisesRegex(ValueError, '主文件'):
            preview(snapshot, row, [(row.actuals[0], 1)])
