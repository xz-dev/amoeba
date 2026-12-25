"""Actual two-key handoff with local, observable argument evaluation order."""

import unittest
from itertools import permutations, product

from amoeba_core import analyze, simulate
from amoeba_language import read_module
from amoeba_sdk import Environment, Span


def observe(data):
    names = '甲乙丙'
    args = ','.join(f'{names[n - 1]}=记(数={n})' for n in data['书写'])
    first, second = (names[n - 1] for n in data['引用序'])
    call = f'处理({args})'
    source = ('写法(){return {块={处理=展开}}}\n'
              '展开(甲,乙,尾){return {一=' + first + ',二=' + second + ',动作=尾}}\n'
              '处理(一,二,动作){return [一,二,动作()]}\n'
              'syntax 写法(){ 主(){状态={序=[]} 记(数){状态.序=状态.序.接上(元素=数) return 数} 结果='
              + call + '{记(数=3)} return [结果,状态.序]} }')
    reading = read_module(source, '主')
    assert not reading.pending
    if reading.diagnostics:
        error, = reading.diagnostics
        start = source.index(call)
        expected = Span('主', start, start + len(call))
        if error.code in ('duplicate_argument', 'unknown_argument'):
            keys = data['书写']
            i = next(i for i, key in enumerate(keys) if key > 2 or key in keys[:i])
            position = start + len('处理(') + sum(len(arg) + 1 for arg in args.split(',')[:i])
            expected = Span('主', position, position + 1)
        assert error.span == expected, error
        return error.code
    info = analyze(reading.program, Environment(reading.version))
    assert not info.diagnostics, info.diagnostics
    run = simulate(info, '主', [], 'SD')
    assert not run.error and not run.events and run.remaining == ('S', 'D'), run
    values, effects = run.result
    assert values == effects, run
    return ','.join(map(str, effects))


class NamedTransform(unittest.TestCase):
    def test_each_argument_and_block_has_one_slot(self):
        for keys in permutations((1, 2)):
            for refs in product((1, 2), repeat=2):
                answer = observe({'书写': keys, '引用序': refs})
                expected = ','.join(map(str, (*keys, 3))) if refs == keys else 'invalid_syntax_rule'
                self.assertEqual(answer, expected, (keys, refs))

    def test_first_bad_key_precedes_missing_key(self):
        for keys, reason in (((1,), 'missing_argument'), ((1, 1), 'duplicate_argument'), ((3, 1), 'unknown_argument')):
            self.assertEqual(observe({'书写': keys, '引用序': [1, 2]}), reason)
