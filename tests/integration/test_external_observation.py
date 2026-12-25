"""An observation belongs to one version and probe. Reading it never runs its command."""

from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from amoeba_cli import main
from amoeba_evidence import compare_outputs, inspect, review_translation


class ExternalObservation(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(TemporaryDirectory(dir='/var/tmp')))
        self.root = Path('examples/fees/original')
        self.model = Path('examples/fees/batch.al')
        self.notes = Path('examples/fees/mapping.json')
        binding = inspect(self.notes, self.root, model=self.model)['binding']
        case = dict(binding=binding, entry='fees', input='100\n')
        self.run_data = dict(case, kind='observation', source='run/7', hits=['门槛'], probe='stdout',
                             output='8\n', execution={'status': 'exited', 'exit_code': 0})
        self.rule = dict(case, kind='expectation', source='rule/2', expected='0\n', probe='stdout')

    def review(self, *items, status=1, confirmed=True, saved=None, human=False):
        args = ['amoeba', 'inspect', str(self.notes), '--model', str(self.model), '--root', str(self.root)]
        if not human:
            args.append('--json')
        if saved:
            args.extend(['--out', str(saved)])
        for index, data in enumerate(items):
            text = json.dumps(data).encode()
            path = self.work / f'{index}.json'
            path.write_bytes(text)
            args.extend(['--record', str(path)])
            if confirmed:
                args.extend(['--confirm-record', sha256(text).hexdigest()])
        with (patch.object(sys, 'argv', args), redirect_stdout(StringIO()) as output,
              patch('subprocess.Popen') as launch, patch('os.system') as shell):
            self.assertEqual(main(), status, output.getvalue())
        launch.assert_not_called()
        shell.assert_not_called()
        return output.getvalue() if human else json.loads(output.getvalue())

    def test_compare_and_follow_the_actual_probe_in_both_directions(self):
        report = self.review(self.run_data, self.rule)
        self.assertEqual(report['review']['status'], 'counterexample')
        pair, = report['comparisons']
        self.assertEqual(pair['status'], 'counterexample')
        observed = report['records'][0]
        self.assertEqual(observed['execution']['exit_code'], 0)
        self.assertEqual(observed['model_links'], [0, 1])
        self.assertEqual(report['links'][1]['observations'], [observed['digest']])
        self.assertEqual(report['links'][1]['call'], '按金额计费')
        self.assertEqual(observed['coverage']['费用'], 'unknown')
        text = self.review(self.run_data, self.rule, human=True)
        for word in ['发现反例', '退出码 0', 'stdout', '#1', '按金额计费']:
            self.assertIn(word, text)
        passed = self.review(dict(self.run_data, output='0\n'), self.rule, status=0)
        self.assertEqual(passed['review']['status'], 'supported')

    def test_stdout_can_refute_one_model_target_without_internal_hits(self):
        row = dict(self.run_data, hits=[], target=1)
        rule = dict(self.rule, target=1)
        report = self.review(row, rule)
        run, expected = report['records']
        self.assertEqual(run['target'], 1)
        self.assertEqual(run['coverage'], {'门槛': 'unknown', '费用': 'unknown'})
        self.assertEqual(run['model_links'], [])
        definition, call = report['links']
        self.assertEqual(definition['checks'], [])
        self.assertEqual(call['checks'], [run['digest'], expected['digest']])
        self.assertEqual(call['observations'], [])
        self.assertEqual(report['comparisons'], [dict(observation=run['digest'], expectation=expected['digest'],
                                                     status='counterexample')])
        self.assertIn('核对目标 #1', self.review(row, rule, human=True))
        for other in [self.rule, dict(rule, target=0)]:
            different = self.review(row, other)
            self.assertEqual(different['review']['status'], 'pending')
            self.assertFalse(different['comparisons'])
        hit = self.review(dict(row, hits=['门槛']), rule)
        self.assertEqual(hit['links'][0]['checks'], [])
        self.assertEqual(hit['records'][0]['model_links'], [0, 1])

    def test_target_indices_are_local_to_a_confirmed_binding(self):
        for target in (-1, 2, False, '1', None):
            self.review(dict(self.run_data, target=target), status=2)
            self.review(dict(self.rule, target=target), status=2)
        for report in (self.review(dict(self.run_data, binding='old', target=2)),
                       self.review(dict(self.run_data, target=1), confirmed=False, status=0)):
            self.assertNotIn('target', report['records'][0])
            self.assertTrue(all(not link['checks'] for link in report['links']))

    def test_failures_with_partial_output_are_not_business_answers(self):
        for state in ('unavailable', 'not_run', 'skipped', 'no_samples', 'timeout', 'exited'):
            with self.subTest(state=state):
                execution = {'status': state}
                row = dict(self.run_data, execution=execution)
                if state == 'exited':
                    execution['exit_code'] = 7
                elif state != 'timeout':
                    row.pop('output')
                    row['hits'] = []
                result = self.review(row, self.rule)
                self.assertEqual(result['review']['status'], 'pending')
                gap = 'abnormal_exit' if state == 'exited' else state
                self.assertIn(gap, result['review']['gaps'])
                self.assertNotIn('counterexample', [p['status'] for p in result['comparisons']])
                if state not in ('exited', 'timeout'):
                    self.assertEqual(result['real_observation'], 'not_observed')
                    self.assertEqual(result['records'][0]['model_links'], [])

    def test_no_output_wrong_probe_or_missing_required_hit_is_not_success(self):
        row = dict(self.run_data, output='0\n')
        for missing in (dict(self.rule, probe='stderr'), dict(self.rule, required_hits=['费用'])):
            report = self.review(row, missing)
            self.assertIn('missing_observation', report['review']['gaps'])
        row.pop('output')
        self.assertIn('missing_observation', self.review(row, self.rule)['review']['gaps'])
        self.assertEqual(self.review(dict(row, output=''), dict(self.rule, expected=''), status=0)
                         ['review']['status'], 'supported')

    def test_counterexample_survives_other_gaps_and_different_inputs_do_not_match(self):
        extra = dict(self.run_data, source='other', execution={'status': 'timeout'})
        report = self.review(self.run_data, extra, self.rule)
        self.assertEqual(report['review']['status'], 'counterexample')
        self.assertIn('timeout', report['review']['gaps'])
        for key in ('entry', 'input'):
            mismatched = self.review(self.run_data, dict(self.rule, **{key: 'other'}))
            self.assertEqual(mismatched['review']['status'], 'pending')
            self.assertFalse(mismatched['comparisons'])
        stale = self.review(dict(self.run_data, binding='old'), self.rule)
        self.assertEqual(stale['records'][0]['status'], 'stale')
        self.assertEqual(stale['records'][0]['model_links'], [])
        self.assertNotIn('output', stale['records'][0])

    def test_browsing_legacy_history_is_not_a_partial_pass(self):
        run = dict(self.run_data, output='0\n')
        rule = self.rule.copy()
        del run['execution'], rule['probe']
        other = dict(rule, input='99\n', expected='8\n')
        for rows in [(run,), (run, other)]:
            self.assertEqual(self.review(*rows, status=0)['review']['status'], 'view_only')
        partial = self.review(run, rule, other)
        self.assertEqual(partial['comparisons'][0]['status'], 'match')
        self.assertEqual(partial['review'], {'status': 'pending', 'gaps': ['missing_observation']})
        self.assertEqual(self.review(self.rule)['review']['status'], 'pending')

    def test_probe_requirements_are_local_to_each_run(self):
        out = dict(self.run_data, output='0\n', hits=[])
        other = dict(out, probe='stderr', output='warning', hits=['费用'])
        rule = dict(self.rule, probe='stderr', expected='warning', required_hits=['费用'])
        both = self.review(out, other, self.rule, rule, status=0)
        self.assertEqual([p['status'] for p in both['comparisons']], ['match', 'match'])
        self.assertEqual(both['records'][0]['model_links'], [])
        self.assertEqual(both['links'][0]['observations'], [both['records'][1]['digest']])
        missing = self.review(out, other, dict(self.rule, required_hits=['费用']), rule)
        self.assertEqual(missing['review'], {'status': 'pending', 'gaps': ['missing_observation']})
        self.assertIn('missing_observation', self.review(out, self.rule, rule)['review']['gaps'])
        self.assertIn('not_independent', self.review(out, dict(self.rule, source='run/7'))['review']['gaps'])
        old = out.copy()
        del old['execution']
        self.assertEqual(self.review(old, self.rule)['comparisons'], [])

    def test_command_alone_and_failure_reason(self):
        row = dict(self.run_data, hits=[], execution={'status': 'not_run', 'argv': ['fees', '$(false)']})
        del row['output']
        report = self.review(row)
        self.assertEqual(report['review'], {'status': 'pending', 'gaps': ['not_run']})
        self.assertEqual(report['links'][0]['observations'], [])
        self.assertEqual(report['real_observation'], 'not_observed')
        timeout = dict(self.run_data, execution={'status': 'timeout', 'reason': '超过 2 秒'})
        text = self.review(timeout, self.rule, human=True)
        self.assertIn('超过 2 秒', text)
        self.assertIn('不作业务对照', text)
        self.assertNotIn('发现反例', text)

    def test_no_implicit_command_or_ambient_data_and_no_unconfirmed_output(self):
        text = '$(echo "$TOKEN"); > marker'
        row = dict(self.run_data, execution=dict(self.run_data['execution'], argv=['fees', text], cwd='/work'))
        saved = self.work / 'note.json'
        with patch.dict('os.environ', TOKEN='ambient-secret'):
            result = self.review(row, self.rule, saved=saved)
        self.assertEqual(result['records'][0]['execution']['argv'], ['fees', text])
        self.assertNotIn('ambient-secret', json.dumps(result))
        self.assertNotIn('argv', saved.read_text())
        self.assertNotIn('observations', saved.read_text())
        self.notes = saved
        self.assertEqual(result['binding'], self.review(row, self.rule)['binding'])
        unconfirmed = self.review(row, self.rule, confirmed=False, status=0)
        self.assertNotIn('output', unconfirmed['records'][0])
        self.assertNotIn('execution', unconfirmed['records'][0])
        self.assertEqual(unconfirmed['review']['status'], 'view_only')

    def test_relabelled_and_delegated_references_are_not_independent(self):
        endpoint = ('version-A', 'fees')
        actual = dict(self.run_data, status='confirmed', version=endpoint[0], case=100, value=0, output='0\n')
        for identity, calls in [(endpoint, []), (('version-B', 'wrapper'), [endpoint])]:
            reference = dict(actual, source='other label', version=identity[0], entry=identity[1])
            report = compare_outputs(100, 0, actual, reference, reference_calls=calls)
            self.assertEqual(report['status'], 'pending')
            self.assertEqual(report['independence'], 'not_independent')
            self.assertEqual(report['reference']['status'], 'match')
        other = dict(actual, version='version-C', source='independent-run', entry='run')
        unknown = compare_outputs(100, 0, actual, other, reference_calls=None)
        self.assertEqual((unknown['independence'], unknown['status']), ('unknown', 'pending'))

    def test_untrusted_actual_does_not_withdraw_a_known_reference_error(self):
        wrong = dict(self.run_data, status='confirmed', version='python', case=100, value=8)
        for actual in [None, {'status': 'unconfirmed'}, dict(wrong, status='stale')]:
            report = compare_outputs(100, 0, actual, wrong, reference_calls=[])
            self.assertEqual(report['actual']['status'], 'pending')
            self.assertEqual(report['reference']['status'], 'counterexample')
            self.assertEqual(report['independence'], 'unknown')
            self.assertEqual(report['status'], 'counterexample')
        both = compare_outputs(100, 0, wrong, wrong, reference_calls=[])
        self.assertEqual(both['independence'], 'not_independent')
        self.assertEqual(both['reference']['status'], 'counterexample')

    def test_missing_observation_never_masks_the_other_counterexample(self):
        actual = dict(self.run_data, status='confirmed', version='version-A', case=100, value=8)
        reference = dict(source='generated', status='confirmed', version='version-B', entry='run', case=100, value=0,
                         input='{"args":[100],"responses":[]}', output='{"result":0}', probe='result',
                         execution={'status': 'exited', 'exit_code': 0})
        self.assertEqual(compare_outputs(100, 0, None, reference, reference_calls=[])['status'], 'pending')
        for partial in [None, dict(reference, execution={'status': 'timeout'}), dict(reference, value=None),
                        dict(reference, case=101), dict(reference, probe=''), dict(reference, status='stale'),
                        {k: v for k, v in reference.items() if k != 'status'}]:
            result = compare_outputs(100, 0, actual, partial, reference_calls=[])
            self.assertEqual(result['status'], 'counterexample')
            self.assertEqual(result['actual']['status'], 'counterexample')
            self.assertEqual(result['reference']['status'], 'pending')

    def test_fidelity_survives_a_policy_change_and_partial_evidence_is_local(self):
        old = dict(self.run_data, status='confirmed', version='before', case=100, value=8)
        draft = dict(old, source='translation', version='draft', entry='run', input='[100]', hits=[])
        def review(original, translation, expected=0, **options):
            return review_translation(100, expected, original, translation, reference_calls=[],
                                      may_change=False, **options)

        for expected, verdict in ((None, 'pending'), (0, 'counterexample'), (8, 'match')):
            report = review(old, draft, expected)
            self.assertEqual(report['fidelity'], 'match')
            self.assertEqual(report['actual']['status'], verdict)
            self.assertEqual(report['reference']['status'], verdict)
            self.assertEqual(report['actual']['record']['value'], 8)
        self.assertEqual(review(None, draft)['reference']['status'], 'counterexample')
        self.assertEqual(review(old, None)['actual']['status'], 'counterexample')
        fixed = dict(draft, value=0, output='0\n')
        new = dict(fixed, version='after', source='changed', entry='fees')
        blocked = review(old, fixed, replacement=new)
        self.assertIn('changed_preserved_behavior', blocked['delivery']['violations'])
        self.assertEqual(review(old, old)['independence'], 'not_independent')
        for bad, reason in [(dict(old, status='stale'), 'stale'), (dict(old, case=99), 'unbound_observation')]:
            one = review(bad, fixed)
            self.assertEqual(one['actual']['gap'], reason)
            self.assertEqual((one['reference']['status'], one['fidelity']), ('match', 'pending'))

    def test_no_event_probe_differs_from_an_observed_missing_event(self):
        actual = dict(self.run_data, status='confirmed', version='old', case=100, value=8)
        draft = dict(actual, version='draft', source='translator', events=['audit'])
        for events, verdict in [(None, 'pending'), ([], 'counterexample'), (['audit'], 'match')]:
            record = dict(actual, events=events)
            report = compare_outputs(100, 8, record, draft, reference_calls=[], expected_events=['audit'])
            self.assertEqual(report['fidelity'], verdict)
            self.assertEqual(report['actual']['status'], verdict)
        skipped = dict(actual, execution={'status': 'skipped'}, hits=[])
        del skipped['output']
        check = compare_outputs(100, 8, skipped, draft, reference_calls=[])
        self.assertEqual(check['actual']['gap'], 'skipped')
        self.assertEqual(check['reference']['status'], 'match')

    def test_malformed_execution_and_unbound_points_rejected(self):
        for execution in ({'status': 'exited'}, {'status': 'exited', 'exit_code': False},
                          {'status': 'timeout', 'exit_code': 0}, {'status': 'ok'},
                          {'status': 'exited', 'exit_code': 0, 'env': {'TOKEN': 'secret'}},
                          {'status': 'exited', 'exit_code': 0, 'argv': 'not a vector'}, {'status': 'skipped'}):
            self.review(dict(self.run_data, execution=execution), self.rule, status=2)
        self.review(self.run_data, dict(self.rule, required_hits=['未知']), status=2)
