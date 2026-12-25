"""Observe one path at a time. A declaration alone never supplies a result."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from amoeba_assess import assess
from amoeba_core import analyze, inquire
from amoeba_frontend import parse
from amoeba_recheck import Rechecks
from amoeba_sdk import Environment
from amoeba_session import capture, start


class TypeChecks(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(TemporaryDirectory(dir='/var/tmp')))
        self.root = self.work / 'project'
        self.root.mkdir()
        self.source = self.root / 'main.al'

    def analyze(self, text):
        program, errors = parse(text, 'test.al')
        self.assertFalse(errors)
        return analyze(program, Environment('trial'))

    def ask(self, text, args=()):
        info = self.analyze(text)
        self.assertFalse(info.diagnostics)
        return inquire(info, '入口', args=args)

    def test_same_type_different_business_answer(self):
        for param in ('金额', '金额: 自然数'):
            for result in ('', ': 布尔'):
                for op, expected in [('≥', True), ('>', False)]:
                    text = f'免运费({param}){result} {{return 金额 {op} 100}} 入口(){{return 免运费(金额=100)}}'
                    answer = self.ask(text)
                    self.assertIs(answer.simulation.result, expected)
                    self.assertEqual(len(answer.simulation.contracts), int(bool(result)) + int(':' in param))
                    self.assertTrue(all(c.passed for c in answer.simulation.contracts))

    def test_record_alias_and_shared_write_recheck(self):
        header = ('订单 := {金额: 自然数, 会员: 布尔}\n销售订单 := 订单\n'
                  '取金额(单: 销售订单): 自然数 {return 单.金额}\n')
        body = '入口(){单={金额=99, 会员=true} 旧=单 首次=取金额(单=单) %s return 取金额(单=单)}'
        for edit, result, gap in [('', 99, None), ('旧.金额=7', 7, None), ('旧.金额=false', None, 'parameter_type'),
                                  ('旧={金额=false}', 99, None), ('销售订单=2', 99, None)]:
            answer = self.ask(header + body % edit)
            self.assertEqual((answer.simulation.result, answer.gap), (result, gap))
            self.assertTrue(answer.simulation.contracts[0].passed)
        for record in ('{金额=99}', '{金额=false, 会员=true}'):
            self.assertEqual(self.ask(header + '入口(){return 取金额(单=' + record + ')}').gap, 'parameter_type')

    def test_both_alternatives_can_hold_but_intersection_does_not_overwrite(self):
        header = ('订单 := {金额: 自然数}\n配送 := 订单 ∩ {运费: 自然数}\n自取 := 订单 ∩ {取货码: 自然数}\n'
                  '交付 := 配送 ∪ 自取\n查(单: 交付): 自然数 {return 单.金额}\n')
        for fields, result in [('', None), (',运费=8', 99), (',取货码=7', 99), (',运费=8,取货码=7', 99)]:
            answer = self.ask(header + '入口(){return 查(单={金额=99' + fields + '})}')
            self.assertEqual(answer.simulation.result, result)
            if result is None:
                self.assertEqual(answer.gap, 'parameter_type')
        wrong = header.replace('单.金额', '单.运费') + '入口(){return 查(单={金额=99,取货码=7})}'
        self.assertEqual(self.ask(wrong).gap, 'unresolved_field')
        for val in ('true', '99'):
            conflict = '查(单: {值: 自然数} ∩ {值: 布尔}){return 1} 入口(){return 查(单={值=' + val + '})}'
            self.assertEqual(self.ask(conflict).gap, 'parameter_type')

    def test_numeric_use_in_an_unreached_branch_does_not_override_a_declared_input(self):
        src = ('选(x: 布尔): 布尔 {if x {return true} return x + 1} '
               '入口(){return 选(x=true)}')
        self.assertIs(self.ask(src).simulation.result, True)
        self.assertEqual(self.ask(src.replace('x=true', 'x=false')).gap, 'expected_nat')

    def test_declaration_pending_and_wrong_branch(self):
        pending = self.ask('入口(x): 自然数 {omit}', [1])
        self.assertEqual(pending.status, 'pending')
        self.assertFalse(pending.simulation.contracts)
        self.assertEqual(self.ask('入口(): 自然数 {}').gap, 'missing_return')
        src = '入口(x: 自然数): 自然数 {if x > 3 {return false} return 9}'
        self.assertEqual(self.ask(src, [3]).simulation.result, 9)
        wrong = self.ask(src, [4])
        self.assertEqual((wrong.args, wrong.gap), ((4,), 'return_type'))
        path = wrong.simulation.contracts[-1].path
        self.assertEqual([src[s.start:s.end] for s in path[-2:]], ['x > 3', 'return false'])
        self.assertEqual(self.ask('入口(): {失败: 布尔} {return {失败=1}}').gap, 'return_type')

    def test_only_explicit_type_imports_and_qualified_names(self):
        lib = self.root / 'orders.al'
        lib.write_text('金额 := 自然数\n价格 := 金额\n其他(){§}')
        for imp, name in [('from ./orders.al import 价格', '价格'), ('import ./orders.al as A', 'A.价格')]:
            self.source.write_text(f'{imp}\n入口(x: {name}): 自然数 {{return x}}')
            snap = capture(self.source)
            lookups = []
            info = snap.analysis('入口', lookups=lookups)
            self.assertFalse(info.diagnostics)
            self.assertEqual(inquire(info, '入口', args=[99]).simulation.result, 99)
            self.assertEqual({a.name.name for a in info.program.type_aliases}, {'价格', '金额'})
            self.assertTrue(any(ref.name == name and target.span.source == str(lib)
                                for ref, target in info.type_bindings))
            self.assertIn('金额', [q['name'] for q in lookups])
        self.source.write_text('入口(x: 价格){return x}')
        self.assertIn('unknown_type', [d.code for d in capture(self.source).analysis('入口').diagnostics])
        for prefix in ['甲 := 乙\n乙 := 甲', '甲 := 未定义', '乙(){return 1}\n甲 := 乙']:
            self.assertTrue(self.analyze(prefix + '\n入口(x: 甲){return x}').diagnostics)

    def test_only_transitive_alias_changes_then_undo(self):
        doc = self.root / 'rules.md'
        doc.write_text('读数 99\n')
        q = self.work / 'plan.json'
        use = {'role': 'requirement', 'purpose': '查价格', 'premise': '元', 'minimum': 'return',
               'quote': '读数 99', 'entry': '取值', 'args': {'x': 99}, 'expected': 99}
        q.write_text(json.dumps({'document': doc.name, 'source': self.source.name, 'uses': {'price': use}}))
        base_text = '金额 := 自然数\n价格 := 金额\n取值(x: 价格): 自然数 {return x}'
        self.source.write_text(base_text)
        for allowed in (False, True):
            note = self.work / f'base-{allowed}.json'
            first = assess(q, self.root, allow_simulation=allowed, out=note)['uses']['price']
            self.assertEqual(first['locations'], {'金额': 1, '价格': 2, '取值': 3})
            reopened = assess(note, self.root, allow_simulation=not allowed, reuse=Rechecks())
            row = reopened['uses']['price']
            self.assertEqual(row['definitions'], first['definitions'])
            self.assertEqual(row['changes'], [])
            if allowed:
                self.assertNotIn('previous', row)
                self.assertNotIn('readings', row)
                self.assertEqual(reopened['reuse']['hits'] + reopened['reuse']['recomputed'], 0)
        self.source.write_text(base_text.replace('金额 := 自然数', '金额 := 布尔'))
        preview = assess(note, self.root)['uses']['price']
        self.assertEqual(preview['changes'], ['金额'])
        self.assertNotIn('readings', preview)
        for verify in (False, True):
            cache = Rechecks(verify=verify)
            for base, verdict in [('自然数', 'supported'), ('布尔', 'pending'), ('自然数', 'supported')]:
                self.source.write_text(base_text.replace('金额 := 自然数', '金额 := ' + base))
                warm = assess(q, self.root, allow_simulation=True, reuse=cache)
                cold = assess(q, self.root, allow_simulation=True)
                self.assertEqual(warm['uses'], cold['uses'])
                self.assertEqual(warm['status'], verdict)
                self.assertEqual(warm['reverse']['金额'], ['price'])
                with start(capture(self.source)) as run:
                    answer = run.inquire('取值', args=[99], reuse=cache)
                    self.assertEqual(answer, run.inquire('取值', args=[99]))
                    self.assertEqual(answer.simulation.result, 99 if base == '自然数' else None)
                if base == '布尔':
                    self.assertEqual(warm['uses']['price']['gap'], 'parameter_type')
                    self.assertNotIn('readings', warm['uses']['price'])
