"""Only confirmed, current history can establish coverage or a counterexample."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


class History(unittest.TestCase):
    def setUp(self):
        work = Path(self.enterContext(TemporaryDirectory(dir='/var/tmp')))
        self.log = work / 'observation.json'
        self.policy = work / 'expectation.json'
        binding = self.inspect()['binding']
        case = dict(binding=binding, entry='fees', input='100\n')
        self.observation = dict(case, kind='observation', source='test-log-v1',
                                probe='entry-v1', hits=[], output='8\n')
        self.policy.write_text(json.dumps(dict(case, kind='expectation', source='policy-v2',
                                               expected='0\n')))

    def inspect(self, *args, status=0, allow_rejection=False):
        result = subprocess.run([sys.executable, '-B', '-m', 'amoeba_cli', 'inspect',
                                 'examples/fees/mapping.json', '--model', 'examples/fees/batch.al',
                                 '--root', 'examples/fees/original', '--json', *args],
                                capture_output=True, text=True, timeout=15)
        if not allow_rejection:
            self.assertEqual(result.returncode, status, result.stderr + result.stdout)
        else:
            self.assertIn(result.returncode, (1, 2))
        report = json.loads(result.stdout)
        if result.returncode and 'records' not in report:
            self.assertEqual(report['status'], 'error')
            return None
        return report

    def record(self, **changes):
        self.log.write_text(json.dumps(dict(self.observation, **changes)))

    def test_only_confirmed_hits_count(self):
        self.record(hits=['门槛'])
        report = self.inspect('--record', self.log)
        record, = report['records']
        self.assertEqual(record['status'], 'unconfirmed')
        self.assertEqual(report['real_observation'], 'not_observed')
        self.assertEqual(record['coverage'], {'门槛': 'unknown', '费用': 'unknown'})
        confirmed = self.inspect('--record', self.log, '--confirm-record', record['digest'])
        self.assertEqual(confirmed['real_observation'], 'historical')
        self.assertEqual(confirmed['records'][0]['coverage'], {'门槛': 'observed', '费用': 'unknown'})

    def test_entry_only_and_independently_confirmed_counterexample(self):
        self.record()
        args = ('--record', self.log, '--record', self.policy)
        draft = self.inspect(*args)
        observation, expectation = draft['records']
        self.assertEqual(draft['comparisons'], [])
        args += ('--confirm-record', observation['digest'])
        history = self.inspect(*args)
        self.assertEqual([r['status'] for r in history['records']], ['confirmed', 'unconfirmed'])
        self.assertEqual(history['real_observation'], 'historical')
        self.assertEqual(history['records'][0]['coverage'], {'门槛': 'unknown', '费用': 'unknown'})
        self.assertEqual(history['comparisons'], [])
        both = self.inspect(*args, '--confirm-record', expectation['digest'], status=1)
        self.assertEqual([r['status'] for r in both['records']], ['confirmed', 'confirmed'])
        self.assertEqual(both['comparisons'][0]['status'], 'counterexample')

    def assert_not_accepted(self, digest):
        report = self.inspect('--record', self.log, '--confirm-record', digest, allow_rejection=True)
        if report is not None:
            self.assertIn(report['records'][0]['status'], ('unconfirmed', 'stale'))
            self.assertEqual(report['real_observation'], 'not_observed')

    def test_matching_sources_do_not_count_as_an_independent_check(self):
        self.record(source='policy-v2', output='0\n')
        args = ('--record', self.log, '--record', self.policy)
        log, rule = self.inspect(*args)['records']
        report = self.inspect(*args, '--confirm-record', log['digest'], '--confirm-record', rule['digest'], status=1)
        self.assertEqual(report['comparisons'][0]['status'], 'not_independent')

    def test_other_inputs_remain_uncompared_and_approval_does_not_persist(self):
        self.record(input='99\n')
        args = ('--record', self.log, '--record', self.policy)
        log, rule = self.inspect(*args)['records']
        report = self.inspect(*args, '--confirm-record', log['digest'], '--confirm-record', rule['digest'])
        self.assertEqual(report['comparisons'], [])
        self.assertEqual(self.inspect(*args)['real_observation'], 'not_observed')
        self.record(input='99\n', hits=['费用'])
        self.assert_not_accepted(log['digest'])

    def test_no_self_certification_or_unbound_probe(self):
        for fields in ({'confirmed': True}, {'hits': ['不存在']}):
            self.record(**fields)
            self.assertEqual(self.inspect('--record', self.log, status=2), None)

    def test_changed_output_invalidates_confirmation(self):
        self.record()
        digest = self.inspect('--record', self.log)['records'][0]['digest']
        self.record(output='0\n')
        self.assert_not_accepted(digest)

    def test_stale_binding_cannot_be_confirmed_even_with_matching_digest(self):
        binding = self.observation['binding']
        self.record(binding=binding[:-1] + ('1' if binding.endswith('0') else '0'))
        report = self.inspect('--record', self.log, allow_rejection=True)
        self.assertIsNotNone(report)
        stale, = report['records']
        self.assertEqual(stale['status'], 'stale')
        self.assert_not_accepted(stale['digest'])
