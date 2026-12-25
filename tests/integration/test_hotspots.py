"""Inspect independently written notes without running the project."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


class Hotspots(unittest.TestCase):
    def setUp(self):
        work = Path(self.enterContext(TemporaryDirectory(dir='/var/tmp')))
        self.root = work / 'project'
        self.root.mkdir()
        self.notes = work / 'notes.json'
        self.saved = work / 'saved.json'
        source = '# 费用 += 8\r\n$1 >= 100 { next }\r\n{ 费用 += 8 }\r\n'.encode()
        (self.root / 'fee.awk').write_bytes(source)
        (self.root / 'end.awk').write_bytes('END { print 费用 }\r\n'.encode())
        self.data = dict(question='满 100 是否收费？', regions=[
            dict(file='fee.awk', text='>= 100 { next }\r\n{ 费用', structure='相邻规则', meaning='跳过收费'),
            dict(file='fee.awk', text='费用 += 8', start=source.rindex('费用'.encode()),
                 structure='累加', meaning='每次收费'),
            dict(file='end.awk', text='print 费用', structure='末尾输出', meaning='总额'),
        ], predictions=[
            dict(input='100\n', answers={'超过才免': 8, '达到就免': 0}),
            dict(input='99\n', answers={'超过才免': 8, '达到就免': 8}),
        ])

    def inspect(self, *args, status=(0,), reopen=False, expected='predicted'):
        if not reopen:
            self.notes.write_text(json.dumps(self.data, ensure_ascii=False), encoding='utf-8')
        result = subprocess.run([sys.executable, '-B', '-m', 'amoeba_cli', 'inspect',
                                 self.saved if reopen else self.notes, '--root', self.root, *args, '--json'],
                                capture_output=True, text=True, timeout=15)
        self.assertIn(result.returncode, status, result.stderr + result.stdout)
        self.assertTrue(result.stdout, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report['status'], (expected, 'stale', 'error')[result.returncode])
        if result.returncode == 0:
            self.assertEqual(report['real_observation'], 'not_observed')
        return report

    def test_question_and_text_region_alone_can_be_located(self):
        source = self.root / 'rules.txt'
        source.write_text('规则：满 100 免收费用。', encoding='utf-8')
        self.data = dict(question='何时免收？', regions=[dict(file=source.name, text='满 100')])
        first = self.inspect('--out', self.saved, expected='located')
        self.assertEqual(first['predictions'], [])
        self.assertNotIn('predictions', json.loads(self.saved.read_bytes()))
        self.assertEqual(first, self.inspect(reopen=True, expected='located'))
        source.write_text('规则：满 200 免收费用。', encoding='utf-8')
        self.assertEqual(self.inspect(reopen=True, status=(1,))['stale'], [source.name])

    def test_ranges_predictions_and_reopen_against_original_version(self):
        first = self.inspect('--out', self.saved)
        evidence = self.saved.read_bytes()
        saved = json.loads(evidence)
        self.assertEqual(saved['question'], self.data['question'])
        self.assertEqual(saved['predictions'], self.data['predictions'])
        expected = []
        for region in self.data['regions']:
            raw = (self.root / region['file']).read_bytes()
            text = region['text'].encode()
            start = raw.rindex(text)
            expected.append(dict(region, start=start, end=start + len(text), sha256=sha256(raw).hexdigest()))
        self.assertEqual(saved['regions'], expected)
        for report in (first, self.inspect(reopen=True)):
            self.assertEqual(report['question'], self.data['question'])
            self.assertEqual(report['regions'], expected)
            predictions = self.data['predictions']
            for row, original, differs in zip(report['predictions'], predictions, (True, False), strict=True):
                self.assertEqual(row['input'], original['input'])
                self.assertEqual(row['answers'], original['answers'])
                self.assertIs(row['distinguishes'], differs)
        with (self.root / 'end.awk').open('ab') as source:
            source.write(b'# changed outside the region\n')
        self.inspect(reopen=True, status=(1,))
        self.assertEqual(self.saved.read_bytes(), evidence)

    def test_missing_prediction_is_not_a_distinguishing_answer(self):
        self.data['predictions'][0]['answers']['超过才免'] = None
        first, second = self.inspect()['predictions']
        self.assertFalse(first['distinguishes'])
        self.assertFalse(second['distinguishes'])

    def test_ambiguous_fragment_needs_an_offset(self):
        del self.data['regions'][1]['start']
        self.inspect(status=(2,))

    def test_one_explanation_is_not_a_competition(self):
        for row in self.data['predictions']:
            del row['answers']['超过才免']
        self.inspect(status=(2,))

    def test_source_link_cannot_escape_project(self):
        source = self.root / 'end.awk'
        outside = source.rename(self.root.parent / 'outside.awk')
        source.symlink_to(outside)
        self.inspect('--out', self.saved, status=(2,))
        self.assertFalse(self.saved.exists())

    def test_output_must_be_new_and_outside_project(self):
        alias = self.root.parent / 'alias'
        alias.symlink_to(self.root, target_is_directory=True)
        for directory in (self.root, alias):
            with self.subTest(directory=directory):
                target = directory / 'new.json'
                self.inspect('--out', target, status=(2,))
                self.assertFalse(target.exists())
        self.saved.write_bytes(b'original')
        self.inspect('--out', self.saved, status=(2,))
        self.assertEqual(self.saved.read_bytes(), b'original')

    def test_command_field_never_grants_execution(self):
        marker = self.root.parent / 'executed'
        self.data['command'] = ['touch', str(marker)]
        self.inspect(status=(0, 2))
        self.assertFalse(marker.exists())
