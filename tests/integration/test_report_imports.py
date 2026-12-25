"""Route 02, 3.1: follow file-scoped calls and public keys through the CLI."""

from importlib.util import find_spec
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


EXAMPLE = Path(__file__).resolve().parents[2] / 'examples/retry'


class ReportImports(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory(dir='/var/tmp'))
        self.root = shutil.copytree(EXAMPLE, Path(tmp) / 'reports')
        self.orders = self.root / 'cases/orders.al'

    def invoke(self, action, source, entry, *options, status=0):
        args = [sys.executable, '-B', '-m', 'amoeba_cli', '--json', action,
                self.root / source, '--entry', entry, '--external', '客户端.查询',
                '--timeout-field', '超时', *options]
        if action == 'simulate':
            args += ['--scenario', self.root / 'timeout-success.json']
        proc = subprocess.run(args, text=True, capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, status, proc.stdout + proc.stderr)
        self.assertFalse(proc.stderr)
        return json.loads(proc.stdout)

    def test_both_reports_jump_to_the_shared_definition_and_public_keys(self):
        for name, entry in [('daily.al', '日报'), ('monthly.al', '月报')]:
            check = self.invoke('check', name, entry)
            references = set()
            for link in check['bindings']:
                ref, dest = link['reference'], link['definition']
                if ref['line'] != 4 or Path(ref['source']) != self.root / name:
                    continue
                if Path(dest['source']) != self.orders:
                    continue
                self.assertEqual(dest['line'], 6)
                references.add((self.root / name).read_text()[ref['start']:ref['end']])
            call = (self.root / name).read_text().splitlines()[3].strip().removeprefix('return ')
            self.assertEqual(references, {'月份', '超时最多重试', call})

    def test_independent_budgets_and_transitive_snapshot(self):
        daily = self.root / 'daily.al'
        before = self.invoke('simulate', 'monthly.al', '月报')
        self.assertEqual((before['result'], before['completed']), ('S', 2))
        self.assertEqual([(Path(e['source']), e['line']) for e in before['events']],
                         [(self.orders, 8), (self.orders, 11)])
        self.assertEqual(self.invoke('simulate', 'daily.al', '日报')['result'], 'T')
        daily.write_text(daily.read_text().replace('重试=0', '重试=1'))
        self.assertEqual(self.invoke('simulate', 'daily.al', '日报')['result'], 'S')
        self.assertEqual(self.invoke('simulate', 'monthly.al', '月报'), before)
        self.orders.write_text(self.orders.read_text().replace('> 0', '> 3'))
        after = self.invoke('simulate', 'monthly.al', '月报')
        self.assertNotEqual(before['snapshot'], after['snapshot'])
        self.assertEqual((after['result'], after['remaining']), ('T', ['S']))

    def test_relative_to_importer_and_no_implicit_reexport(self):
        folder = self.root / 'a b.v1'
        folder.mkdir()
        (folder / 'part.al').write_text('from ../cases/orders.al import 查询订单\n'
                                       'run(){return 查询订单(月份=6, 超时最多重试=0)}')
        main = self.root / 'main.al'
        main.write_text('import "./a b.v1/part.al" as b\nrun(month){return b.run()}')
        result = self.invoke('simulate', 'main.al', 'run')
        self.assertEqual(result['result'], 'T')
        self.orders.write_text(self.orders.read_text() + '\n// revised')
        self.assertNotEqual(self.invoke('simulate', 'main.al', 'run')['snapshot'], result['snapshot'])
        for fn in ('b.查询订单', '查询订单'):
            main.write_text(f'import "./a b.v1/part.al" as b\nrun(){{return {fn}(月份=6, 超时最多重试=0)}}')
            report = self.invoke('check', 'main.al', 'run', status=1)
            self.assertEqual(report['diagnostics'][0]['code'], 'unresolved_call')

    def test_alias_choice_preserves_same_named_functions_in_different_files(self):
        for name, number in [('a', 1), ('b', 2)]:
            (self.root / f'{name}.al').write_text(f'query(){{return {number}}}')
        source = self.root / 'main.al'
        source.write_text('import ./a.al as b\nimport ./b.al as B\n'
                          'run(month){return b.query() + B.query()}')
        self.assertEqual(self.invoke('simulate', 'main.al', 'run')['result'], 3)
        if find_spec('amoeba_python'):
            out = self.root / 'out.py'
            self.invoke('generate', 'main.al', 'run', '--target', 'python', '--out', out)
            result = subprocess.check_output([sys.executable, '-IBS', out],
                input=(self.root / 'timeout-success.json').read_text(), text=True, timeout=5)
            self.assertEqual(json.loads(result)['result'], 3)

    def test_cross_file_offsets_survive_all_line_endings(self):
        for newline in ('\r', '\n', '\r\n'):
            with self.subTest(newline=newline):
                main = self.root / 'main.al'
                dep = self.root / 'b.al'
                main.write_bytes(f'from ./b.al import c{newline}run(){{return c(x=1)}}'.encode())
                text = f'// header{newline}c(x){{return x}}'
                dep.write_bytes(text.encode())
                report = self.invoke('check', 'main.al', 'run')
                targets = [link['definition'] for link in report['bindings']
                           if link['reference']['source'] == str(main) and link['reference']['line'] == 2]
                self.assertEqual([(d['line'], d['column'], d['start']) for d in targets],
                                 [(2, 1, text.index('c(')), (2, 3, text.index('x'))])

    def test_imported_literal_does_not_change_other_records_or_deferred_checks(self):
        other = self.root / 'other.al'
        main = self.root / 'main.al'
        for field in ('会员', '备注'):
            other.write_text('无关(){return {' + field + '=true}}')
            main.write_text('import ./other.al as b\n入口(){甲={金额=99} return 甲.会员}')
            report = self.invoke('check', 'main.al', '入口', status=1)
            self.assertEqual([d['code'] for d in report['diagnostics']], ['unresolved_field'])
            main.write_text('import ./other.al as b\n入口(甲){return 甲.会员}')
            report = self.invoke('check', 'main.al', '入口')
            field_check, = report['deferred_fields']
            self.assertEqual((field_check['name'], field_check['source'], field_check['line']),
                             ('会员', str(main), 2))

    def test_diagnostic_uses_dependency_coordinates(self):
        self.orders.write_text(self.orders.read_text().replace('客户端.查询', '客户端.查洵'))
        result = self.invoke('check', 'monthly.al', '月报', status=1)
        self.assertEqual([(Path(d['source']), d['line'], d['column']) for d in result['diagnostics']],
                         [(self.orders, 8, 10), (self.orders, 11, 14)])

    def test_installed_targets_follow_the_bound_function(self):
        for target in ('python', 'lean', 'mermaid'):
            if not find_spec('amoeba_' + target):
                continue
            with self.subTest(target=target):
                out = self.root / (target + '.out')
                report = self.invoke('generate', 'monthly.al', '月报', '--target', target, '--out', out)
                self.assertIn(self.orders, {Path(loc['source']) for loc in report['origins']})
                if target == 'python':
                    result = subprocess.check_output([sys.executable, '-IBS', out],
                        input=(self.root / 'timeout-success.json').read_text(), text=True, timeout=5)
                    trace = json.loads(result)
                    self.assertEqual(trace['result'], 'S')
                    self.assertEqual([Path(event[1]) for event in trace['events']], [self.orders] * 2)
                elif target == 'lean':
                    self.assertIn('run 3 responses', out.read_text())
                else:
                    self.assertIn('order_client.查询订单(', out.read_text())
                    self.assertEqual(out.read_text().count('客户端.查询'), 2)
