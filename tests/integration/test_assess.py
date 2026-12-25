"""Reopen a use of evidence. The same observation need not support a wider claim."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

SOURCE = '''原稿(金额) {
	if 金额 ≥ 100 { return 0 }
	return 8
}
甲(批) {
	总额 = 0
	for 数 in 批 { 总额 = 总额 + 原稿(金额=数) }
	return 总额
}
乙(批) {
	总额 = 0
	for 数 in 批 {
		if 数 > 0 { 总额 = 总额 + 原稿(金额=数) }
	}
	return 总额
}
网店样本() { return [100,99] }
空样本() { return [] }
'''
DOC = '现状：100 元收 0\n规定：100 元应收 0\n换稿：所有登记入口同答\n范围：取样本\n未关联的原文\n'


class Assess(unittest.TestCase):
    def setUp(self):
        work = Path(self.enterContext(TemporaryDirectory(dir='/var/tmp')))
        self.root = work / 'project'
        self.root.mkdir()
        self.source = self.root / 'fees.al'
        self.doc = self.root / 'terms.md'
        self.source.write_text(SOURCE)
        self.doc.write_text(DOC)
        self.plan = work / 'plan.json'
        self.saved = work / 'pinned.json'
        item = {'entry': '原稿', 'args': {'金额': 100}, 'expected': 0,
                'role': 'current', 'quote': '现状：100 元收 0', 'purpose': '客服答复',
                'premise': '普通订单，以元计', 'minimum': 'return'}
        self.uses = {'fact': item,
                     'policy': dict(item, role='requirement', purpose='核对收费', quote='规定：100 元应收 0',
                                    proposals={'规定：100 元应收 8': 8}),
                     'batch': {'role': 'comparison', 'purpose': '比较样本总额', 'premise': '仅登记的入口',
                               'minimum': 'return', 'left': '甲', 'right': '乙', 'quote': '换稿：所有登记入口同答',
                               'scope': {'范围：取样本': '样本', '范围：取草稿': '草稿'}}}

    def cli(self, *args, status=0, reopen=False, simulate=True, human=False):
        if not reopen:
            self.plan.write_text(json.dumps({'source': self.source.name, 'document': self.doc.name, 'uses': self.uses}))
        cmd = [sys.executable, '-B', '-m', 'amoeba_cli', 'assess', self.saved if reopen else self.plan,
               '--root', self.root, *args]
        if not human:
            cmd.append('--json')
        if simulate:
            cmd.append('--allow-simulation')
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=15, check=False)
        self.assertEqual(result.returncode, status, result.stderr + result.stdout)
        self.assertFalse(result.stderr)
        return result.stdout if human else json.loads(result.stdout)

    def test_default_visibility_keeps_pre_private_evidence_but_a_modifier_does_not(self):
        preview = self.cli('--out', self.saved, simulate=False, status=1)
        before = preview['uses']['fact']['definitions']['原稿']['shape']
        # Shape saved by the installed pre-private CLI for this unchanged declaration.
        self.assertEqual(before, '511655cf254e2a22c8b7ab1b460b3c90b1cc8c65139fd3335e4f0f1933b383fa')
        self.source.write_text('private ' + SOURCE)
        updated = self.cli(reopen=True, simulate=False, status=1)['uses']['fact']
        self.assertEqual(updated['gap'], 'identity_unconfirmed')
        self.assertNotIn('readings', updated)

    def test_file_initializer_is_a_dependency_but_not_a_sample_or_an_entry(self):
        self.source.write_text('门槛=100\n' + SOURCE.replace('≥ 100', '≥ 门槛'))
        preview = self.cli(simulate=False, status=1)
        self.assertEqual(set(preview['reverse']['门槛']), {'fact', 'policy', 'batch'})
        self.assertNotIn('readings', preview['uses']['fact'])
        self.cli('--out', self.saved)
        self.source.write_text(self.source.read_text().replace('门槛=100', '门槛=101'))
        fact = self.cli(reopen=True, status=1)['uses']['fact']
        self.assertEqual((fact['readings'], fact['changes']), (8, ['门槛']))
        self.uses['fact']['entry'] = '门槛'
        self.assertEqual(self.cli(status=1)['uses']['fact']['gap'], 'signature_changed')

    def test_same_claim_cannot_authorize_replacement(self):
        self.uses['replace'] = dict(self.uses['fact'], minimum='all_inputs', purpose='替换全部批次')
        self.uses['archive'] = dict(self.uses['fact'], role='history', purpose='记录旧版')
        first = self.cli('--out', self.saved, status=1)
        self.assertEqual(first['uses']['fact']['status'], 'supported')
        self.assertEqual(first['uses']['replace']['status'], 'pending')
        self.assertEqual(first['uses']['batch']['readings'], {'空样本': [0, 0], '网店样本': [8, 8]})
        self.assertEqual(first['unlinked_lines'], [5])
        self.assertNotIn('authorized', self.saved.read_text())
        original = self.saved.read_bytes()
        preview = self.cli(reopen=True, status=1, simulate=False)
        self.assertFalse(preview['authorized'])
        self.assertNotIn('readings', preview['uses']['fact'])
        self.assertNotIn('previous', preview['uses']['fact'])
        self.source.write_text(SOURCE.replace('≥', '>'))
        new = self.cli(reopen=True, status=1)['uses']
        self.assertEqual(new['archive']['readings'], 0)
        self.assertEqual(new['archive']['version'], first['uses']['archive']['version'])
        self.assertEqual(new['fact']['readings'], 8)
        self.assertEqual(self.saved.read_bytes(), original)

    def test_six_independent_edits(self):
        before = self.cli('--out', self.saved)
        self.source.write_text('// added\n' + SOURCE)
        after = self.cli(reopen=True)
        self.assertEqual(after['uses']['fact']['locations']['原稿'], 2)
        self.assertEqual(before['uses']['fact']['locations']['原稿'], 1)
        self.source.write_text(SOURCE.replace('≥', '>'))
        report = self.cli(reopen=True, status=1)
        self.assertEqual(report['uses']['fact']['disposition'], 'outdated')
        self.assertEqual(report['uses']['policy']['disposition'], 'violated')
        self.assertEqual(report['uses']['batch']['status'], 'supported')
        self.assertEqual(report['uses']['batch']['readings']['网店样本'], [16, 16])
        self.assertEqual(set(report['reverse']['原稿']), set(self.uses))
        self.source.write_text(SOURCE + '补单样本() { return [0] }\n')
        added = self.cli(reopen=True, status=1)['uses']
        self.assertEqual(added['batch']['readings']['补单样本'], [8, 0])
        self.assertEqual(added['batch']['status'], 'counterexample')
        self.assertEqual(added['fact']['status'], 'supported')
        self.source.write_text(SOURCE.replace('样本()', '草稿()'))
        empty = self.cli(reopen=True, status=1)['uses']['batch']
        self.assertEqual(empty['members'], [])
        self.assertEqual(empty['gap'], 'empty_scope')
        self.source.write_text(SOURCE.replace('return 8', 'return 9'))
        same = self.cli(reopen=True)['uses']['batch']
        self.assertEqual(same['previous']['readings']['网店样本'], [8, 8])
        self.assertEqual(same['readings']['网店样本'], [9, 9])
        self.source.write_text(SOURCE)
        self.doc.write_text(DOC.replace('应收 0', '应收 8'))
        proposal = self.cli(reopen=True, status=1)['uses']['policy']
        self.assertEqual((proposal['status'], proposal['expected'], proposal['proposed']), ('pending', 0, 8))
        self.assertEqual(proposal['readings'], 0)

    def test_new_use_of_a_known_rule_needs_no_future_answers(self):
        self.uses['batch']['scope'] = {'范围：取样本': '样本'}
        del self.uses['policy']['proposals']
        self.cli('--out', self.saved)
        self.source.write_text(SOURCE + '新增样本() { return [0] }\n')
        seen = self.cli(status=1, reopen=True)['uses']
        self.assertEqual(seen['batch']['readings']['新增样本'], [8, 0])
        self.doc.write_text(DOC.replace('取样本', '取草稿').replace('应收 0', '应收 7'))
        changed = self.cli(status=1, reopen=True)['uses']
        self.assertEqual(changed['batch']['gap'], 'scope_unconfirmed')
        self.assertEqual(changed['policy']['proposed'], 7)
        self.assertEqual(changed['policy']['expected'], 0)
        self.assertEqual(changed['fact']['status'], 'supported')
        self.doc.write_text('# 去年的说明\n' + DOC)
        self.assertEqual(self.cli(status=1, reopen=True)['uses']['policy']['gap'], 'context_changed')

    def test_scope_definition_is_itself_an_input(self):
        self.cli('--out', self.saved)
        for definition, reason in [('取草稿', 'empty_scope'), ('别的规则', 'scope_unconfirmed')]:
            self.doc.write_text(DOC.replace('取样本', definition))
            report = self.cli(status=1, reopen=True)
            self.assertEqual(report['uses']['batch']['gap'], reason)
            self.assertEqual(report['uses']['policy']['status'], 'supported')
        self.source.write_text(SOURCE + '补单草稿() { return [0] }\n')
        self.doc.write_text(DOC.replace('取样本', '取草稿'))
        result = self.cli(status=1, reopen=True)['uses']['batch']
        self.assertEqual(result['members'], ['补单草稿'])
        self.assertEqual(result['status'], 'counterexample')

    def test_lost_identity_and_independent_price(self):
        self.doc.write_text(DOC + '普通 99 收 8\n')
        self.uses['extra'] = dict(self.uses['policy'], quote='普通 99 收 8', args={'金额': 99}, expected=8)
        self.cli('--out', self.saved)
        self.source.write_text(SOURCE.replace('return 8', 'return 9'))
        revised = self.cli(status=1, reopen=True)['uses']
        self.assertEqual(revised['extra']['status'], 'counterexample')
        self.assertEqual(revised['batch']['status'], 'supported')
        self.source.write_text(SOURCE)
        for text in (DOC, DOC + '普通 99 收 8\n' * 2, DOC + '普通 100 收 8\n'):
            self.doc.write_text(text)
            result = self.cli(status=1, reopen=True)['uses']
            self.assertEqual(result['extra']['status'], 'pending')
            self.assertEqual(result['fact']['status'], 'supported')
        self.source.write_text('原稿(金额) { return 0 }\n' + SOURCE[SOURCE.index('甲('):])
        self.assertEqual(self.cli(status=1, reopen=True)['uses']['fact']['status'], 'pending')

    def test_preview_is_not_a_historical_observation(self):
        self.uses['fact']['role'] = 'history'
        self.cli('--out', self.saved, simulate=False, status=1)
        self.assertEqual(self.cli(reopen=True)['uses']['fact']['readings'], 0)
        self.source.write_text(SOURCE.replace('≥', '>'))
        row = self.cli(reopen=True, status=1)['uses']['fact']
        self.assertEqual(row['gap'], 'missing_history')
        self.assertNotIn('readings', row)
        self.source.write_text('unreadable !')
        self.assertIn('待查', self.cli(reopen=True, human=True, status=1))

    def test_proposal_cannot_erase_a_violation(self):
        self.cli('--out', self.saved)
        self.source.write_text(SOURCE.replace('≥', '>'))
        self.doc.write_text(DOC.replace('应收 0', '应收 8'))
        row = self.cli(reopen=True, status=1)['uses']['policy']
        self.assertTrue(row['proposal_matches'])
        self.assertEqual((row['expected'], row['disposition']), (0, 'violated'))

    def test_a_missing_sample_does_not_hide_a_counterexample(self):
        self.cli('--out', self.saved)
        self.source.write_text(SOURCE + '不明样本(){ omit }\n补单样本(){ return [0] }\n')
        row = self.cli(status=1, reopen=True)['uses']['batch']
        self.assertEqual(row['status'], 'counterexample')
        self.assertEqual(row['readings']['补单样本'], [8, 0])
        self.assertIn('不明样本', row['gaps'])

    def test_saving_again_cannot_confirm_a_lost_identity(self):
        self.cli('--out', self.saved)
        self.source.write_text('原稿(金额) { return 0 }\n' + SOURCE[SOURCE.index('甲('):])
        copy = self.root.parent / 'second.json'
        report = self.cli('--out', copy, status=1, reopen=True)
        self.assertEqual(report['uses']['fact']['gap'], 'identity_unconfirmed')
        self.assertFalse(copy.exists())
        self.assertIn('原稿', report['uses']['fact']['changes'])

    def test_missing_original_and_revoked_copy_do_not_replace_history(self):
        self.uses['archive'] = dict(self.uses['fact'], role='history')
        self.cli('--out', self.saved)
        copy = self.root.parent / 'no-readings.json'
        preview = self.cli('--out', copy, status=1, reopen=True, simulate=False)
        self.assertFalse(preview['saved'])
        self.assertFalse(copy.exists())
        self.assertNotIn('readings', preview['uses']['archive'])
        for path, gap in [(self.doc, 'missing_document'), (self.source, 'missing_source')]:
            text = path.read_text()
            path.unlink()
            report = self.cli(reopen=True, status=1)
            self.assertEqual(report['uses']['policy']['gap'], gap)
            self.assertEqual(report['uses']['policy']['previous']['readings'], 0)
            self.assertIn('policy', report['reverse']['原稿'])
            self.assertTrue(report['uses']['archive']['historical'])
            self.assertEqual(report['uses']['archive']['readings'], 0)
            self.assertNotIn('readings', report['uses']['policy'])
            path.write_text(text)

    def test_no_permission_in_data_or_implicit_selection(self):
        self.uses['fact']['authorized'] = True
        self.cli(status=2)
        del self.uses['fact']['authorized']
        self.cli('--out', self.root / 'saved', status=2)
        self.assertFalse((self.root / 'saved').exists())
        self.cli('--out', self.saved)
        self.cli('--out', self.saved, status=2)
        self.assertIn('未授权', self.cli(human=True, simulate=False, status=1))
        self.source.write_text(SOURCE.replace('原稿(金额)', '原稿(天数)').replace('金额 ≥', '天数 ≥'))
        self.assertEqual(self.cli(status=1, reopen=True)['uses']['fact']['status'], 'pending')
