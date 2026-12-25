"""Returning the right integer is insufficient when cleanup is observable."""

import json
import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from amoeba_core import analyze, inquire, simulate
from amoeba_frontend import parse
from amoeba_recheck import Rechecks
from amoeba_replay import replay
from amoeba_sdk import Environment, Requirement, Unsupported

ROOT = Path(__file__).resolve().parents[2] / 'examples/cleanup'
QUESTION = ROOT / 'question.json'
EARLY = ROOT / 'early.al'
OPTIONS = {'allow_simulation': True, 'timeout_field': '超时'}


def original(responses, events):
    """Local stubs only. No resources acquired and no I/O performed."""
    def request(name):
        response = responses[len(events)]
        events.append({'name': name, 'args': {}, 'response': response})
        if response == 'T':
            raise TimeoutError(name)
        if response == 'D':
            raise PermissionError(name)

    try:
        try:
            request('读取')
            return 0
        except TimeoutError:
            return 1
        finally:
            request('关闭')
    except TimeoutError:
        return 2


class Cleanup(unittest.TestCase):
    def test_four_handled_exits_and_one_early_return_mutation(self):
        base = replay(QUESTION, **OPTIONS)
        self.assertEqual((base['status'], base['checked']), ('supported', 4))
        self.assertEqual(base['relation'], 'simulated_trace')
        fixed = {'SS': 0, 'TS': 1, 'ST': 2, 'TT': 2}
        self.assertEqual({r['id']: r['actual']['result'] for r in base['rows']}, fixed)
        for row in base['rows']:
            events = []
            self.assertEqual(original(row['id'], events), fixed[row['id']])
            self.assertEqual(row['actual'], {'result': fixed[row['id']], 'events': events, 'remaining': []})
            self.assertEqual([e['name'] for e in events], ['读取', '关闭'])
        cache = Rechecks(verify=True)
        for draft in (EARLY, None, EARLY):
            warm = replay(QUESTION, candidate=draft, reuse=cache, **OPTIONS)
            self.assertEqual(warm['rows'], replay(QUESTION, candidate=draft, **OPTIONS)['rows'])
        bad = {r['id']: r for r in warm['rows'] if r['status'] == 'counterexample'}
        self.assertEqual(set(bad), {'TS', 'TT'})
        self.assertEqual(bad['TS']['differences'], ['events', 'remaining'])
        self.assertEqual(bad['TT']['differences'], ['result', 'events', 'remaining'])
        for key, row in bad.items():
            self.assertEqual(row['actual'], {'result': 1, 'events': [{'name': '读取', 'args': {}, 'response': 'T'}],
                                             'remaining': [key[1]]})
        self.assertGreater(cache.verified, 0)

    def test_cli_shows_why_identical_returns_are_different(self):
        cmd = [sys.executable, '-B', '-m', 'amoeba_cli', 'replay', QUESTION, '--timeout-field', '超时',
               '--candidate', EARLY]
        preview = subprocess.run([*cmd, '--json'], capture_output=True, timeout=10, check=False)
        report = json.loads(preview.stdout)
        self.assertEqual((preview.returncode, report['checked']), (1, 0))
        self.assertFalse(any('observation' in row for row in report['rows']))
        trial = subprocess.run([*cmd, '--allow-simulation'], capture_output=True, text=True, timeout=10, check=False)
        self.assertEqual(trial.returncode, 1, trial.stderr)
        line = next(line for line in trial.stdout.splitlines() if line.startswith('TS '))
        self.assertIn('关闭', line)
        self.assertIn('剩余', line)
        self.assertIn('success', line)
        self.assertIn('timeout', line)

    def test_trace_premises_must_be_complete_and_fit_the_input(self):
        with TemporaryDirectory(dir='/var/tmp') as temp:
            path = Path(temp) / 'question.json'
            for change in ({'events': []}, {'result': None}, {'remaining': ['D']}, {'events': [{"name": "读取"}]}):
                q = json.loads(QUESTION.read_text())
                q['expected']['TS'].update(change)
                path.write_text(json.dumps(q))
                with self.assertRaises(ValueError):
                    replay(path, **OPTIONS)

    def test_wrong_prefix_survives_an_omission_and_preservation_covers_events(self):
        with TemporaryDirectory(dir='/var/tmp') as temp:
            draft = Path(temp) / 'candidate.al'
            draft.write_text('effect 关闭()\n处理(){结果=关闭() omit}')
            report = replay(QUESTION, candidate=draft, cases=['TS'], **OPTIONS)
            row = report['rows'][1]
            self.assertEqual((report['status'], report['checked']), ('counterexample', 0))
            self.assertEqual((row['gap'], row['differences']), ('explicit_hole', ['events']))
            self.assertNotIn('actual', row)
            draft.write_text('effect 读取()\n处理(){结果=读取() omit}')
            report = replay(QUESTION, candidate=draft, cases=['TS'], **OPTIONS)
            self.assertEqual(report['status'], 'pending')
            q = json.loads(QUESTION.read_text())
            q['preserve'] = ['TS']
            # A new requested result may agree with a candidate but violate the old obligation.
            q['expected']['TS']['events'].pop()
            q['expected']['TS']['remaining'] = ['S']
            q['expected']['SS'] = 0
            note = Path(temp) / 'q.json'
            note.write_text(json.dumps(q))
            (Path(temp) / 'close.al').write_bytes((ROOT / 'close.al').read_bytes())
            changed = replay(note, candidate=EARLY, **OPTIONS)
            self.assertEqual(changed['relation'], 'per_case')
            row = changed['rows'][1]
            self.assertEqual(row['differences'], [])
            self.assertFalse(row['preserved'])
            self.assertEqual(row['status'], 'counterexample')

    def test_prefix_can_refute_preservation_before_either_side_finishes(self):
        with TemporaryDirectory(dir='/var/tmp') as work:
            path = Path(work)
            note = path / 'question.json'
            draft = path / 'draft.al'
            original_source = (ROOT / 'close.al').read_bytes()
            (path / 'close.al').write_bytes(original_source)
            q = json.loads(QUESTION.read_text())
            q['preserve'] = ['TS']
            for first, verdict in [('关闭', 'counterexample'), ('读取', 'pending')]:
                q['expected']['TS']['events'][0]['name'] = first
                note.write_text(json.dumps(q))
                draft.write_text(f'effect {first}()\n处理(){{结果={first}() omit}}')
                report = replay(note, candidate=draft, cases=['TS'], **OPTIONS)
                row = report['rows'][1]
                self.assertEqual((report['status'], row['gap'], report['checked']), (verdict, 'explicit_hole', 0))
                self.assertEqual(row['original']['events'][0]['name'], '读取')
                if first == '关闭':
                    self.assertFalse(row['preserved'])
                else:
                    self.assertNotIn('preserved', row)

    def test_unhandled_source_exception_and_missing_model_exits_do_not_become_returns(self):
        events = []
        with self.assertRaises(PermissionError):
            original('DS', events)
        self.assertEqual([e['name'] for e in events], ['读取', '关闭'])
        program, errors = parse((ROOT / 'close.al').read_text(), 'close.al')
        self.assertFalse(errors)
        env = Environment('trial', fields=frozenset({'超时'}))
        obligation = Requirement(program.functions[0].span, 'exception', 'propagate PermissionError after cleanup')
        extended = analyze(replace(program, requirements=(obligation,)), env)
        with self.assertRaises(Unsupported):
            simulate(extended, '处理', [], 'DS')
        self.assertEqual(inquire(extended, '处理', args=[], responses='DS').gap, 'unsupported_requirement')
        answer = inquire(analyze(program, env), '处理', args=[], responses='T')
        self.assertEqual((answer.status, answer.gap), ('missing', 'responses_exhausted'))
        self.assertEqual([e.name for e in answer.simulation.events], ['读取'])
        for statement, expected in [('omit', 'explicit_hole'), ('', 'missing_return'),
                                    ('while true {}', 'step_limit')]:
            program, errors = parse('处理(){' + statement + '}', 'partial.al')
            self.assertFalse(errors)
            trial = simulate(analyze(program, env), '处理', [], 'S', max_steps=5)
            self.assertIsNone(trial.result)
            self.assertEqual((trial.pending or trial.error).code, expected)
            self.assertEqual(trial.remaining, ('S',))
