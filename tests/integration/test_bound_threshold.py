"""Check fixed Python fee fixtures outside Amoeba. Cache comparisons, never executions."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from amoeba_evidence import inspect
from amoeba_recheck import Rechecks


FEES = Path(__file__).resolve().parents[2] / 'examples/fees'
AMOUNTS = tuple(range(99, 122))
PROGRAM = '''import sys
amounts = [int(x) for x in sys.stdin]
fee = sum(0 if x >= 100 else 8 for x in amounts)
print(fee)
'''


class BoundThreshold(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(TemporaryDirectory(dir='/var/tmp')))
        self.root = self.work / 'external'
        self.root.mkdir()
        self.entry = self.root / 'fee.py'
        self.note = self.work / 'map.json'
        self.note.write_text(json.dumps(dict(question='普通订单的运费，单位为整数元',
            regions=[dict(id='total', file='fee.py', text='print(fee)')],
            links=[dict(definition='整批费用', regions=['total'], dependencies=[])])))
        self.cache = Rechecks(verify=True)

    def inspect(self, **kw):
        return inspect(self.note, self.root, model=FEES / 'batch.al', **kw)

    def run_fixture(self, program, samples):
        self.entry.write_text(program)
        binding = self.inspect()['links'][0]['binding']
        observations = {}
        for sample in samples:
            raw = ''.join(f'{amount}\n' for amount in sample)
            proc = subprocess.run([sys.executable, '-IBS', self.entry], input=raw, text=True,
                                  capture_output=True, cwd=self.root, env={}, timeout=5, check=True)
            self.assertEqual(proc.stderr, '')
            observations[sample] = dict(kind='observation', source='external fee.py', entry='fee.py',
                binding=binding, target=0, probe='stdout', input=raw, output=proc.stdout, hits=[],
                execution=dict(status='exited', exit_code=proc.returncode))
        return observations

    def review(self, observations, threshold):
        paths, confirmations = [], []
        for sample, run in observations.items():
            expected = sum(8 for amount in sample if amount < threshold)
            rule = dict(kind='expectation', source='ordinary per-order policy', entry='fee.py',
                        binding=run['binding'], target=0, probe='stdout', input=run['input'], expected=f'{expected}\n')
            for item in (run, rule):
                path = self.work / f'{len(paths)}.json'
                raw = json.dumps(item).encode()
                path.write_bytes(raw)
                paths.append(path)
                confirmations.append(sha256(raw).hexdigest())
        options = dict(records=paths, confirmations=confirmations)
        result = self.inspect(**options, reuse=self.cache)
        counts = result.pop('reuse')
        self.assertEqual(result, self.inspect(**options))
        records = {r['digest']: r for r in result['records']}
        failures = {records[c['observation']]['input'] for c in result['comparisons']
                    if c['status'] == 'counterexample'}
        return result['review']['status'], failures, counts['recomputed'], counts['verified']

    def test_requirement_only_and_implementation_change(self):
        samples = [(x,) for x in AMOUNTS]
        old = self.run_fixture(PROGRAM, samples)
        self.assertEqual(self.review(old, 100), ('supported', set(), 23, 0))
        changed = {f'{x}\n' for x in range(100, 120)}
        self.assertEqual(self.review(old, 120), ('counterexample', changed, 20, 3))
        updated = self.run_fixture(PROGRAM.replace('>= 100', '> 120'), samples)
        self.assertEqual(self.review(old, 120), ('pending', set(), 0, 0))
        self.assertEqual(self.review(updated, 120), ('counterexample', {'120\n'}, 23, 0))

    def test_an_aggregate_discount_breaks_the_per_order_premise(self):
        aggregate = PROGRAM.replace('sum(0 if x >= 100 else 8 for x in amounts)',
                                    '0 if sum(amounts) >= 120 else 8 * len(amounts)')
        runs = self.run_fixture(aggregate, [(60,), (120,), (60, 60)])
        self.assertEqual(self.review(runs, 120), ('counterexample', {'60\n60\n'}, 3, 0))
