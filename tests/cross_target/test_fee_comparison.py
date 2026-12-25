"""Compare ordinary orders in yuan. Never execute the recorded AWK command."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from amoeba_evidence import inspect, review_translation
from amoeba_replay import replay


FEES = Path(__file__).resolve().parents[2] / 'examples/fees'
QUESTION = FEES / 'question.json'
# The archived question and the reviewed extract are independent of the working translation.
QUESTION_VERSION = 'd0530e202f4b66a603e18fd718399d599b36cd0d7454aaee98e46fb6a0a04834'
OBSERVATIONS = '32764d815b16771ffb012dea5086b007088d159ed7e78f11a372f482b7cebc68'


def recorded(case, variant):
    excerpt = (FEES / 'awk-observations.json').read_bytes()
    if sha256(excerpt).hexdigest() != OBSERVATIONS:
        raise ValueError('historical observations changed; review the source before reuse')
    data = json.loads(excerpt)
    log = data['variants'][variant]
    original = (FEES / 'original/fees.awk').read_bytes()
    op, jump = variant.encode().split()
    version = sha256(original.replace(b'>=', op).replace(b'next', jump)).hexdigest()
    model = (FEES / 'batch.al').read_bytes()
    start, end = data['model_utf8_bytes']
    if (version != log['source_sha256'] or sha256(model).hexdigest() != data['model_sha256']
            or not model[start:end].decode().startswith(data['definition'] + '(')
            or data['entry'] != '/input/fees.awk' or data['target'] != 1 or data['hits']):
        raise ValueError('recorded fixture no longer matches the original binding')
    # The single-line input is a different wire format, not a different business case.
    i = data['inputs'].index(f'{case}\n')
    raw = log['stdout'][i]
    amount = int(raw)
    if raw != f'{amount}\n' or data['probe'] != 'stdout':
        raise ValueError('expected a single integer line from stdout')
    return dict(case=case, source=f'awk-observations.json:{variant}:{i}', version=version, status='confirmed',
                binding=log['binding'], entry=data['entry'], target=data['target'], definition=data['definition'],
                model_sha256=data['model_sha256'], model_utf8_bytes=data['model_utf8_bytes'],
                input=data['inputs'][i], probe=data['probe'], hits=data['hits'], output=raw, value=amount,
                execution=dict(status='exited', argv=data['argv'], cwd=data['cwd'], exit_code=log['exit_codes'][i]))


def history(case, variant):
    try:
        return recorded(case, variant)
    except OSError:
        return None
    except ValueError:
        return {'status': 'stale'}


def generate(model, artifact):
    try:
        source = sha256(model.read_bytes()).hexdigest()
        generation = json.loads(subprocess.check_output([
            sys.executable, '-B', '-m', 'amoeba_cli', 'generate', str(model), '--entry', '运费',
            '--target', 'python', '--out', str(artifact), '--json'], timeout=15))
        if (generation['source_sha256'] != source or generation['entry'] != '运费'
                or generation['output_sha256'] != sha256(artifact.read_bytes()).hexdigest()
                or generation['possible_effects'] or not generation['origins']):
            return None
        return generation
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return None


def run_reference(model, artifact, generation, amount):
    if generation is None:
        return None
    request = json.dumps({'args': [amount], 'responses': []})
    record = dict(case=amount, source=model.name, version=generation['output_sha256'], status='confirmed',
                  entry='reference.py:run', input=request, probe='result', model_sha256=generation['source_sha256'],
                  definition=generation['entry'], origins=generation['origins'], unit=generation['unit'])
    try:
        proc = subprocess.run([sys.executable, '-IBS', artifact], cwd=artifact.parent, env={}, input=request,
                              text=True, capture_output=True, timeout=5)
    except subprocess.TimeoutExpired:
        return dict(record, execution={'status': 'timeout'})
    except OSError:
        return dict(record, execution={'status': 'unavailable'})
    record.update(execution=dict(status='exited', exit_code=proc.returncode), output=proc.stdout)
    if proc.returncode == 0:
        try:
            response = json.loads(proc.stdout)
        except json.JSONDecodeError:
            return record
        if isinstance(response, dict) and response.get('error', True) is None and response.get('events') == []:
            record['value'] = response.get('result')
    return record


def compare(model, variant, *, replacement=None):
    raw = QUESTION.read_bytes()
    if sha256(raw).hexdigest() != QUESTION_VERSION:
        raise ValueError('wrong question version')
    policy = json.loads(raw)
    try:
        simulated = replay(QUESTION, question_sha256=QUESTION_VERSION, candidate=model, allow_simulation=True)
        by_id = {r['id']: r for r in simulated['rows']}
    except OSError:
        by_id = {}
    with TemporaryDirectory(dir='/var/tmp') as tmp:
        artifact = Path(tmp) / 'reference.py'
        generation = generate(model, artifact)
        mapping = None
        if variant == '> next' and generation is not None:
            # Recover only the bytes for navigation. Do not rebind the historic run or execute the copy.
            try:
                source = (FEES / 'original/fees.awk').read_bytes().replace(b'>=', b'>')
                (Path(tmp) / 'fees.awk').write_bytes(source)
                mapping = inspect(FEES / 'translation.json', Path(tmp), model=model)
            except (OSError, ValueError):
                mapping = None
        for case, row in policy['cases'].items():
            amount, = row['args']
            if case != str(amount) or row['entry'] != '运费' or row['responses']:
                raise ValueError('expected a single ordinary order with no service responses')
            reference = run_reference(model, artifact, generation, amount)
            actual = history(amount, variant)
            check = review_translation(amount, policy['expected'][case], actual, reference,
                                       reference_calls=[], may_change=case not in policy['preserve'],
                                       replacement=history(amount, replacement) if replacement else None)
            if generation is None:
                check['reference']['gap'] = 'reference_unavailable'
            if variant == '> next' and (not mapping or mapping['model']['sha256'] != generation['source_sha256']
                                        or any(r['sha256'] != (actual or {}).get('version') for r in mapping['regions'])):
                check['mapping_gap'] = 'unbound_source'
                check['delivery']['gaps'].append('unbound_source')
                for judgment in (check, check['delivery']):
                    if judgment['status'] == 'supported':
                        judgment['status'] = 'pending'
            simulation = by_id.get(case, {})
            yield dict(check, origin=policy['origin'], question=QUESTION_VERSION, model=simulation.get('actual'),
                       mapping=mapping if 'mapping_gap' not in check else None,
                       unit='整数元', conversion='一行金额 → args[0]；一行运费 → result',
                       preserved=simulation.get('preserved'))


class Shipping(unittest.TestCase):
    def test_missing_endpoint_preserves_the_other_side_in_the_full_workflow(self):
        work = Path(self.enterContext(TemporaryDirectory(dir='/var/tmp')))
        model = FEES / 'current.al'
        with patch.dict(globals(), FEES=work):
            without_history = list(compare(model, '> next'))
            (work / 'awk-observations.json').write_text('{}')
            stale = list(compare(model, '> next'))
        without_model = list(compare(work / 'missing.al', '> next'))
        for rows, absent, present in [(without_history, 'actual', 'reference'), (stale, 'actual', 'reference'),
                                      (without_model, 'reference', 'actual')]:
            self.assertEqual([r['case'] for r in rows], [99, 100, 101])
            self.assertEqual([r[present]['status'] for r in rows], ['match', 'counterexample', 'match'])
            self.assertEqual(rows[1][absent]['status'], 'pending')
            self.assertEqual(rows[1]['status'], 'counterexample')
            self.assertTrue(all(r['fidelity'] == 'pending' for r in rows))
        self.assertEqual(stale[1]['actual']['gap'], 'stale')
        self.assertEqual(without_model[1]['reference']['gap'], 'reference_unavailable')
        with patch.dict(globals(), QUESTION=work / 'awk-observations.json'):
            with self.assertRaisesRegex(ValueError, 'wrong question'):
                list(compare(model, '> next'))

    def test_both_wrong_and_reference_only_correction(self):
        for model, results in [('current.al', [8, 8, 0]), ('correction.al', [8, 0, 0])]:
            rows = list(compare(FEES / model, '> next'))
            self.assertEqual([r['expected'] for r in rows], [8, 0, 0])
            self.assertEqual([r['model'] for r in rows], results)
            self.assertEqual([r['reference']['record']['value'] for r in rows], results)
            self.assertEqual([r['actual']['record']['value'] for r in rows], [8, 8, 0])
            self.assertEqual([r['status'] for r in rows], ['supported', 'counterexample', 'supported'])
            hundred = rows[1]
            self.assertEqual(hundred['actual']['status'], 'counterexample')
            self.assertEqual(hundred['reference']['status'], 'counterexample' if results[1] else 'match')
            self.assertEqual(hundred['actual']['record']['definition'], '整批费用')
            self.assertEqual(hundred['reference']['record']['definition'], '运费')
            self.assertEqual(hundred['actual']['record']['hits'], [])
            mapping = hundred['mapping']
            self.assertEqual(mapping['reverse']['门槛'], [0])
            self.assertEqual(mapping['links'][0]['definition'], '运费')
            self.assertEqual(mapping['real_observation'], 'not_observed')
            self.assertNotEqual(mapping['binding'], hundred['actual']['record']['binding'])
            self.assertEqual(hundred['fidelity'], 'match' if results[1] else 'counterexample')
            self.assertEqual(hundred['delivery']['status'], 'counterexample' if results[1] else 'pending')
            self.assertEqual([row['case'] for row in rows if row['may_change']], [100])

    def test_only_a_separate_replacement_can_complete_a_correction(self):
        rows = list(compare(FEES / 'correction.al', '> next', replacement='>= next'))
        self.assertEqual([r['delivery']['status'] for r in rows], ['supported'] * 3)
        self.assertEqual([r['fidelity'] for r in rows], ['match', 'counterexample', 'match'])
        self.assertEqual([r['preserved'] for r in rows], [True, None, True])
        hundred = rows[1]
        self.assertEqual(hundred['actual']['record']['value'], 8)
        self.assertEqual(hundred['replacement']['record']['value'], 0)
        self.assertNotEqual(hundred['actual']['record']['binding'], hundred['replacement']['record']['binding'])

    def test_original_and_correct_reference_meet_the_three_requirements(self):
        checks = list(compare(FEES / 'correction.al', '>= next'))
        self.assertEqual([row['status'] for row in checks], ['supported'] * 3)


if __name__ == '__main__':
    for name in ('current.al', 'correction.al'):
        for result in compare(FEES / name, '> next'):
            print(json.dumps(result, ensure_ascii=False))
