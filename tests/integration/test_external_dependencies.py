"""External evidence can be narrower than a notebook, never narrower than its known dependencies."""

from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from amoeba_evidence import inspect


class ExternalDependencies(unittest.TestCase):
    def setUp(self):
        work = Path(self.enterContext(TemporaryDirectory(dir='/var/tmp')))
        self.root = work / 'project'
        self.root.mkdir()
        self.model = work / 'model.al'
        self.model.write_text('日报(){return 1} 月报(){return 1}')
        self.note = work / 'note.json'
        self.saved = work / 'fixed.json'
        self.extra = ['client', 'transport', 'tool.lock', 'build.cfg', 'probe']
        for name in ['daily', 'monthly', *self.extra]:
            (self.root / name).write_text(name)
        self.plan = dict(question='各入口实际发送几次？',
                         regions=[dict(id=k, file=k, text=k) for k in ['daily', 'monthly']],
                         links=[dict(definition='日报', regions=['daily'], dependencies=self.extra),
                                dict(definition='月报', regions=['monthly'], dependencies=[])])

    def read(self, *, reopen=False, **options):
        if not reopen:
            self.note.write_text(json.dumps(self.plan))
        return inspect(self.saved if reopen else self.note, self.root, model=self.model, **options)

    def records(self, report, *, whole=False):
        paths, confirmations = [], []
        for target, link in enumerate(report['links']):
            key = report['binding'] if whole else link['binding']
            case = dict(binding=key, entry=link['definition'], target=target, input='6', probe='sends')
            for item in [dict(case, kind='observation', source='log', output='1', hits=[],
                              execution=dict(status='exited', exit_code=0)),
                         dict(case, kind='expectation', source='contract', expected='1')]:
                path = self.note.parent / f"{target}-{item['kind']}.json"
                raw = json.dumps(item).encode()
                path.write_bytes(raw)
                paths.append(path)
                confirmations.append(sha256(raw).hexdigest())
        return dict(records=paths, confirmations=confirmations)

    def test_one_changed_input_invalidates_only_its_uses(self):
        fixed = self.read(out=self.saved)
        options = self.records(fixed)
        self.assertEqual(self.read(reopen=True, **options)['review']['status'], 'supported')
        for name in ['daily', *self.extra]:
            with self.subTest(name=name):
                path = self.root / name
                path.write_text(name + '\nnew revision')
                result = self.read(reopen=True, **options)
                self.assertEqual(result['stale'], [name])
                self.assertEqual(result['dependents'][name], [0])
                self.assertEqual(result['links'][0]['invalidated_by'], [name])
                self.assertEqual([row['status'] for row in result['records']],
                                 ['stale', 'stale', 'confirmed', 'confirmed'])
                self.assertEqual(result['review']['status'], 'pending')
                self.assertEqual([p['status'] for p in result['comparisons']], ['match'])
                self.assertNotIn('output', result['records'][0])
                fresh = self.read(**options)
                self.assertNotEqual(fresh['links'][0]['binding'], fixed['links'][0]['binding'])
                self.assertEqual(fresh['links'][1]['binding'], fixed['links'][1]['binding'])
                self.assertEqual(fresh['review']['status'], 'pending')
                self.assertEqual(self.read(**self.records(fresh))['review']['status'], 'supported')
                path.write_text(name)
                options = self.records(fixed)
        (self.root / 'transport').unlink()
        missing = self.read(reopen=True, **options)
        self.assertEqual(missing['links'][0]['invalidated_by'], ['transport'])
        self.assertEqual(len(missing['comparisons']), 1)

    def test_missing_or_replaced_record_does_not_erase_an_independent_counterexample(self):
        options = self.records(self.read(out=self.saved))
        daily, _, monthly, _ = options['records']
        monthly.write_text(json.dumps(dict(json.loads(monthly.read_text()), output='2')))
        options['confirmations'][2] = sha256(monthly.read_bytes()).hexdigest()
        first = self.read(reopen=True, **options)
        self.assertEqual(first['review']['status'], 'counterexample')
        mismatch = first['comparisons'][1]
        daily.write_text(json.dumps(dict(json.loads(daily.read_text()), output='unreviewed result')))
        for change in ('replaced', 'invalid', 'deleted'):
            if change == 'invalid':
                daily.write_text('{')
            if change == 'deleted':
                daily.unlink()
            report = self.read(reopen=True, **options)
            self.assertEqual(report['comparisons'], [mismatch])
            self.assertEqual(report['review']['status'], 'counterexample')
            self.assertIn('unmatched_confirmation', report['review']['gaps'])
            self.assertNotIn('unreviewed result', json.dumps(report))
            if change == 'deleted':
                self.assertIn('unreadable_record', report['review']['gaps'])
            if change == 'invalid':
                self.assertIn('invalid_record', report['review']['gaps'])
            self.assertTrue(all('target' not in gap for gap in report['record_issues']))

    def test_an_identical_copy_and_a_missing_model_cannot_reuse_target_evidence(self):
        original = self.model
        fixed = self.read(out=self.saved)
        options = self.records(fixed)
        self.model = original.with_name('copy.al')
        self.model.write_bytes(original.read_bytes())
        for path in (self.model, original):
            if path == original:
                original.unlink()
                self.model = original
            result = self.read(reopen=True, **options)
            self.assertEqual(result['stale'], [str(original)])
            self.assertTrue(all(link['invalidated_by'] == [str(original)] for link in result['links']))
            self.assertEqual({r['status'] for r in result['records']}, {'stale'})
            self.assertFalse(result['comparisons'])
            self.assertEqual(result['review']['status'], 'pending')

    def test_shared_dependencies_unknown_scope_and_wrong_targets(self):
        self.plan['links'][1]['dependencies'] = ['tool.lock']
        fixed = self.read(out=self.saved)
        options = self.records(fixed)
        (self.root / 'tool.lock').write_text('upgraded')
        result = self.read(reopen=True, **options)
        self.assertEqual(result['dependents']['tool.lock'], [0, 1])
        self.assertFalse(result['comparisons'])
        (self.root / 'tool.lock').write_text('tool.lock')
        wrong = options['records'][0]
        item = json.loads(wrong.read_bytes())
        wrong.write_text(json.dumps(dict(item, hits=['monthly'])))
        with self.assertRaisesRegex(ValueError, '观察点'):
            self.read(reopen=True, records=[wrong])
        del self.plan['links'][1]['dependencies']
        draft = self.read()
        self.assertNotIn('binding', draft['links'][1])
        whole = self.records(draft, whole=True)
        (self.root / 'client').write_text('changed')
        self.assertFalse(self.read(**whole)['comparisons'])

    def test_dependencies_are_not_searched_or_copied_as_passages(self):
        (self.root / 'tool.lock').write_bytes(b'\xffdaily')
        self.read(out=self.saved)
        (self.root / 'daily').unlink()
        report = self.read(reopen=True)
        self.assertEqual(report['candidates']['daily'], [])
        self.assertNotIn('ÿ', self.saved.read_text())
        (self.root / 'daily').write_text('daily')
        for bad in [['../model.al'], ['client', 'client'], 'client', [None]]:
            self.plan['links'][0]['dependencies'] = bad
            with self.assertRaises(ValueError):
                self.read()
