"""3.2: names change their referent; field updates change a shared object."""

import unittest

from amoeba_core import analyze, simulate
from amoeba_frontend import parse
from amoeba_sdk import Environment


def run(text, inputs=()):
    program, errors = parse(text, 'references.al')
    if errors:
        raise AssertionError(errors)
    info = analyze(program, Environment('v', frozenset({'读'})))
    return simulate(info, '入口', [], inputs)


class References(unittest.TestCase):
    def test_rebinding_does_not_write_through(self):
        for initial, change, expected in [('3', '乙 - 1', 3), ('true', '¬乙', True)]:
            result = run(f'入口(){{甲={initial} 乙=甲 乙={change} return 甲}}')
            self.assertIsNone(result.error)
            self.assertEqual(result.result, expected)
        record = run('入口(){甲={金额=99} 乙=甲 乙={金额=120} return 甲.金额}')
        self.assertEqual(record.result, 99)

    def test_shared_field_write_and_rebound_parameter(self):
        result = run('''入口(){
            甲={明细={金额=99}} 乙=甲
            原额=甲.明细.金额
            新额=改(订单=乙)
            return {原额, 新额, 现额=甲.明细.金额}
        }
        改(订单){
            订单.明细.金额=120
            订单={明细={金额=8}}
            return 订单.明细.金额
        }''')
        self.assertIsNone(result.error)
        self.assertEqual(result.result, {'原额': 99, '新额': 8, '现额': 120})

    def test_record_event_keeps_the_value_at_call_time(self):
        result = run('入口(){甲={金额=99} 结果=读(订单=甲) 甲.金额=120 return 甲.金额}', ['S'])
        self.assertEqual(result.result, 120)
        self.assertEqual(result.events[0].args, ({'金额': 99},))

    def test_dynamic_public_keys_before_argument_events(self):
        text = '''入口(){return 应用(费用=计算)}
            应用(费用){return 费用(记录=读())}
            计算(金额){return 金额}'''
        result = run(text, ['S'])
        self.assertEqual(result.error.code, 'unknown_argument')
        self.assertEqual(result.events, ())
        result = run(text.replace('计算(金额){return 金额}', '计算(记录){return 记录}'), ['S'])
        self.assertEqual(result.result, 'S')
        self.assertEqual(len(result.events), 1)

    def test_nested_method_is_not_executed_by_assembly(self):
        text = '''入口(){
            模块=构造(值=3)
            return 模块.值
        }
        构造(值){
            取数(){return 读(编号=值)}
            return {值, 取数}
        }'''
        result = run(text, ['T'])
        self.assertEqual((result.result, result.events), (3, ()))
        called = run(text.replace('return 模块.值', 'return 模块.取数()'), ['T'])
        self.assertEqual(called.result, 'T')
        self.assertEqual(called.events[0].args, (3,))

    def test_freeze_follows_existing_aliases_and_nested_fields(self):
        for freeze in ('readonly a', 'readonly frozen = a'):
            text = '入口(){inner={x=1} a={nested=inner} b=a b.nested.x=2 ' + freeze
            before = run(text + ' return inner.x}')
            self.assertEqual(before.result, 2)
            for target in ('inner', 'b.nested', 'a.nested'):
                self.assertEqual(run(text + ' ' + target + '.x=3 return 0}').error.code, 'readonly')

    def test_readonly_initializer_once_and_clone_is_deep(self):
        result = run('''入口(){
            子={金额=99}
            readonly a={结果=读(), 左=子, 右=子}
            clone b = a
            b.左.金额=120
            return {旧=a.左.金额, 新=b.右.金额}
        }''', ['S', 'D'])
        self.assertEqual(result.result, {'旧': 99, '新': 120})
        self.assertEqual(result.remaining, ('D',))

    def test_rebinding_a_method_name_preserves_the_original_alias(self):
        result = run('入口(){g=f readonly f=0 f(){return 1} return g()}')
        self.assertEqual(result.result, 1, result.error)
        result = run('入口(){x=7 g=f f=2 f(){return x} return {旧=g(), 新=f}}')
        self.assertEqual(result.result, {'旧': 7, '新': 2}, result.error)

    def test_deep_clone_closes_the_cycle_on_the_copy(self):
        result = run('''入口(){
            a={next=0,n=1} t=a n=1000
            while n>0 {t={next=t} n=n-1}
            a.next=t readonly a clone b=a
            t=b.next n=1000
            while n>0 {t=t.next n=n-1}
            t.n=3
            return {原=a.n, 副本=b.n}
        }''')
        self.assertEqual(result.result, {'原': 1, '副本': 3}, result.error)

    def test_cycle_and_cloned_method_share_only_the_new_state(self):
        cycle = run('入口(){a={next=0,n=1} a.next=a readonly a clone b=a b.next.n=2 return a.n+b.n}')
        self.assertEqual(cycle.result, 3)
        text = '''构造(){
            无关={次数=0}
            状态={次数=0}
            增加(){状态.次数=状态.次数+1 return 状态.次数}
            接口={增加, 状态}
            readonly 接口
            无关.次数=1
            return 接口
        }
        入口(){a=构造() clone b=a r=b.增加() return {原=a.状态.次数, 副本=b.状态.次数}}'''
        self.assertEqual(run(text).result, {'原': 0, '副本': 1})
        self.assertEqual(run(text.replace('b.增加()', 'a.增加()')).error.code, 'readonly')

    def test_reject_duplicate_and_missing_fields(self):
        for body, code in [('甲={金额=1,金额=2} return 甲', 'duplicate_field'),
                           ('甲={金额=1} 甲.金額=2 return 甲', 'unresolved_field'),
                           ('甲={金额=1} return 甲.金額', 'unresolved_field')]:
            with self.subTest(body=body):
                self.assertEqual(run('入口(){'+body+'}').error.code, code)
