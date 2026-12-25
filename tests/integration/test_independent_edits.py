import unittest
from hashlib import sha256
from itertools import product
from pathlib import Path

from amoeba_core import simulate
from amoeba_core.flow import program_flow
from amoeba_session import capture

WORKSHOP = Path(__file__).resolve().parents[2] / 'docs/reports/12-structure-discovery/workshop.al'
ENTRIES = ['原来', '另一侧']


class IndependentEdits(unittest.TestCase):
    def edit(self, snapshot, function, old, new):
        text = snapshot.read(WORKSHOP).decode()
        span = snapshot.analysis().definition(function).span
        self.assertEqual(text[span.start:span.end].count(old), 1)
        start = text.index(old, span.start, span.end)
        return snapshot.with_source((text[:start] + new + text[start + len(old):]).encode())

    def check_users(self, snapshot, entries):
        info = snapshot.analysis()
        self.assertFalse(info.diagnostics)
        flow = program_flow(info, ENTRIES)
        self.assertEqual(flow.version, snapshot.version)
        users = flow.users('return', definition=info.definition('倍'))
        self.assertCountEqual([point.entry.name for point in users], entries)
        for point in users:
            call, double = point.context
            self.assertIs(call.owner, point.entry)
            self.assertIs(call.target, info.definition('拼接'))
            self.assertIs(double.owner, call.target)
            self.assertIs(double.target, info.definition('倍'))
        return info

    def answers(self, info, args):
        results = []
        for entry in ENTRIES:
            run = simulate(info, entry, args, [])
            self.assertIsNone(run.error)
            self.assertIsNone(run.pending)
            self.assertEqual(run.events, ())
            results.append(run.result)
        return tuple(results)

    def test_workshop_shared_call_must_be_withdrawn_when_double_changes_alone(self):
        original = capture(WORKSHOP, externals=['审计.记'])
        self.assertEqual(sha256(original.read(WORKSHOP)).hexdigest(),
                         '602b4ed40bb9a3cf187567a04b86aade842c4065759b0c790a0098b4e8e8bbd4')
        shared = self.edit(original, '原来', 'x + y + y', '拼接(v=y,w=x)')
        separate_next, shared_next = [self.edit(draft, '倍', 'u + u', 'u + u + 1')
                                      for draft in (original, shared)]
        drafts = original, shared, separate_next, shared_next
        self.assertEqual(len({draft.version for draft in drafts}), 4)
        before = self.check_users(original, ['另一侧'])
        trial = self.check_users(shared, ENTRIES)
        after = self.check_users(separate_next, ['另一侧'])
        coupled = self.check_users(shared_next, ENTRIES)
        added, = (site.call.span for site in coupled.calls
                  if site.owner is coupled.definition('原来') and site.target is coupled.definition('拼接'))
        self.assertEqual(added.source, str(WORKSHOP))
        self.assertEqual(shared_next.read(WORKSHOP).decode()[added.start:added.end], '拼接(v=y,w=x)')

        violations = []
        for args in product(range(7), repeat=3):
            x, y, z = args
            base = x + 2 * y + z
            self.assertEqual(self.answers(before, args), (base, base + 1))
            self.assertEqual(self.answers(trial, args), (base, base + 1))
            expected = self.answers(after, args)
            actual = self.answers(coupled, args)
            self.assertEqual(expected, (base, base + 2))
            self.assertEqual(actual, (base + 1, base + 2))
            if actual[0] != expected[0]:
                violations.append((args, expected, actual))

        # 已知反例：撤回共享调用，不补改受保护的「原来」。
        self.assertEqual(len(violations), 343)
        self.assertEqual(violations[0], ((0, 0, 0), (0, 2), (1, 2)))
