"""The visible balance alone cannot certify a write-back."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from amoeba_graph_edit import adopt, fold_bindings, preview
from amoeba_replay import replay
from amoeba_session import capture

ROOT = Path(__file__).resolve().parents[2] / 'examples/graph'
SOURCE = ROOT / 'accounts.al'
QUESTION = ROOT / 'accounts.json'


class Accounts(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(dir='/var/tmp')
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / SOURCE.name
        self.before = capture(SOURCE, root=ROOT)
        row, = (r for r in fold_bindings(self.before, '账户') if r.parameter.name == '变化量')
        first, _ = row.actuals
        draft = preview(self.before, row, [(first, 3)])
        self.assertIn('+    甲 = 扣(余额=甲, 变化量=3)', draft.diff)
        self.after = adopt(self.before, draft)
        self.assertNotEqual(self.before.version, self.after.version)
        self.original = self.before.read(SOURCE).decode()
        self.edited = self.after.read(SOURCE).decode()
        self.assertEqual(self.edited, self.original.replace('变化量=0', '变化量=3', 1))
        self.assertEqual(SOURCE.read_bytes(), self.before.read(SOURCE))

    def check(self, text, status, cases=None):
        self.path.write_text(text)
        report = replay(QUESTION, candidate=self.path, cases=cases, allow_simulation=True)
        self.assertEqual(report['baseline'], self.before.version)
        self.assertEqual(report['snapshot'], self.before.with_source(text.encode()).version)
        self.assertEqual(report['status'], status, report['rows'])
        self.assertEqual(report['preserve'], ['乙'])
        return {row['id']: row for row in report['rows']}

    def test_adopt_and_recover_hidden_balance(self):
        rows = self.check(self.edited, 'supported')
        self.assertTrue(rows['乙']['preserved'])
        self.assertEqual(rows['乙']['original']['version'], self.before.version)
        self.assertEqual(rows['同一历史']['observation']['version'], self.after.version)
        partial = self.check(self.edited, 'pending', ['甲'])
        self.assertEqual(partial['甲']['actual'], 2)
        self.assertEqual(partial['乙']['gap'], 'not_selected')

    def test_shared_slot_and_double_write(self):
        # Both faults are invisible when the original balance is written back.
        for fault, mutate in [
            ('共享槽', lambda s: s.replace('乙 = 5', '').replace('乙', '甲')),
            ('连写乙', lambda s: s.replace('乙 = 扣(余额=乙, 变化量=0)', '乙 = 甲')),
        ]:
            with self.subTest(fault=fault):
                unchanged = self.check(mutate(self.original), 'counterexample')
                self.assertEqual(unchanged['甲']['actual'], 5)
                self.assertTrue(unchanged['乙']['preserved'])
                rows = self.check(mutate(self.edited), 'counterexample')
                self.assertEqual(rows['甲']['status'], 'supported')
                self.assertEqual(rows['同一历史']['differences'], ['result'])
                self.assertEqual(rows['乙']['actual'], 2)
                self.assertFalse(rows['乙']['preserved'])

    def test_wrong_intermediate_read_and_missing_successor(self):
        rows = self.check(self.edited.replace('重读甲(余额=甲)', '重读甲(余额=乙)'), 'counterexample')
        self.assertTrue(rows['乙']['preserved'])
        self.assertEqual(rows['同一历史']['differences'], ['events'])
        rows = self.check(self.edited.replace('return 乙', 'omit'), 'pending')
        self.assertEqual(rows['甲']['status'], 'supported')
        self.assertEqual(rows['乙']['gap'], 'explicit_hole')
