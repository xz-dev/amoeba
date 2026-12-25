"""3.2: a method stays bound to its instance, not to the caller's variable."""

from pathlib import Path
import unittest

from amoeba_core import analyze, simulate
from amoeba_frontend import parse
from amoeba_sdk import Environment


EXAMPLE = Path(__file__).resolve().parents[2] / 'examples/reports/counter.al'


def run(body=None, inputs=()):
    text = EXAMPLE.read_text(encoding='utf-8')
    entry = '入口'
    if body is not None:
        text += '\n验证(){' + body + '}'
        entry = '验证'
    program, errors = parse(text, str(EXAMPLE))
    if errors:
        raise AssertionError(errors)
    info = analyze(program, Environment('v', frozenset({'读'})))
    return simulate(info, entry, [], inputs)


class ClassInstances(unittest.TestCase):
    def test_counter_example_writes_field_then_calls_method(self):
        result = run()
        self.assertEqual(result.result, 12, result.error)

    def test_returned_value_and_field_agree_and_other_instance_is_unchanged(self):
        result = run('''甲=计数器(初值=0) 乙=计数器(初值=0)
            甲.次数=10 结果=甲.增加(数量=2)
            return {结果,甲值=甲.次数,乙值=乙.次数}''')
        self.assertEqual(result.result, {'结果': 12, '甲值': 12, '乙值': 0}, result.error)

    def test_instances_have_independent_fields(self):
        result = run('''甲=计数器(初值=3) 乙=计数器(初值=3)
            新值=甲.增加(数量=2)
            return {甲值=甲.次数, 乙值=乙.次数}''')
        self.assertEqual(result.result, {'甲值': 5, '乙值': 3}, result.error)

    def test_extracted_method_keeps_receiver_after_rebinding(self):
        result = run('''计数=计数器(初值=1) 原件=计数 增加=计数.增加
            计数=计数器(初值=10)
            新值=增加(数量=2)
            return {旧=原件.次数, 新=计数.次数}''')
        self.assertEqual(result.result, {'旧': 3, '新': 10}, result.error)

    def test_readonly_blocks_method_write_through_existing_alias(self):
        result = run('''计数=计数器(初值=1) 别名=计数 readonly 计数
            return 别名.增加(数量=2)''')
        self.assertEqual(result.error.code, 'readonly')

    def test_cloned_method_writes_to_copy(self):
        result = run('''readonly 原件=计数器(初值=1) clone 副本=原件
            新值=副本.增加(数量=2)
            return {旧=原件.次数, 新=副本.次数}''')
        self.assertEqual(result.result, {'旧': 1, '新': 3}, result.error)

    def test_unknown_key_rejected_before_argument_events(self):
        for body in ('return 计数器(起点=读())',
                     '计数=计数器(初值=0) return 计数.增加(增量=读())',
                     '计数=计数器(初值=0) return 计数.增加(this=读(),数量=2)'):
            with self.subTest(body=body):
                result = run(body, ['S'])
                self.assertEqual(result.error.code, 'unknown_argument')
                self.assertEqual(result.events, ())
