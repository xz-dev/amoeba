from importlib.util import find_spec
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ORDERS = Path(__file__).resolve().parents[2] / 'examples/retry/cases/orders.al'


class CommandLine(unittest.TestCase):
    def output(self, *args, status=0):
        proc = subprocess.run([
            sys.executable, '-B', '-m', 'amoeba_cli', *args,
            '--entry', '本月订单', '--external', '客户端.查询', '--timeout-field', '超时',
        ], capture_output=True, encoding='utf-8', timeout=15)
        self.assertEqual(proc.returncode, status, proc.stderr + proc.stdout)
        self.assertEqual(proc.stderr, '')
        return proc.stdout

    def invoke(self, *args, status=0):
        return json.loads(self.output(*args, '--json', status=status))

    def test_check_defaults_to_text_and_json_works_in_both_positions(self):
        text = self.output('check', ORDERS)
        self.assertTrue(text.startswith('检查通过'))
        self.assertIn('本月订单(当前月份)', text)
        self.assertIn('orders.al:1:1', text)
        self.assertIn('2 个函数，3 处调用', text)
        self.assertNotRegex(text, '[0-9a-f]{64}')
        report = json.loads(self.output('--json', 'check', ORDERS))
        self.assertEqual(report, self.invoke('check', ORDERS))
        self.assertIn('source_sha256', report)

    def test_only_naming_an_external_does_not_check_its_keys(self):
        with tempfile.TemporaryDirectory(dir='/var/tmp') as tmp:
            source = Path(tmp) / 'calls.al'
            source.write_text(ORDERS.read_text().replace('月份=月份', '天数=月份'))
            case = Path(tmp) / 'case.json'
            case.write_text('{"args":[6],"responses":["S","D"]}')
            static = self.invoke('check', source)
            self.assertNotIn('events', static)
            self.assertEqual([(c['line'], c['keys'], c['signature']) for c in static['possible_effects']],
                             [(8, ['天数'], 'unchecked'), (11, ['天数'], 'unchecked')])
            self.assertIn('签名未核', self.output('check', source))
            run = self.invoke('simulate', source, '--scenario', case)
            self.assertEqual(run['snapshot'], static['snapshot'])
            self.assertEqual(run['possible_effects'], static['possible_effects'])
            self.assertEqual(run['real_observation'], 'not_observed')
            self.assertEqual([(e['line'], e['keys'], e['args']) for e in run['events']],
                             [(8, ['天数'], [6])])
            self.assertEqual(run['remaining'], ['D'])
            first = run['events'][0]
            for field, expected in [('key_locations', '天数'), ('argument_locations', '月份')]:
                pos, = first[field]
                self.assertEqual(source.read_text()[pos['start']:pos['end']], expected)
            text = self.output('simulate', source, '--scenario', case)
            self.assertIn('签名未核', text)
            self.assertIn('未观察真实调用', text)

    def test_simulation_names_arguments_and_spells_out_responses(self):
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp) / 'case.json'
            case.write_text('{"args": [6], "responses": ["T", "S", "D"]}')
            text = self.output('simulate', ORDERS, '--scenario', case)
            self.assertTrue(text.startswith('模拟结果：success'))
            self.assertIn('本月订单(当前月份=6)', text)
            self.assertIn('已完成 2 次外部调用', text)
            self.assertIn('客户端.查询(月份=6) → timeout', text)
            self.assertIn('客户端.查询(月份=6) → success', text)
            self.assertIn('orders.al:8:10', text)
            self.assertIn('orders.al:11:14', text)
            self.assertIn('剩余响应（1）：denied', text)
            self.assertNotRegex(text, r'\b[TSD]\b|[0-9a-f]{64}')
            case.write_text('{"args": [6], "responses": ["T"]}')
            text = self.output('simulate', ORDERS, '--scenario', case, status=1)
            self.assertIn('第 2 次调用缺少响应', text)
            self.assertIn('orders.al:11:14', text)
            self.assertIn('已完成 1 次外部调用', text)
            self.assertIn('→ timeout', text)

    def test_trace_uses_each_call_sites_own_keys_in_source_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'calls.al'
            source.write_text('本月订单(当前月份) {\n'
                              '    前次 = 客户端.查询(月份=当前月份)\n'
                              '    return 客户端.查询(上次=前次, 日期=当前月份)\n'
                              '}')
            case = Path(tmp) / 'case.json'
            case.write_text('{"args": [6], "responses": ["T", "D", "S"]}')
            text = self.output('simulate', source, '--scenario', case)
            self.assertTrue(text.startswith('模拟结果：denied'))
            self.assertIn('客户端.查询(月份=6) → timeout', text)
            self.assertIn('客户端.查询(上次=timeout, 日期=6) → denied', text)
            self.assertIn('剩余响应（1）：success', text)
            self.assertNotRegex(text, r'\b[TSD]\b')

    def test_missing_argument_key_explains_how_to_fix_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'bad.al'
            source.write_text(ORDERS.read_text().replace('月份=当前月份', '当前月份'))
            text = self.output('check', source, status=1)
            self.assertIn('检查失败', text)
            self.assertIn('bad.al:3:', text)
            self.assertIn('key=value', text)
            self.assertNotRegex(text, '[0-9a-f]{64}')

    def test_generation_reports_the_artifact_not_execution(self):
        target = next((t for t in ('python', 'lean', 'mermaid') if find_spec('amoeba_' + t)), None)
        if target is None:
            text = self.output('generate', ORDERS, '--target', 'python', '--out', 'unused', status=2)
            self.assertIn('请安装生成组件', text)
            return
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'generated.out'
            args = ('generate', ORDERS, '--target', target, '--out', out)
            text = self.output(*args)
            self.assertTrue(text.startswith(f'已生成 {target}：{out}'))
            self.assertIn('未运行目标工具', text)
            self.assertIn('orders.al:1:1', text)
            self.assertNotRegex(text, '[0-9a-f]{64}')
            self.assertTrue(out.is_file())
            self.assertEqual(self.invoke(*args, status=2)['error'], 'input_output')

    def test_check_and_simulation_are_separate(self):
        report = self.invoke('check', ORDERS)
        self.assertNotIn('events', report)
        self.assertEqual(report['diagnostics'], [])
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp) / 'case.json'
            case.write_text('{"args": [6], "responses": ["T", "S"]}')
            a = self.invoke('simulate', ORDERS, '--scenario', str(case))
            self.assertEqual(a['snapshot'], report['snapshot'])
            self.assertEqual(a['result'], 'S')
            self.assertEqual([e['line'] for e in a['events']], [8, 11])
            copy = Path(tmp) / 'orders.al'
            copy.write_text(ORDERS.read_text().replace('超时最多重试=3', '超时最多重试=0'))
            b = self.invoke('simulate', copy, '--scenario', str(case))
            self.assertNotEqual(a['snapshot'], b['snapshot'])
            self.assertEqual((b['result'], b['remaining']), ('T', ['S']))
            case.write_text('{"args":[6],"budget":3,"responses":[]}')
            self.assertEqual(self.invoke('simulate', copy, '--scenario', str(case), status=2)['error'],
                             'invalid_scenario')
            text = self.output('simulate', copy, '--scenario', case, status=2)
            self.assertIn('case.json', text)
            self.assertIn('只允许 args', text)
            self.assertNotRegex(text, r'\b[TSD]\b')

    def test_batch_reports_input_exhaustion_and_rejects_before_call(self):
        with tempfile.TemporaryDirectory(dir='/var/tmp') as tmp:
            source = Path(tmp) / 'run.al'
            scenario = Path(tmp) / 'inputs.json'
            cases = json.loads(ORDERS.with_name('cases.json').read_text(encoding='utf-8'))
            for case in cases:
                with self.subTest(case=case['id']):
                    source.write_text(ORDERS.read_text().replace('超时最多重试=3', f"超时最多重试={case['budget']}"))
                    scenario.write_text(json.dumps({'args': [6], 'responses': case['responses']}))
                    report = self.invoke('simulate', source, '--scenario', str(scenario),
                                         status=1 if case['error'] else 0)
                    self.assertEqual(report['completed'], len(case['consumed']))
                    self.assertEqual([e['response'] for e in report['events']], case['consumed'])
                    self.assertEqual(report.get('result'), case['result'])
                    self.assertEqual(report.get('next_request'), case.get('next_request'))
                    if case['error']:
                        self.assertTrue(report['snapshot'])
                        d, = report['diagnostics']
                        self.assertEqual(d['code'], case['error'])
                        self.assertEqual({k: d[k] for k in ('line', 'column')}, case['position'])
                    if case['id'] != 'R6':
                        self.assertEqual(report['remaining'], case['remaining'])

    def test_diagnostic_in_user_coordinates(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'bad.al'
            source.write_text(ORDERS.read_text().replace('超时最多重试=3', '超时最多重试=-1'))
            d, = self.invoke('check', source, status=1)['diagnostics']
            self.assertEqual((d['line'], d['column']), (3, 33))
