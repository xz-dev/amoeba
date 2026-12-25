"""Visibility follows lexical declarations, not the caller or the name of an alias."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from amoeba_core import inquire
from amoeba_recheck import Rechecks
from amoeba_session import capture, start

LIB = '''private 次数 = 0
private 加(){次数=次数+1 return 次数}
private 结果 := 自然数
private effect 发送()
private class 底稿(){值=5}
公开(): 结果 {return 加()}
交还(){return 加}
交还草稿(){return 底稿()}
'''

COUNTER = '''class 表(起点){
    private 数 = 起点
    private 加(量){this.数=this.数+量 return this.数}
    交还(){return this.加}
    读(){return this.数}
    相加(另){return this.数 + 另.数}
    转交(外){return 外(对象=this)}
}
'''


class Visibility(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(dir='/var/tmp')))
        self.main = self.root / 'main.al'
        self.lib = self.root / 'lib.al'
        self.lib.write_text(LIB)

    def evaluate(self, text, inputs=()):
        self.main.write_text(text)
        return inquire(capture(self.main).analysis('测试'), '测试', args=[], responses=inputs)

    def test_direct_file_entry_and_explicit_return_keep_the_binding(self):
        self.main.write_text('import ./lib.al as 库\nfrom ./lib.al import 交还\n'
                             '测试(){步=交还() return [步(), 库.公开(), 步(), 库.交还草稿().值]}')
        with start(capture(self.main)) as run:
            self.assertEqual(run.inquire('加', source=self.lib, args=[]).simulation.result, 1)
            self.assertEqual(run.inquire('测试', args=[]).simulation.result, [1, 2, 3, 5])
            self.assertEqual(run.inquire('加', args=[]).gap, 'unresolved_entry')

    def test_private_file_names_are_not_importable(self):
        for name, read in [('次数', 'return {}次数'), ('加', 'return {}加()'), ('次数', '{}次数=2 return 1'),
                           ('底稿', 'return {}底稿()'), ('发送', 'return {}发送()')]:
            for prefix in ('库.', ''):
                header = 'import ./lib.al as 库' if prefix else f'from ./lib.al import {name}'
                with self.subTest(name=name, read=read, prefix=prefix):
                    answer = self.evaluate(header + '\n测试(){' + read.format(prefix) + '}', 'T')
                    self.assertEqual(answer.gap, 'private_name')
                    self.assertIsNone(answer.simulation)
        for header, ref in [('import ./lib.al as 库', '库.结果'), ('from ./lib.al import 结果', '结果')]:
            answer = self.evaluate(header + '\n测试(): ' + ref + ' {return 1}')
            self.assertEqual(answer.gap, 'private_name')
        self.assertEqual(self.evaluate('from ./lib.al import 加\n测试(){return 1}').gap, 'private_name')

    def test_method_authority_survives_handoff_but_not_a_callback(self):
        setup = COUNTER + '外部(对象){return 对象.数}\n测试(){甲=表(起点=1) 乙=甲 '
        answer = self.evaluate(setup + '步=乙.交还() clone 副本=甲 次步=副本.交还() '
                               'return [步(量=2),次步(量=4),甲.读(),副本.读(),甲.相加(另=副本)]}')
        self.assertEqual(answer.simulation.result, [3, 5, 3, 5, 8])
        for body in ['return 乙.数', '乙.数=7 return 1', 'return 乙.加(量=1)', 'return 乙.加',
                     'clone 副本=乙 return 副本.数', 'return 甲.转交(外=外部)']:
            with self.subTest(body=body):
                self.assertEqual(self.evaluate(setup + body + '}').gap, 'private_member')
        frozen = self.evaluate(setup + '步=乙.交还() readonly 甲 return 步(量=1)}')
        self.assertEqual(frozen.gap, 'readonly')

    def test_private_member_access_uses_lexical_class_not_a_field_spelling(self):
        text = COUNTER + 'class 别表(){private 数=9}\n测试(){甲=表(起点=0) return 甲.相加(另=别表())}'
        self.assertEqual(self.evaluate(text).gap, 'private_member')
        text = COUNTER + '测试(){甲=表(起点=1) 步=甲.交还() 甲=表(起点=8) return [步(量=1),甲.读()]}'
        self.assertEqual(self.evaluate(text).simulation.result, [2, 8])

    def test_private_names_are_not_fields_of_a_public_observation(self):
        answer = self.evaluate(COUNTER + '测试(){return 表(起点=4)}')
        self.assertNotIn('数', answer.simulation.result)
        self.assertNotIn('加', answer.simulation.result)
        self.assertIn('读', answer.simulation.result)
        answer = self.evaluate(COUNTER + '测试(): {数: 自然数}{return 表(起点=4)}')
        self.assertEqual(answer.gap, 'return_type')

    def test_member_change_invalidates_reuse_before_arguments_are_consumed(self):
        cache = Rechecks(verify=True)
        self.main.write_text('from ./lib.al import 表\neffect 读()\n测试(){甲=表(起点=1) return 甲.加(量=读())}')
        for private in (False, True, False):
            self.lib.write_text(COUNTER if private else COUNTER.replace('private 加', '加'))
            with start(capture(self.main)) as run:
                answer = run.inquire('测试', args=[], responses='S', reuse=cache)
                self.assertEqual(answer, run.inquire('测试', args=[], responses='S'))
                self.assertEqual(answer.gap, 'private_member' if private else 'expected_nat')
                self.assertEqual(len(answer.simulation.events), 0 if private else 1)
        self.assertEqual(cache.verified, 1)
