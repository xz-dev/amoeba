import unittest

from amoeba_frontend import read_derived, read_fragment
from amoeba_sdk import For, If, Span, While

ALIASES = (('⊕', '+'), ('⊖', '-'), ('⊗', '∧'))


class DerivedTests(unittest.TestCase):
    def read(self, text, start=0):
        fragment = read_derived(text, '原.al', start, aliases=ALIASES, indent=True)
        self.assertEqual(fragment.diagnostics, ())
        self.assertIs(fragment.text, text)
        return fragment

    def test_scope_boundary_and_restoration(self):
        for tail in ('}\n坏(){§}', '\t\t}', '\t下个(){§}', '\t§'):
            text = 'syntax 数学() {\n\t合计(a,b):\n\t\treturn a ⊕ b\n' + tail
            start = text.index('合计')
            item = self.read(text, start)
            self.assertEqual(item.next_pos, text.index('b\n') + 1)
            self.assertEqual(item.function.span, Span('原.al', start, item.next_pos))
            expression = item.function.body[0].value
            self.assertEqual(expression.operator, '+')
            self.assertEqual(text[expression.span.start:expression.span.end], 'a ⊕ b')
        ordinary = '普通(){return 1 ⊕ 2}'
        self.read(ordinary)
        for reader in (read_fragment, read_derived):
            pos = ordinary.index('⊕')
            self.assertEqual(reader(ordinary, '原.al').diagnostics[0].span, Span('原.al', pos, pos + 1))

    def test_protected_tokens_and_factory_operators(self):
        text = ('算(a,b){ // ⊕ } :\n x = "⊕""\n} ⊖"\n'
                'return a.值 ⊖ 2 > b ⊗ true}§')
        item = self.read(text)
        self.assertEqual(item.next_pos, text.index('§'))
        assign, ret = item.function.body
        self.assertEqual(assign.value.value, '⊕"\n} ⊖')
        self.assertEqual(ret.value.operator, 'and')
        self.assertEqual(ret.value.left.operator, '>')
        self.assertEqual(ret.value.left.left.operator, '-')
        self.assertEqual(ret.value.left.left.left.name, '值')
        for path in ('./⊕.al', '"./⊕.al"'):
            self.assertEqual(self.read(f'import {path} as 模块\n§').import_.path, './⊕.al')

    def test_nested_blocks_comments_types_and_forward_reference(self):
        text = ('首(a: {值: 数}): 数: // }\r\n\r\n// x\r\n'
                '\tif true:\r\n\t while a.值 > 0:\r\n\t  for x in [1]:\r\n'
                '\t  \treturn 后(x=x)\r\n\t return 0\r\n\treturn {值=a.值}\r\n'
                '后(x){return x}')
        first = self.read(text)
        branch, ret = first.function.body
        self.assertIsInstance(branch, If)
        loop, fallback = branch.body
        self.assertIsInstance(loop, While)
        self.assertIsInstance(loop.body[0], For)
        self.assertEqual(fallback.value.value, 0)
        self.assertEqual(text[ret.span.start:ret.span.end], 'return {值=a.值}')
        self.assertEqual(loop.body[0].body[0].value.name, self.read(text, first.next_pos).function.name)

    def test_inline_scope_end_leaves_real_brace_unread(self):
        for body in ('return 1', 'if true:\n  return {值="}"}', 'if true {return 1}',
                     'if true {\n  while true:\n   return 1 }', '// }\n return "}"'):
            with self.subTest(body=body):
                text = 'f():\n ' + body
                self.assertEqual(self.read(text + ' }§').next_pos, len(text))

    def test_mixed_braces_and_layout(self):
        self.read('f(){\n if true:\n  return 1\n}')
        self.read('f():\n if true {\nreturn {\nx=1\n}\n }\n return 0')
        text = 'f(x:\n 数): 数 {return x}'
        self.assertEqual(self.read(text), read_fragment(text, '原.al'))

    def test_bad_layout_and_illegal_body_character(self):
        for text in ('f():', 'f():\n // empty', 'f():\ng(){}', 'f():\n\treturn 1\n    return 2',
                     'f():\n  if true:\n    return 1\n   return 2', 'f():\n if true:\n return 1'):
            with self.subTest(text=text):
                error, = read_derived(text, '原.al', indent=True).diagnostics
                self.assertEqual(error.span.source, '原.al')
                self.assertLessEqual(error.span.end, len(text))
        text = 'f():\n return 1 § 2\ng(){}'
        error, = read_derived(text, '原.al', indent=True).diagnostics
        self.assertEqual(error.span.start, text.index('§'))

    def test_alias_continuations_and_validation(self):
        self.assertEqual(self.read('x=1 ⊕ 2\n§').variable.value.operator, '+')
        item = read_derived('T:=A ⊛ B\n§', '原.al', aliases=(('⊛', '∪'),))
        self.assertEqual(item.next_pos, 8)
        self.assertEqual(item.diagnostics, ())
        self.assertTrue(read_derived('f():\n return 1', '原.al', aliases=ALIASES).diagnostics)
        self.assertEqual(read_derived('x=⊖2', '原.al', aliases=ALIASES).variable.value.value, -2)
        for aliases in ((('⊕', '+'), ('⊕', '-')), (('⊕', '=='),), (('⊕', '='),), ('⊕+',),
                        *(((char, '+'),) for char in 'a名9+/"{}|&∪ ')):
            with self.subTest(aliases=aliases), self.assertRaises(ValueError):
                read_derived('f(){}', '原.al', aliases=aliases)
        with self.assertRaises(TypeError):
            read_derived('f(){}', '原.al', aliases=None)
        with self.assertRaises(TypeError):
            read_derived('f(){}', '原.al', indent=1)
