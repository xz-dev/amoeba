import json
import subprocess
import sys
import unittest
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ROOT / 'docs/reports/12-structure-discovery'


class TrialExamples(unittest.TestCase):
    def assert_edge(self, edges, caller, target, start, call):
        (edge,) = edges
        self.assertEqual((edge['caller'], edge['target']), (caller, target))
        span = edge['span']
        self.assertEqual((span['start'], span['end']), (start, start + len(call)))

    def test_independent_trials(self):
        reports = json.loads(subprocess.check_output([sys.executable, '-B', ROOT / 'examples/graph/trials.py']))
        caller = (SOURCES / 'caller.al').read_bytes()
        self.assertEqual(sha256(caller).hexdigest(),
                         '41c1b053485686f21f5cc6254a3300f8f0b7dcd097936dd95f711d7e2b29c9b7')
        workshop = (SOURCES / 'workshop.al').read_bytes()
        self.assertEqual(sha256(workshop).hexdigest(),
                         '602b4ed40bb9a3cf187567a04b86aade842c4065759b0c790a0098b4e8e8bbd4')

        for owner, arg in [('本', 'x'), ('上游', 'y')]:
            report = reports[owner]
            self.assertEqual(report['baseline'], reports['unchanged']['baseline'])
            self.assertNotEqual(report['snapshot'], report['baseline'])
            card = report['nomination']
            self.assertEqual(card['domain'], [0, 1, 2])
            self.assertEqual(card['mapping'], {arg: 'a'})
            span = card['fragment']
            self.assertEqual(caller.decode()[span['start']:span['end']], f'{arg} + {arg}')
            self.assert_edge(report['added'], owner, '候', span['start'], f'候(a={arg})')
            self.assertTrue({'候', owner} <= set(report['required']))
        self.assertIn('上游', reports['本']['required'])
        self.assertNotEqual(reports['本']['snapshot'], reports['上游']['snapshot'])
        self.assertEqual(reports['forward']['baseline'], reports['shared']['baseline'])
        self.assertTrue({'原来', '另一侧', '拼接', '转交', '倍'} <= set(reports['shared']['required']))

        start = workshop.decode().index('拼接(v=n,w=m)')
        self.assert_edge(reports['forward']['removed'], '另一侧', '拼接', start, '拼接(v=n,w=m)')
        self.assert_edge(reports['forward']['added'], '另一侧', '转交', start, '转交(v=n,w=m)')
        self.assert_edge(reports['shared']['added'], '原来', '拼接', workshop.decode().index('x + y + y'),
                         '拼接(v=y,w=x)')

        for name, phase, entry, args, before, after in [
            ('本', 'current', '上游', [3], 13, 1),
            ('上游', 'current', '上游', [6], 25, 1),
            ('local', 'current', 'a', [6, 7], 13, 7),
            ('shared', 'followup', '原来', [1, 2, 3], 8, 9),
        ]:
            with self.subTest(name=name):
                report = reports[name]
                self.assertEqual((report['status'], report['decision']), ('withdraw', 'withdraw'))
                diff = report['first_difference']
                self.assertEqual((diff['phase'], diff['entry'], diff['args']), (phase, entry, args))
                self.assertEqual((diff['before']['result'], diff['after']['result']), (before, after))

        pending = reports['pending']
        self.assertEqual((pending['status'], pending['decision']), ('pending', 'pending'))
        self.assertTrue(pending['gaps'])
        self.assertIsNone(pending['first_difference'])
        self.assertEqual({gap['reason'] for gap in pending['gaps']}, {'budget'})
        self.assertEqual((pending['spent'], pending['budget']), (1, 1))
        missing = reports['missing_case']
        self.assertEqual(missing['status'], 'pending')
        self.assertEqual(missing['gaps'], [{'reason': 'missing_case', 'entry': '上游'}])
        self.assertLess(missing['spent'], missing['budget'])
        for name, reason in [('forward', 'forward_only'), ('unchanged', 'unchanged')]:
            report = reports[name]
            self.assertEqual((report['status'], report['decision'], report['reason']),
                             ('finite', 'keep_original', reason))
            self.assertIsNone(report['first_difference'])
