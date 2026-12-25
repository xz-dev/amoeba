"""Exercise the installed host from independently authored questions and .al drafts."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from amoeba_replay import replay


FEES = Path(__file__).resolve().parents[2] / 'examples/fees'
QUESTION = FEES / 'question.json'
FIX = FEES / 'correction.al'


class Replay(unittest.TestCase):
    def cli(self, *args, status=0):
        result = subprocess.run([sys.executable, '-B', '-m', 'amoeba_cli', *args],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, status, result.stderr + result.stdout)
        self.assertEqual(result.stderr, '')
        return result.stdout

    def test_one_edit_changes_only_the_boundary(self):
        original = self.cli('replay', QUESTION, '--allow-simulation', status=1)
        self.assertIn('100', original)
        self.assertIn('预期 0，实际 8', original)
        self.assertIn('3/3', original)
        fixed = json.loads(self.cli('--json', 'replay', QUESTION, '--candidate', FIX,
                                    '--allow-simulation'))
        self.assertEqual(fixed['status'], 'supported')
        self.assertEqual(fixed['real_observation'], 'not_observed')
        self.assertEqual([row['actual'] for row in fixed['rows']], [8, 0, 0])
        self.assertEqual(fixed['preserve'], ['99', '101'])
        self.assertNotEqual(fixed['snapshot'], fixed['baseline'])
        self.assertTrue(fixed['rows'][0]['preserved'])
        self.assertEqual(fixed['rows'][1]['observation']['lookups'][0]['name'], '运费')

    def test_selection_and_permission_never_redefine_the_question(self):
        selected = json.loads(self.cli('replay', QUESTION, '--case', '99', '--case', '101',
                                       '--allow-simulation', '--json', status=1))
        self.assertEqual((selected['status'], selected['checked'], selected['required']), ('pending', 2, 3))
        self.assertEqual(selected['rows'][1]['gap'], 'not_selected')
        preview = json.loads(self.cli('replay', QUESTION, '--json', status=1))
        self.assertEqual(preview['version'], selected['version'])
        self.assertEqual(preview['checked'], 0)
        for row in preview['rows']:
            self.assertNotIn('observation', row)
            self.assertEqual(row['gap'], 'not_authorized')

    def fixture(self):
        root = Path(self.enterContext(TemporaryDirectory(dir='/var/tmp')))
        self.source = root / 'reports.al'
        self.source.write_text('日报(){return 8} 月报(){return 8}')
        self.question = root / 'question.json'
        self.draft = root / 'work.al'
        self.draft.write_text('日报(){return 8} 月报(){return 0}')
        self.data = dict(origin='只免月报，日报不变', source='reports.al', preserve=['daily'],
                         baseline={'reports.al': sha256(self.source.read_bytes()).hexdigest()},
                         cases={name: dict(entry=entry, args=[], responses=[])
                                for name, entry in [('daily', '日报'), ('monthly', '月报')]},
                         expected={'daily': 8, 'monthly': 0})
        self.question.write_text(json.dumps(self.data))

    def test_preserved_entry_is_checked_against_both_sources(self):
        self.fixture()
        complete = replay(self.question, candidate=self.draft, allow_simulation=True)
        self.assertEqual(complete['status'], 'supported')
        self.assertEqual(complete, replay(self.question, candidate=self.draft, allow_simulation=True))
        partial = replay(self.question, candidate=self.draft, cases=['monthly'], allow_simulation=True)
        self.assertEqual((partial['status'], partial['checked']), ('pending', 1))
        self.assertEqual(partial['rows'][0]['gap'], 'not_selected')
        self.draft.write_text('日报(){return 0} 月报(){return 0}')
        self.data['expected']['daily'] = 0
        self.question.write_text(json.dumps(self.data))
        changed = replay(self.question, candidate=self.draft, allow_simulation=True)
        self.assertNotEqual(complete['version'], changed['version'])
        self.assertEqual(changed['status'], 'counterexample')
        self.assertFalse(changed['rows'][0]['preserved'])
        self.assertEqual(changed['rows'][0]['original']['result'], 8)

    def test_a_new_question_is_not_a_recheck_of_the_pinned_one(self):
        self.fixture()
        self.draft.write_text('日报(){return 0} 月报(){return 0}')
        args = ['replay', self.question, '--candidate', self.draft, '--allow-simulation', '--json']
        original = json.loads(self.cli(*args, status=1))
        self.assertEqual(original['status'], 'counterexample')
        pin = original['version']
        self.data['expected']['daily'] = 0
        self.data['preserve'] = []
        self.question.write_text(json.dumps(self.data))
        self.assertEqual(json.loads(self.cli(*args))['status'], 'supported')
        self.assertIn('原题版本不符', self.cli(*args, '--question-sha256', pin, status=2))

    def test_derivation_is_checked_against_the_current_question_and_observations(self):
        self.fixture()
        proof = self.question.with_name('proof.json')
        args = ['replay', self.question, '--candidate', self.draft, '--allow-simulation']
        result = json.loads(self.cli(*args, '--json'))
        proof.write_text(json.dumps(result))
        self.assertIn('独立指定原题', self.cli(*args, '--derivation', proof, status=2))
        args += ['--derivation', proof, '--question-sha256', result['version']]
        self.assertIn('推导：已核对', self.cli(*args))
        result['rows'][0].pop('original')
        proof.write_text(json.dumps(result))
        self.assertIn('daily · 缺叶子证据 · original', self.cli(*args, status=1))
        self.draft.write_text('日报(){return 0} 月报(){return 0}')
        changed = json.loads(self.cli(*args, '--json', status=1))
        self.assertEqual(changed['status'], 'counterexample')
        self.assertIn({'reason': 'premise', 'field': 'snapshot'}, changed['derivation']['gaps'])

    def test_invalid_attachments_never_erase_direct_results(self):
        self.fixture()
        proof = self.question.with_name('prior.json')
        args = ['replay', self.question, '--candidate', self.draft, '--allow-simulation',
                '--question-sha256', sha256(self.question.read_bytes()).hexdigest()]
        correct = json.loads(self.cli(*args, '--derivation', proof, '--json', status=1))
        self.assertEqual((correct['direct_status'], correct['status']), ('supported', 'pending'))
        self.draft.write_text('日报(){return 0} 月报(){return 0}')
        original = json.loads(self.cli(*args, '--json', status=1))
        for text in (None, '{}', '{"rows":[{}]}', '{'):
            if text is not None:
                proof.write_text(text)
            result = json.loads(self.cli(*args, '--derivation', proof, '--json', status=1))
            self.assertEqual((result['status'], result['direct_status']), ('counterexample', 'counterexample'))
            self.assertEqual(result['rows'], original['rows'])
            self.assertEqual((result['checked'], result['required']), (2, 2))
            self.assertEqual(result['derivation']['status'], 'invalid')
        text = self.cli(*args, '--derivation', proof, status=1)
        self.assertIn('推导材料无效', text)
        self.assertIn('预期 8，实际 0', text)

    def test_missing_expectation_renamed_entry_and_changed_environment(self):
        self.fixture()
        self.draft.write_text('日报(){return 8} 新月报(){return 0}')
        del self.data['expected']['daily']
        self.question.write_text(json.dumps(self.data))
        report = replay(self.question, candidate=self.draft, allow_simulation=True)
        self.assertEqual(report['status'], 'pending')
        self.assertEqual([r['gap'] for r in report['rows']], ['missing_expectation', 'unresolved_entry'])
        miss, = report['rows'][1]['observation']['lookups']
        self.assertEqual((miss['name'], miss['candidates']), ('月报', []))
        other = replay(self.question, candidate=self.draft, externals=['发送'])
        self.assertNotEqual(other['snapshot'], report['snapshot'])
        self.assertEqual(other['environment']['externals'], ['发送'])

    def test_baseline_and_candidate_are_not_interchangeable(self):
        self.fixture()
        self.draft.write_text('from ./new.al import 改价\n月报(){return 改价()}')
        with self.assertRaisesRegex(ValueError, '未固定'):
            replay(self.question, candidate=self.draft, allow_simulation=True)
        self.source.write_text('日报(){return 0} 月报(){return 0}')
        with self.assertRaisesRegex(ValueError, '基线'):
            replay(self.question, allow_simulation=True)

    def test_retargeting_two_links_cannot_preserve_the_baseline(self):
        self.fixture()
        root = self.source.parent
        a, b = root / 'a.al', root / 'b.al'
        a.write_text('取值(){return 8}')
        b.write_text('取值(){return 0}')
        self.source.write_text('import ./left.al as left\nimport ./right.al as right\n'
                               '日报(){return right.取值()} 月报(){return left.取值()}')
        left, right = root / 'left.al', root / 'right.al'
        left.symlink_to(a)
        right.symlink_to(b)
        self.data['baseline'] = {p.name: sha256(p.read_bytes()).hexdigest() for p in (self.source, a, b)}
        self.question.write_text(json.dumps(self.data))
        left.unlink()
        right.unlink()
        left.symlink_to(b)
        right.symlink_to(a)
        with self.assertRaisesRegex(ValueError, '基线'):
            replay(self.question, allow_simulation=True)

    def test_the_draft_cannot_smuggle_in_an_oracle_or_replace_permission(self):
        self.fixture()
        payload = self.question.read_text()
        for invalid in [payload.replace('"origin":', '"origin":"x","origin":'),
                        json.dumps({**self.data, 'cases': {}, 'expected': {}, 'preserve': []}),
                        json.dumps({**self.data, 'allow_simulation': True})]:
            with self.subTest(invalid=invalid):
                self.question.write_text(invalid)
                with self.assertRaises(ValueError):
                    replay(self.question)
        self.question.write_text(payload)
        self.draft.write_text(payload)
        with self.assertRaises(ValueError):
            replay(self.question, candidate=self.draft, allow_simulation=True)

    def test_false_is_not_the_expected_integer_zero(self):
        self.fixture()
        self.draft.write_text('日报(){omit} 月报(){return false}')
        report = replay(self.question, candidate=self.draft, allow_simulation=True)
        self.assertEqual(report['status'], 'counterexample')
        self.assertEqual(report['rows'][0]['status'], 'pending')
        self.assertEqual(report['rows'][1]['status'], 'counterexample')
        self.assertEqual(report['checked'], 1)
