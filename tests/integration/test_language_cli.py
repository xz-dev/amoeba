import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SOURCE = ('数学(符号,原写法){return {缩进=true,别名=[{符号,原写法}]}}\n'
          'syntax 数学(符号="⊕",原写法="+") {\n'
          '\t合计(a,b):\n\t\treturn a ⊕ b\n}\n'
          '普通(){return 合计(a=1,b=2)}')


class LanguageCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.source = Path(tmp.name) / '数学.al'
        self.inputs = Path(tmp.name) / '输入.json'
        self.source.write_text(SOURCE, encoding='utf-8')

    def output(self, *args, status=0):
        proc = subprocess.run([sys.executable, '-B', '-m', 'amoeba_cli', *args],
                              capture_output=True, encoding='utf-8', timeout=15, check=False)
        self.assertEqual(proc.returncode, status, proc.stderr + proc.stdout)
        self.assertEqual(proc.stderr, '')
        return proc.stdout

    def report(self, *args, status=0):
        return json.loads(self.output('read', self.source, *args, '--json', status=status))

    def test_scoped_reading_and_restoration(self):
        report = self.report()
        self.assertEqual(report, json.loads(self.output('--json', 'read', self.source)))
        self.assertEqual((report['action'], report['source'], report['status']), ('read', str(self.source), 'read'))
        self.assertIsNone(report['pending'])
        self.assertEqual(report['diagnostics'], [])
        self.assertNotIn('return', json.dumps(report))
        self.assertEqual([s['kind'] for s in report['steps']],
                         ['declaration', 'enter', 'declaration', 'leave', 'declaration'])
        rule, head, body, leave, ordinary = report['steps']
        self.assertEqual(head['rule'], '数学')
        self.assertEqual(body['scopes'], [head['span']])
        self.assertEqual(body['definitions'], head['definitions'])
        definition, = body['definitions']
        self.assertEqual(SOURCE[definition['start']:definition['end']], SOURCE.splitlines()[0])
        self.assertEqual(body['language'], '数学')
        self.assertEqual(body['version'], leave['version'])
        self.assertEqual(ordinary['version'], rule['version'])
        self.assertEqual(ordinary['scopes'], [])
        text = self.output('read', self.source)
        for phrase in ('读法：数学', '引用定义', '数学.al:[0,', '未检查', '未运行'):
            self.assertIn(phrase, text)

    def test_pending_then_cold_read_with_explicit_inputs(self):
        source = SOURCE.replace('"⊕"', '操作')
        self.source.write_text(source, encoding='utf-8')
        missing = self.report(status=1)
        self.assertEqual(missing['status'], 'pending')
        self.assertEqual(missing['diagnostics'][0]['code'], 'missing_syntax_input')
        self.assertEqual(missing['pending'], {'source': str(self.source), 'start': source.index('\n\t'),
                                              'end': len(source)})
        self.assertEqual(len(missing['steps']), 2)
        self.assertIn('后文未读', self.output('read', self.source, status=1))
        self.inputs.write_text('{"操作":"⊕"}', encoding='utf-8')
        supplied = self.report('--inputs', self.inputs)
        self.assertEqual(supplied['status'], 'read')
        self.assertNotEqual(missing['version'], supplied['version'])
        self.assertEqual(supplied['steps'][2]['language'], '数学')

    def test_bad_source_is_not_pending(self):
        self.source.write_text(SOURCE + '\n另(){return 1 ⊕ 2}', encoding='utf-8')
        report = self.report(status=1)
        self.assertEqual(report['status'], 'error')
        self.assertIsNone(report['pending'])
        self.assertTrue(report['diagnostics'])

    def test_invalid_inputs(self):
        for value in ('{"操作":"⊕","操作":"⊕"}', '[]', r'{"操作":"\ud800"}', r'{"\ud800":1,"\ud800":2}'):
            with self.subTest(value=value):
                self.inputs.write_text(value, encoding='utf-8')
                report = self.report('--inputs', self.inputs, status=2)
                self.assertEqual(report['status'], 'error')
                self.assertEqual(report['steps'], [])
        self.source.write_bytes(b'\xff')
        self.assertEqual(self.report(status=2)['status'], 'error')

    def test_plain_file_needs_neither_import_nor_initializer_result(self):
        self.source.write_text('import ./不存在.al as 插件\neffect 读()\n初值=读()\n普通(){return 插件.执行()}', encoding='utf-8')
        report = self.report()
        self.assertEqual(report['status'], 'read')
        self.assertEqual([s['kind'] for s in report['steps']], ['declaration'] * 4)
