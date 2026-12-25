"""Module variables are bindings, not snapshots of the object first imported."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from amoeba_core import effect_paths, inquire
from amoeba_recheck import Rechecks
from amoeba_session import capture, start


class ModuleState(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(dir='/var/tmp')))
        self.main = self.root / 'main.al'
        self.config = self.root / '配置.al'
        self.config.write_text('次数 = 0\n')

    def test_named_and_qualified_imports_are_the_same_binding(self):
        self.main.write_text('from ./配置.al import 次数\nimport ./配置.al as 配置\n'
                             '验证(){先前 = 次数 配置.次数 = 1 return [先前, 次数, 配置.次数]}')
        snapshot = capture(self.main)
        info = snapshot.analysis('验证')
        self.assertFalse(info.diagnostics)
        decl, = info.program.variables
        self.assertEqual(decl.name, '次数')
        self.assertEqual(decl.span.source, str(self.config))
        self.assertEqual(len(info.uses_of(decl.span)), 5)
        with start(snapshot) as run:
            for _ in range(2):
                answer = run.inquire('验证', args=[])
                self.assertEqual(answer.simulation.result, [0, 1, 1])
                history = answer.simulation.accesses
                self.assertEqual([a.kind for a in history], ['initialize', 'read', 'write', 'read', 'read'])
                self.assertEqual(history[-1].writer, history[2].span)
                self.assertEqual(history[-2].writer, history[2].span)
                self.assertEqual(history[1].writer, history[0].span)

    def test_shared_fields_clone_and_different_file(self):
        self.config.write_text('单 = {金额=3}')
        (self.root / '别处.al').write_text('单 = {金额=3}')
        self.main.write_text('import ./配置.al as 甲\nfrom ./配置.al import 单\nimport ./别处.al as 乙\n'
                             '验证(){旧=单 旧.金额=7 clone 副本=旧 副本.金额=8 改前=甲.单.金额 '
                             '单={金额=9} return [改前,甲.单.金额,单.金额,旧.金额,副本.金额,乙.单.金额]}')
        info = capture(self.main).analysis('验证')
        self.assertFalse(info.diagnostics)
        run = inquire(info, '验证', args=[]).simulation
        self.assertEqual(run.result, [7, 9, 9, 7, 8, 3])
        field = next(a for a in run.accesses if a.kind == 'field_read')
        self.assertEqual(self.main.read_text()[field.writer.start:field.writer.end], '旧.金额')

    def test_record_observations_distinguish_shared_field_writes_from_clones(self):
        self.config.write_text('单={金额=3}')
        for copy, expected in [('', 7), ('clone ', 3)]:
            text = ('import ./配置.al as 库\nfrom ./配置.al import 单\neffect 发送(原件)\n'
                    '验证(){' + copy + '旧=单 旧.金额=7 回执=发送(原件=库.单) return [库.单]}')
            self.main.write_text(text)
            run = inquire(capture(self.main).analysis('验证'), '验证', args=[], responses='S').simulation
            self.assertEqual(run.result, [{'金额': expected}])
            self.assertEqual(run.events[0].args, ({'金额': expected},))
            writes = [a for a in run.accesses if a.kind == 'field_read']
            self.assertEqual([text[a.writer.start:a.writer.end] for a in writes], [] if copy else ['旧.金额'] * 2)
            self.assertEqual([a.field_path for a in writes], [] if copy else [('金额',), (0, '金额')])

    def test_freeze_and_call_via_module_binding_and_shadowing(self):
        self.config.write_text('单 = {金额=3, 读=取值}\n取值(){return 9}')
        self.main.write_text('import ./配置.al as 甲\nfrom ./配置.al import 单\n'
                             '局部(单){单=5 return 单}\n验证(){return [局部(单=0),单.金额,甲.单.读()]}\n'
                             '冻结(){旧=单 readonly 单 旧.金额=7 return 甲.单.金额}')
        snap = capture(self.main)
        with start(snap) as run:
            self.assertEqual(run.inquire('冻结', args=[]).gap, 'readonly')
            self.assertEqual(run.inquire('验证', args=[]).simulation.result, [5, 3, 9])

    def test_initialization_pauses_once_and_never_replays_on_resume(self):
        self.main.write_text('effect 读取()\n甲=读取()\n乙=读取()\n验证(){return [甲,乙]}')
        with start(capture(self.main)) as run:
            pending = run.inquire('验证', args=[], responses='T')
            self.assertEqual((pending.gap, pending.simulation.next_request), ('responses_exhausted', 2))
            self.assertEqual(len(pending.simulation.accesses), 1)
            point = run.begin('验证', args=[], responses='S')
            self.assertEqual(point.request.number, 2)
            self.main.write_text('甲=3\n验证(){return 甲}')
            resumed = run.reply(point, 'D', origin='第二项')
            self.assertEqual(resumed.simulation.result, ['S', 'D'])
            self.assertEqual([e.response for e in resumed.simulation.events], ['S', 'D'])
            self.assertEqual(len(resumed.simulation.accesses), 4)

    def test_diamond_once_in_source_order_and_no_scan_or_static_events(self):
        self.config.write_text('effect 读取甲()\neffect 读取乙()\n甲 = 读取甲()\n乙 = 读取乙()\n')
        (self.root / '日报.al').write_text('from ./配置.al import 甲\n取日报(){return 甲}')
        (self.root / '月报.al').write_text('import ./配置.al as 库\n取月报(){return 库.甲}')
        (self.root / '未选.al').write_bytes(b'\xff')
        self.main.write_text('effect 开始()\neffect 结束()\n首 = 开始()\nfrom ./日报.al import 取日报\n'
                             '尾 = 结束()\nfrom ./月报.al import 取月报\n验证(){return [取日报(),取月报()]}')
        snap = capture(self.main)
        self.assertEqual(len(snap.sources), 4)
        info = snap.analysis('验证')
        self.assertFalse(info.diagnostics)
        self.assertIsNone(inquire(info, '验证').simulation)
        self.assertCountEqual([p.effect.name for p in effect_paths(info, '验证')],
                              ['开始', '结束', '读取甲', '读取乙'])
        self.config.write_text('甲=1')
        with start(snap) as run:
            answer = run.inquire('验证', args=[], responses='STDSD')
            self.assertEqual(answer.simulation.result, ['T', 'T'])
            self.assertEqual([e.name for e in answer.simulation.events], ['开始', '读取甲', '读取乙', '结束'])
            self.assertEqual(answer.simulation.remaining, ('D',))
            again = run.inquire('验证', args=[], responses='SSSS')
            self.assertEqual(again.simulation.result, ['S', 'S'])
            self.assertEqual(len(again.simulation.events), 4)

    def test_reading_a_pending_initializer_is_not_declaration_recursion(self):
        self.main.write_text('import ./配置.al as 配置\n甲 = 配置.乙\n验证(){return 甲}\n取(){return 7}')
        for expr in ('主.取()', 'false ∧ 主.甲', '主.甲'):
            self.config.write_text('import ./main.al as 主\n乙 = ' + expr)
            info = capture(self.main).analysis('验证')
            self.assertFalse(info.diagnostics)
            answer = inquire(info, '验证', args=[])
            if expr == '主.甲':
                self.assertIsNone(answer.simulation.result)
                self.assertEqual(answer.gap, 'uninitialized_variable')
                self.assertEqual(answer.location.source, str(self.config))
                self.assertIn('甲', answer.basis)
                self.assertIn('乙', answer.basis)
            else:
                self.assertEqual(answer.simulation.result, 7 if expr == '主.取()' else False)

    def test_forward_read_distinguishes_a_possible_cycle_without_executing_it(self):
        for tail, possible in [('3', False), ('取()', True), ('false ∧ 取()', True)]:
            self.main.write_text('甲=乙\n乙=' + tail + '\n取(){return 甲}\n验证(){return 甲}')
            answer = inquire(capture(self.main).analysis('验证'), '验证', args=[])
            self.assertEqual(answer.gap, 'uninitialized_variable')
            self.assertEqual(answer.location.start, 2)
            self.assertEqual('可能的依赖环' in answer.basis, possible)
            if possible:
                self.assertIn('取', answer.basis)
                self.assertIn('未执行', answer.basis)
            self.assertEqual([a.kind for a in answer.simulation.accesses], ['uninitialized'])

    def test_unused_import_initializes_and_invalidates_observations(self):
        self.main.write_text('import ./配置.al as 配置\n验证(){return 3}')
        cache = Rechecks(verify=True)
        for text, expected in [('次数 = 0', 0), ('effect 读()\n次数 = 读()', 1), ('次数 = 0', 0)]:
            self.config.write_text(text)
            with start(capture(self.main)) as run:
                a = run.inquire('验证', args=[], responses='T', reuse=cache)
                self.assertEqual(a, run.inquire('验证', args=[], responses='T'))
                self.assertEqual(len(a.simulation.events), expected)
        self.assertEqual(cache.recomputed, 2)
