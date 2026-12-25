import unittest
from dataclasses import replace

from amoeba_frontend import read_derived, read_fragment
from amoeba_frontend.scoped import language
from amoeba_sdk import Binary, Call, Name, Not, Span


class OperatorTests(unittest.TestCase):
    def setUp(self):
        self.fn = read_fragment('合(左,右){return 左-右}', '库').function
        self.infix = (('⊙', '+', self.fn),)

    def test_initializer_keeps_grouping_and_absolute_positions(self):
        text = '前文 x=甲()+乙⊕丙 // ⊙\n ⊙丁⊙(戊⊙"⊙")§'
        item = read_derived(text, '原', 3, aliases=(('⊕', '+'),), infix=self.infix)
        self.assertEqual(item.diagnostics, ())
        self.assertEqual(item.next_pos, text.index('§'))
        outer = item.variable.value
        first, nested = outer.args
        self.assertIsInstance(first, Call)
        self.assertIsInstance(nested, Call)
        self.assertEqual(nested.args[1].value, '⊙')
        left, right = first.args
        self.assertIsInstance(left, Binary)
        self.assertEqual((left.left.operator, left.operator), ('+', '+'))
        self.assertEqual(left.left.left.name, '甲')
        pos = text.index('⊙丁')
        self.assertEqual(first.span, Span('原', text.index('甲'), pos + 2))
        self.assertEqual(right, Name(Span('原', pos + 1, pos + 2), '丁'))
        self.assertEqual(first.keys, tuple(Name(Span('原', pos, pos + 1), key) for key in ('左', '右')))
        self.assertEqual((first.name, first.definition), ('合', self.fn.span))
        self.assertEqual(read_fragment('例(){return 甲⊙乙}', '原').diagnostics[0].code, 'syntax_error')

    def test_scoped_condition_and_block(self):
        lang = language(infix=self.infix, condition=(True, False), blocks=lambda _: (self.fn.span, ('做',)))
        text = '先(){} 后(){if a⊙b {return 包(){c⊙d}}}§'
        syntax = lang.reader(text, '原', text.index('后'))
        self.assertEqual(syntax.span.end, text.index('§'))
        branch = lang.expand(syntax).functions[0].body[0]
        self.assertIsInstance(branch.condition, Not)
        self.assertEqual(branch.condition.operand.definition, self.fn.span)
        self.assertEqual(branch.body[0].body[0].value.definition, self.fn.span)

    def test_validation_and_version(self):
        for entry in (('⊙', '-', self.fn), ('+', '+', self.fn), ('⊙', '+', replace(self.fn, params=()))):
            with self.assertRaises(ValueError):
                language(infix=(entry,))
        with self.assertRaises(ValueError):
            language(aliases=(('⊙', '+'),), infix=self.infix)

        def version(body, source='库'):
            fn = read_fragment('合(左,右){return ' + body + '}', source).function
            return language(infix=(('⊙', '+', fn),)).version

        self.assertEqual(version('左-右'), language(infix=self.infix).version)
        self.assertNotEqual(version('左-右'), version('左+右'))
        self.assertNotEqual(version('{左}'), version('{左}', '别库'))
