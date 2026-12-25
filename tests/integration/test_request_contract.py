"""A successful retry need not satisfy the monthly query contract (§6.5.1)."""

from dataclasses import replace
from pathlib import Path
import unittest

from amoeba_core import analyze, inquire, simulate
from amoeba_frontend import parse
from amoeba_sdk import Effect, Environment, Name, Span


SOURCE = Path(__file__).resolve().parents[2] / 'examples/retry/cases/orders.al'
ENV = Environment('demo', externals=frozenset({'客户端.查询'}), fields=frozenset({'超时'}))


class RequestContract(unittest.TestCase):
    def test_independent_signature_rejects_both_keys_before_simulation(self):
        month = Name(Span('contract', 6, 8), '月份')
        declared = Effect('客户端.查询', (month,), Span('contract', 0, 9))
        env = Environment('demo', fields=ENV.fields, effects=(declared,))
        original = SOURCE.read_text(encoding='utf-8')
        before, errors = parse(original, SOURCE.name)
        self.assertFalse(errors)
        good = analyze(before, env)
        self.assertFalse(good.diagnostics)
        self.assertEqual(good.direct_effects('查询订单'), {'客户端.查询'})
        self.assertEqual(len(good.uses_of(month.span)), 2)
        self.assertEqual(len(good.uses_of(declared.span)), 2)
        self.assertEqual(simulate(good, '本月订单', [6], 'TSD').remaining, ('D',))

        bad = original.replace('月份=月份', '天数=月份')
        program, errors = parse(bad, SOURCE.name)
        self.assertFalse(errors)
        info = analyze(program, env)
        wrong = [d for d in info.diagnostics if d.code == 'unknown_argument']
        self.assertEqual([d.span.start for d in wrong], [bad.index('天数'), bad.rindex('天数')])
        self.assertEqual([d.message for d in wrong], ['天数', '天数'])
        run = simulate(info, '本月订单', [6], 'TSD')
        self.assertEqual((run.events, run.remaining), ((), ('T', 'S', 'D')))
        self.assertEqual(run.error.code, 'unknown_argument')

    def test_imported_effect_cannot_replace_an_independent_signature(self):
        root, errors = parse('import ./api.al as 客户端\nf(){return 客户端.查询(天数=6)}', 'f.al')
        self.assertFalse(errors)
        api, errors = parse('effect 查询(天数)', 'api.al')
        self.assertFalse(errors)
        program = replace(root, imports=(replace(root.imports[0], target='api.al'),), effects=api.effects)
        month = Name(Span('contract', 0, 2), '月份')
        env = Environment('v', effects=(Effect('客户端.查询', (month,)),))
        info = analyze(program, env)
        self.assertEqual(info.diagnostics[0].code, 'conflicting_effect')
        self.assertEqual(simulate(info, 'f', (), 'S').events, ())

    def test_zero_parameters_differ_from_an_unknown_signature(self):
        program, errors = parse('f(){return 请求(参数=读取())}', 'request.al')
        self.assertFalse(errors)
        names = frozenset({'请求', '读取'})
        plain = analyze(program, Environment('demo', names))
        old = inquire(plain, 'f', args=(), responses='TS')
        self.assertEqual([e.response for e in old.simulation.events], ['T', 'S'])
        self.assertIsNone(plain.calls[0].effect.params)
        declared = analyze(program, Environment('demo', names, effects=(Effect('请求', ()),)))
        self.assertIn('effects', old.against(declared).gap)
        run = simulate(declared, 'f', [], 'TS')
        self.assertEqual(run.error.code, 'unknown_argument')
        self.assertEqual((run.events, run.remaining), ((), ('T', 'S')))

    def test_reordered_signature_changes_evidence_not_evaluation_order(self):
        program, errors = parse('f(){return 请求(乙=读取(),甲=读取())}', 'request.al')
        self.assertFalse(errors)
        a = Name(Span('contract', 0, 1), '甲')
        b = Name(Span('contract', 2, 3), '乙')

        def bind(params):
            env = Environment('v', frozenset({'读取'}), effects=(Effect('请求', params),))
            return analyze(program, env)

        old = inquire(bind((a, b)), 'f', args=(), responses='TSD')
        event = old.simulation.events[-1]
        self.assertEqual([k.name for k in event.keys], ['乙', '甲'])
        self.assertEqual(event.args, ('T', 'S'))
        self.assertEqual(old.simulation.result, 'D')
        newer = bind((b, a))
        self.assertFalse(newer.diagnostics)
        self.assertEqual(old.against(newer).status, 'stale')
        self.assertEqual(simulate(newer, 'f', [], 'TSD'), old.simulation)
        with self.assertRaises(ValueError):
            Effect('请求', (a, a))
        with self.assertRaises(ValueError):
            Environment('v', effects=(Effect('请求', (a,)), Effect('请求', (b,))))

    def test_same_responses_can_hide_wrong_keys_or_retry_value(self):
        original = SOURCE.read_text(encoding='utf-8')
        wrong_keys = original.replace('月份=月份', '天数=月份')
        before, _, after = original.rpartition('月份=月份')
        wrong_retry = before + '月份=12' + after

        for version, text, expected_errors in (
            ('original', original, []),
            ('both keys', wrong_keys, [(1, 'key', '天数'), (2, 'key', '天数')]),
            ('retry value', wrong_retry, [(2, 'value', 12)]),
        ):
            with self.subTest(version=version):
                program, diagnostics = parse(text, SOURCE.name)
                self.assertFalse(diagnostics)
                info = analyze(program, ENV)
                self.assertFalse(info.diagnostics)
                run = simulate(info, '本月订单', [6], 'TSD')
                self.assertIsNone(run.error)
                self.assertEqual((run.result, len(run.events), run.remaining), ('S', 2, ('D',)))

                sites = [edge.call for edge in info.calls if edge.caller == '查询订单']
                self.assertLess(sites[0].span.start, sites[1].span.start)
                errors = []
                for attempt, (event, site) in enumerate(zip(run.events, sites, strict=True), 1):
                    self.assertEqual(event.span, site.span)
                    self.assertEqual(event.keys, site.keys)
                    self.assertEqual(event.argument_spans, (site.args[0].span,))
                    key, = event.keys
                    value, = event.args
                    self.assertEqual(text[key.span.start:key.span.end], key.name)
                    self.assertEqual(event.name, '客户端.查询')
                    if key.name != '月份':
                        errors.append((attempt, 'key', key.name))
                    if value != 6:
                        errors.append((attempt, 'value', value))
                self.assertEqual(errors, expected_errors)
