"""3.2: check per-order fees and visible queries independently."""

from pathlib import Path
import unittest

from amoeba_core import analyze, simulate
from amoeba_frontend import parse
from amoeba_sdk import Environment


EXAMPLE = Path(__file__).resolve().parents[2] / 'examples/fees/batch.al'
SOURCE = EXAMPLE.read_text(encoding='utf-8')
ORDERS = (
    ('{金额=99, 会员=false}', 8, [99], [99]),
    ('{金额=99, 会员=true}', 0, [], [99]),
    ('{金额=100, 会员=false}', 0, [100], [100]),
    ('{金额=100, 会员=true}', 0, [], [100]),
    ('{金额=119, 会员=false}', 0, [119], [119]),
    ('{金额=119, 会员=true}', 0, [], [119]),
    ('{金额=120, 会员=false}', 0, [120], [120]),
    ('{金额=120, 会员=true}', 0, [], [120]),
)
EARLY_QUERY = '''
提前查询(记录) {
    费用 = 按金额计费(金额=记录.金额)
    if 记录.会员 { return 0 }
    return 费用
}
'''


class BatchFees(unittest.TestCase):
    def run_batch(self, orders=None, operation='订单费用', extra=''):
        text = SOURCE
        entry = '入口'
        if orders is not None:
            # Replace the original batch so it cannot supply unrelated field declarations.
            text = text[:text.index('入口()')] + extra + (
                f'入口() {{ return 整批费用(记录序列=[{orders}], 每笔费用={operation}) }}')
        program, errors = parse(text, str(EXAMPLE))
        self.assertEqual(errors, ())
        analysis = analyze(program, Environment('v', frozenset({'记录查询'})))
        self.assertEqual(analysis.diagnostics, ())
        result = simulate(analysis, entry, [], ['T', 'S', 'D'] * 3)
        calls = {site.call.span: site.call for site in analysis.calls}
        for event in result.events:
            self.assertEqual([key.name for key in calls[event.span].keys], ['金额'])
        return result

    def check_fees(self, result, total, queries):
        self.assertIsNone(result.error)
        self.assertEqual(result.result, total)
        self.assertEqual([(e.name, e.args) for e in result.events],
                         [('记录查询', (amount,)) for amount in queries])

    def test_amount_only_interface_conflict_and_member_first_repair(self):
        model = EXAMPLE.with_name('membership.al')
        program, errors = parse(model.read_text(encoding='utf-8'), str(model))
        self.assertFalse(errors)
        info = analyze(program, Environment('membership'))
        self.assertFalse(info.diagnostics)

        def allowed(amount, member, price, member_first):
            answers = set()
            for reply in (False, True):
                run = simulate(info, '代入', [amount, member, reply, member_first], ['S'])
                skipped = member and member_first
                self.assertIsNone(run.error)
                self.assertEqual([(e.name, e.args) for e in run.events],
                                 [] if skipped else [('记录查询', (amount,))])
                self.assertEqual(run.remaining, ('S',) if skipped else ())
                if run.result == price:
                    answers.add(reply)
            return answers

        ordinary = allowed(99, False, 8, False)
        member = allowed(99, True, 0, False)
        self.assertEqual((ordinary, member), ({False}, {True}))
        self.assertFalse(ordinary & member)
        for amount, price in [(99, 8), (100, 0), (101, 0)]:
            ordinary = allowed(amount, False, price, True)
            member = allowed(amount, True, 0, True)
            self.assertEqual(member, {False, True})
            self.assertEqual(ordinary & member, {amount >= 100})

    def test_each_order(self):
        for order, fee, queries, early_queries in ORDERS:
            with self.subTest(order=order):
                self.check_fees(self.run_batch(order), fee, queries)
                self.check_fees(self.run_batch(order, '提前查询', EARLY_QUERY), fee, early_queries)

    def test_early_query_keeps_total_but_exposes_member_amounts(self):
        orders = ', '.join(order for order, *_ in ORDERS)
        self.check_fees(self.run_batch(orders), 8, [99, 100, 119, 120])
        self.check_fees(self.run_batch(orders, '提前查询', EARLY_QUERY), 8,
                        [99, 99, 100, 100, 119, 119, 120, 120])

    def test_member_99_skips_even_a_failing_query(self):
        # This stub propagates a timeout instead of converting it into a price.
        member = 'if 记录.会员 {return 0}'
        query = '响应=H(金额=记录.金额) if 响应.超时 {return 响应}'
        env = Environment('v', frozenset({'H'}), frozenset({'超时'}))
        for order, expected in [((member, query), (0, [], ('T', 'S'))),
                                ((query, member), ('T', [(99,)], ('S',)))]:
            text = ('入口(){return 费用(记录={金额=99, 会员=true})}\n'
                    '费用(记录){' + ' '.join(order) + ' return 8}')
            program, errors = parse(text, 'member.al')
            self.assertFalse(errors)
            info = analyze(program, env)
            self.assertEqual(info.direct_effects('费用'), {'H'})
            run = simulate(info, '入口', [], 'TS')
            self.assertIsNone(run.error)
            self.assertEqual((run.result, [e.args for e in run.events], run.remaining), expected)
            if run.events:
                event, = run.events
                self.assertEqual(text[event.span.start:event.span.end], 'H(金额=记录.金额)')
                self.assertEqual(event.response, 'T')

    def test_empty_batch_and_per_order_threshold(self):
        self.check_fees(self.run_batch(''), 0, [])
        self.check_fees(self.run_batch('{金额=60, 会员=false}, {金额=60, 会员=false}'), 16, [60, 60])
        self.check_fees(self.run_batch(), 8, [100, 99])

    def test_skipped_field_does_not_require_a_literal_anywhere(self):
        self.check_fees(self.run_batch('{会员=true}'), 0, [])
        result = self.run_batch('{会员=false}')
        self.assertEqual((result.error.code, result.error.message), ('unresolved_field', '金额'))
        self.assertEqual(result.events, ())

    def test_known_owner_cannot_borrow_an_unrelated_field(self):
        for obj in ('{金额=99}', '记录查询(金额=99)'):
            text = '旁支(){return {会员=true}} 入口(){a=' + obj + ' b=a return b.会员}'
            program, errors = parse(text, 'owners.al')
            self.assertEqual(errors, ())
            analysis = analyze(program, Environment('v', frozenset({'记录查询'})))
            self.assertEqual([(d.code, d.span.start) for d in analysis.diagnostics],
                             [('unresolved_field', text.index('b.会员'))])

    def test_amount_only_operation_rejects_record_key_at_callback(self):
        result = self.run_batch('{金额=99, 会员=false}', '按金额计费')
        self.assertEqual(result.error.code, 'unknown_argument')
        start = SOURCE.index('每笔费用(记录=当前记录)') + len('每笔费用(')
        self.assertEqual((result.error.span.start, result.error.span.end), (start, start + len('记录')))
        self.assertEqual(result.events, ())
