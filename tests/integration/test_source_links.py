"""Locate model definitions and calls without accepting changed source as a new binding."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


class SourceLinks(unittest.TestCase):
    def setUp(self):
        work = Path(self.enterContext(TemporaryDirectory(dir='/var/tmp')))
        self.root = work / 'project'
        self.root.mkdir()
        self.notes = work / 'notes.json'
        self.saved = work / 'saved.json'
        self.model = work / 'model.al'
        self.entry = '入口(){\r\n  return 查询()\r\n}'
        self.model.write_bytes(('import ./missing.al as 外部\r\n查询(){return 8}\r\n'
                                '旁路(){return 查询()}\r\n' + self.entry + '\r\n').encode())
        self.rule = 'function 查询() {\r\n  return 8\r\n}'
        (self.root / 'fee.awk').write_bytes(('# 费用\r\n' + self.rule).encode())
        (self.root / 'end.awk').write_bytes('END { print 查询() }\r\n'.encode())
        self.data = dict(question='查询收费多少？', regions=[
            dict(id='收费', file='fee.awk', text=self.rule),
            dict(id='输出', file='end.awk', text='print 查询()'),
            dict(id='取值', file='end.awk', text='查询()'),
        ], links=[
            dict(definition='入口', regions=['收费', '取值']),
            dict(definition='入口', call='查询', regions=['收费', '输出']),
        ], predictions=[dict(input='99\n', answers={'收费': 8, '免费': 0})])

    def inspect(self, *args, reopen=False, status=0, expected='predicted'):
        if not reopen:
            self.notes.write_text(json.dumps(self.data, ensure_ascii=False), encoding='utf-8')
        result = subprocess.run([sys.executable, '-B', '-m', 'amoeba_cli', 'inspect',
                                 self.saved if reopen else self.notes, '--root', self.root,
                                 '--model', self.model, *args, '--json'],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, status, result.stderr + result.stdout)
        self.assertTrue(result.stdout, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report['status'], (expected, 'stale', 'error')[status])
        return report

    def test_definition_and_call_ranges_and_reverse_links(self):
        first = self.inspect('--out', self.saved)
        raw = self.model.read_bytes()
        for report in (first, self.inspect(reopen=True)):
            self.assertEqual(report['reverse'], {'收费': [0, 1], '输出': [1], '取值': [0]})
            for link, original, text in zip(report['links'], self.data['links'],
                                            (self.entry, '查询()'), strict=True):
                start = raw.rindex(text.encode())
                expected = dict(original, start=start, end=start + len(text.encode()),
                                text=text, status='located')
                self.assertEqual({k: link[k] for k in expected}, expected)
        self.model.write_bytes(raw + b'\r\n')
        stale = self.inspect(reopen=True, status=1)
        self.assertEqual([link['status'] for link in stale['links']], ['stale', 'stale'])

    def test_location_does_not_require_inventing_predictions(self):
        del self.data['predictions']
        first = self.inspect('--out', self.saved, status=0, expected='located')
        self.assertNotIn('predictions', json.loads(self.saved.read_bytes()))
        self.assertEqual(first, self.inspect(reopen=True, status=0, expected='located'))
        self.assertEqual(first['predictions'], [])
        self.assertEqual(first['real_observation'], 'not_observed')
        self.assertEqual(first['reverse']['收费'], [0, 1])
        self.data['predictions'] = []
        self.inspect(status=2)

    def test_incomplete_saved_anchors_are_not_located_or_rebound(self):
        self.inspect('--out', self.saved)
        saved = json.loads(self.saved.read_bytes())
        self.model.write_text('入口(){return 0}')
        for fields in (saved['model'], saved['links'][0], saved['regions'][0]):
            key = 'path' if fields is saved['model'] else 'end'
            value = fields.pop(key)
            self.saved.write_text(json.dumps(saved))
            self.inspect(reopen=True, status=2)
            fields[key] = value

    def test_same_name_calls_in_entry_need_an_explicit_byte_start(self):
        raw = self.model.read_bytes().replace(self.entry.encode(), '入口(){return 查询() + 查询()}'.encode())
        self.model.write_bytes(raw)
        self.inspect(status=2)
        start = raw.rindex('查询()'.encode())
        self.data['links'][1]['start'] = start
        call = self.inspect()['links'][1]
        self.assertEqual((call['start'], call['end'], call['text'], call['status']),
                         (start, start + len('查询()'.encode()), '查询()', 'located'))

    def test_saved_links_without_owner_cannot_rebind_to_a_changed_definition(self):
        self.inspect('--out', self.saved)
        saved = json.loads(self.saved.read_bytes())
        del saved['project'], saved['model']
        self.model.write_text(self.model.read_bytes().decode().replace('return 查询()\r\n',
                                                                       'return 查询() + 1\r\n'), newline='')
        self.saved.write_text(json.dumps(saved))
        self.inspect(reopen=True, status=2)
        saved['regions'] = self.data['regions']
        self.saved.write_text(json.dumps(saved))
        self.inspect(reopen=True, status=2)

    def test_nested_call_is_located_within_its_lexical_owner(self):
        inner = '入口(){return 客户端.查询()}'
        self.model.write_text('装配(客户端){' + inner + ' return 入口}')
        self.data['links'][1]['call'] = '客户端.查询'
        links = self.inspect()['links']
        self.assertEqual([item['text'] for item in links], [inner, '客户端.查询()'])
        self.model.write_text('甲(客户端){' + inner + ' return 入口} 乙(客户端){' + inner + ' return 入口}')
        self.inspect(status=2)
        raw = self.model.read_bytes()
        for link in self.data['links']:
            link['start'] = raw.rindex((link.get('call', '入口') + '()').encode())
        self.assertEqual(self.inspect()['links'][1]['start'], raw.rindex('客户端.查询()'.encode()))

    def test_exact_candidates_never_replace_saved_ranges(self):
        first = self.inspect('--out', self.saved)
        saved = self.saved.read_bytes()
        prefix = '# 插行\r\n'.encode()
        rule = self.rule.encode()
        fee = self.root / 'fee.awk'
        end = self.root / 'end.awk'
        inserted = prefix + fee.read_bytes()
        other = end.read_bytes()
        for name in ('ignored.awk', 'a.awk', 'b.awk'):
            (self.root / name).write_bytes(prefix + rule)
        search = ['--search', 'a.awk', '--search', 'b.awk']
        for case, source, tail, args, matches in [
            ('insert', inserted, b'', [], [('fee.awk', inserted.index(rule))]),
            ('move', b'', rule, [], [('end.awk', len(other))]),
            ('copy', b'', b'', search, [('a.awk', len(prefix)), ('b.awk', len(prefix))]),
            ('delete', b'', b'', [], []),
            ('same name', rule.replace(b'8', b'0'), b'', [], []),
        ]:
            with self.subTest(case=case):
                fee.write_bytes(source)
                end.write_bytes(other + tail)
                report = self.inspect(*args, reopen=True, status=1)
                self.assertEqual([link['status'] for link in report['links']], ['stale', 'stale'])
                self.assertEqual(report['regions'], first['regions'])
                self.assertCountEqual([(m['file'], m['start'], m['end']) for m in report['candidates']['收费']],
                                      [(name, start, start + len(rule)) for name, start in matches])
                self.assertEqual(self.saved.read_bytes(), saved)
