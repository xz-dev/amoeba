"""Named argument binding must not hide changes of evaluation order in recovered text."""

import unittest
from dataclasses import replace
from itertools import permutations

from amoeba_core import analyze, simulate
from amoeba_frontend import parse
from amoeba_frontend.blocks import as_functions
from amoeba_frontend.scoped import language
from amoeba_sdk import Environment, Span
from amoeba_sdk.reading import Selection, read_scoped


class BlockRecovery(unittest.TestCase):
    def test_argument_order_is_visible_even_when_values_match(self):
        def resolve(call):
            targets = {'a': '甲', 'b': '乙', 'c': '丙'}
            return Span('rule', 0, 1), (*[targets[k.name] for k in call.keys], '动作')

        reader = language(blocks=resolve)
        for keys in permutations('abc'):
            order = ['abc'.index(k) + 1 for k in keys]
            args = ', // ) }\r\n'.join(f'{k}=记(数={n})' for k, n in zip(keys, order, strict=True))
            text = ('组(甲,乙,丙,动作){return [甲,乙,丙,动作()]} 主(){状态={序=[]} '
                    '记(数){状态.序=状态.序.接上(元素=数) return 数} 结果=组('
                    + args + '){记(数=4)} return [结果,状态.序]}')
            reading = read_scoped(text, '原', reader, None)
            self.assertFalse(reading.diagnostics)
            output = as_functions(reading)
            self.assertEqual(output.count('// ) }\r\n'), 2)
            recovered, errors = parse(output, '原')
            self.assertFalse(errors)
            for program in (reading.program, recovered):
                info = analyze(program, Environment('v'))
                self.assertFalse(info.diagnostics)
                run = simulate(info, '主', [], [])
                self.assertIsNone(run.error)
                self.assertEqual(run.result, [[1, 2, 3, 4], [*order, 4]])

    def test_cannot_attach_expansions_to_delimiters_or_change_source(self):
        rule = Span('rule', 0, 1)
        active = language(blocks=lambda _: (rule, ('动作',)))
        reading = read_scoped('syntax 例(){主(){return 用(){1}}}', '原', language(), lambda *_: Selection(active, (rule,)))
        opening, body, closing = reading.steps
        for step in (opening, closing):
            syntax = replace(step.syntax, expansions=body.syntax.expansions)
            steps = tuple(replace(s, syntax=syntax) if s is step else s for s in reading.steps)
            with self.assertRaisesRegex(ValueError, '启用头或闭合处不能展开块'):
                as_functions(replace(reading, steps=steps))
        with self.assertRaisesRegex(ValueError, '展开原文不一致'):
            as_functions(replace(reading, text=reading.text + ' '))
