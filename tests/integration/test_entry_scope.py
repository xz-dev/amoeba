from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import amoeba_cli


class EntryScope(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.entry = self.root / '报表.al'
        self.args = ['check', str(self.entry), '--entry', '日报', '--json']

    def check(self, scope=None, *, error=None, unread=(), human=False):
        argv = ['amoeba', *self.args]
        if human:
            argv.remove('--json')
        if scope:
            argv.extend(['--scope', scope])
        with (patch('sys.argv', argv), redirect_stdout(StringIO()) as output,
              patch.object(Path, 'read_bytes', autospec=True, side_effect=Path.read_bytes) as read):
            status = amoeba_cli.main()
        paths = {call.args[0] for call in read.call_args_list}
        self.assertIn(self.entry, paths)
        self.assertFalse(paths.intersection(unread), paths)
        self.assertEqual(status, 1 if error else 0, output.getvalue())
        if human:
            return output.getvalue()
        report = json.loads(output.getvalue())
        self.assertEqual(report['scope'], scope or 'entry')
        if error:
            self.assertIn(error, [d['code'] for d in report['diagnostics']])
        return report

    def test_entry_effect_scope_explains_unexpanded_initialization_without_reading_it(self):
        config = self.root / 'cfg.al'
        config.write_text('effect 取值()\n次数=取值()')
        self.entry.write_text('import ./cfg.al as 配置\n日报(){return 0}')
        report = self.check(unread=(config,))
        self.assertEqual(report['possible_effects'], [])
        self.assertEqual(report['effect_paths'], [])
        notice = report['effect_scope']
        for term in ('已展开的静态依赖', '未展开', '文件初值', '导入初始化', '效应未知', '--scope all'):
            self.assertIn(term, notice)
        self.assertIn(notice, self.check('entry', unread=(config,), human=True))
        full = self.check('all')
        self.assertNotIn('effect_scope', full)
        self.assertEqual([e['operation'] for e in full['possible_effects']], ['取值'])

    def test_broken_monthly_only_blocks_all_or_a_dependent_daily(self):
        for monthly, error in [('月报(){return 1 + }', 'syntax_error'),
                               ('月报(){return 拼错()}', 'unresolved_call'),
                               ('from ./缺失.al import 查询\n月报(){return 查询()}', 'import_error')]:
            for scope in (None, 'entry', 'all'):
                with self.subTest(error=error, scope=scope):
                    self.entry.write_text(monthly + '\n日报(){return 1}')
                    self.check(scope, error=error if scope == 'all' else None)
            with self.subTest(error=error, dependent=True):
                self.entry.write_text(monthly + '\n日报(){return 月报()}')
                self.check(error=error)

    def test_follow_alias_and_named_import_only_on_the_selected_path(self):
        client = self.root / '客户端.al'
        orders = self.root / '订单.al'
        client.write_text('from ./订单.al import 查询\n汇总(){return 查询()}')
        orders.write_text('查询(){return 拼错()}')
        monthly = 'import ./客户端.al as 历史\n月报(){return 历史.汇总()}\n'
        self.entry.write_text(monthly + '日报(){return 1}')
        self.check(unread=(client, orders))
        self.check('entry', unread=(client, orders))
        self.check('all', error='unresolved_call')
        self.entry.write_text(monthly + '日报(){return 月报()}')
        self.check(error='unresolved_call')
        orders.write_text('查询(){return 1}')
        self.check()

    def test_local_function_and_method_parameter_shadow_import(self):
        orders = self.root / '订单.al'
        orders.write_text('查询(){return 1}')
        for body in ('日报(){查询(){return 2} return 查询()}',
                     'class 报表(){生成(查询){return 查询()}}\n'
                     '日报(操作){实例=报表() return 实例.生成(查询=操作)}'):
            with self.subTest(body=body):
                self.entry.write_text('from ./订单.al import 查询\n' + body)
                self.check(unread=(orders,))

    def test_duplicate_at_the_same_level_is_not_resolved_by_order(self):
        self.entry.write_text('日报(){return 查询()}\n查询(){return 1}\n查询(){return 2}')
        self.check(error='duplicate_definition')

    def test_dotted_external_does_not_read_an_unrelated_name_or_import(self):
        self.args.extend(['--external', '客户端.查询'])
        history = self.root / '历史.al'
        history.write_text('客户端(){§}')
        for unused in ('from ./历史.al import 客户端', '客户端(){§}'):
            with self.subTest(unused=unused):
                self.entry.write_text(unused + '\n日报(){return 客户端.查询()}')
                self.check(unread=(history,))
                self.check('entry', unread=(history,))
                self.check('all', error='syntax_error')

    def test_module_initialization_is_not_a_static_execution_root(self):
        config = self.root / '配置.al'
        config.write_text('effect 读配置()\n状态 = 读配置()\n未调用(){§}')
        self.entry.write_text('effect 开始()\neffect 结束()\n头=开始()\nfrom ./配置.al import 未调用\n'
                              '尾=结束()\nimport ./配置.al as 配置\n日报(){return 0}')
        self.check(unread=(config,))
        scenario = self.root / 'scenario.json'
        scenario.write_text(json.dumps({'args': [], 'responses': ['T', 'S', 'D']}))
        args = ['amoeba', 'simulate', str(self.entry), '--entry', '日报', '--json', '--scenario', str(scenario)]
        with patch('sys.argv', args), redirect_stdout(StringIO()) as output:
            self.assertEqual(amoeba_cli.main(), 0, output.getvalue())
        report = json.loads(output.getvalue())
        self.assertNotIn('effect_scope', report)
        self.assertEqual([e['operation'] for e in report['events']], ['开始', '读配置', '结束'])
        self.assertEqual([a['kind'] for a in report['accesses']], ['initialize'] * 3)

    def test_alias_conflict_is_visible_without_loading_either_file(self):
        history = self.root / '历史.al'
        other = self.root / '其他.al'
        history.write_text('查询(){return 1}')
        other.write_text('客户端(){return 1}')
        self.entry.write_text('from ./其他.al import 客户端\nimport ./历史.al as 客户端\n'
                              '日报(){return 客户端.查询()}')
        self.check(error='duplicate_definition', unread=(history, other))

    def test_mutual_recursion_terminates(self):
        self.entry.write_text('日报(){return 月报()}\n月报(){return 日报()}')
        proc = subprocess.run([sys.executable, '-B', '-m', 'amoeba_cli', *self.args],
                              text=True, capture_output=True, timeout=10)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(json.loads(proc.stdout)['scope'], 'entry')
