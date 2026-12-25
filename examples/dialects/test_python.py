import unittest
from dataclasses import replace
from functools import partial

from amoeba_sdk import Call, Name, Unsupported, format_source
from amoeba_sdk.translation import restore, translate
from personal_python import emit, read


class PythonTests(unittest.TestCase):
    def test_roundtrip(self):
        text = ('# 中文?\r\ndef 检查(结果,备用):\r\n    #检查\r\n    # ?\r\n'
                '    结果?\r\n    # 返回\r\n    return 备用\r\n')
        for mode in ('same', 'convert'):
            doc = read(text, '个人', mode=mode)
            fn, = doc.program.functions
            guard, last = fn.body
            self.assertEqual([c.before for c in doc.comments],
                             [fn.span, guard.span, guard.span, last.span])
            self.assertEqual([c.body for c in doc.comments], [' 中文?', '检查', ' ?', ' 返回'])
            self.assertEqual(text[guard.span.start:guard.span.end], '结果?')
            self.assertIsInstance(guard.body[0].value, Call if mode == 'convert' else Name)
            translation = translate(doc, '标准', emit=emit, read=read)
            target = translation.rendered
            compile(target.text, '标准', 'exec')
            self.assertNotIn('\n', target.text.replace('\r\n', ''))
            self.assertEqual(restore(target, translation), text)
            self.assertEqual(emit(target, mode=mode), text.replace('结果,备用', '结果, 备用'))
            with self.assertRaises(Unsupported):
                emit(target, mode='same' if mode == 'convert' else 'convert')

    def test_implicit_block_layout_keeps_comments_and_multiple_dedents(self):
        text = ('def 选(结果,备用):\r\n  # 结果?\r\n  结果?\r\n  if 备用.failed:\r\n'
                '     return 备用\r\n  # 备用?\r\n  return 结果\r\n# 另一份\r\ndef f(x): return x')

        def layout(raw, source):
            doc = read(raw, source, mode='same')
            return doc.program, doc.layout, ()

        formatted = format_source(text, 'm', layout, {}, indent='    ')
        self.assertEqual(formatted, text.replace('\n     return 备用', '\n        return 备用')
                         .replace('\n  #', '\n    #').replace('\n  结果', '\n    结果')
                         .replace('\n  if', '\n    if').replace('\n  return 结果', '\n    return 结果'))

    def test_explicit(self):
        text = ('def 检查(输入, b):\n    if 输入.failed: return convert(输入)\n'
                '    return b\n\ndef f(x): return x\n')
        doc = read(text, '原文')
        fn, other = doc.program.functions
        guard = fn.body[0]
        call = guard.body[0].value
        for node, spelling in [(fn.params[0], '输入'), (guard.condition, '输入.failed'),
                               (guard.condition.owner, '输入'), (call, 'convert(输入)'),
                               (call.args[0], '输入'), (other, 'def f(x): return x')]:
            self.assertEqual(text[node.span.start:node.span.end], spelling)
        translate(doc, '个人', emit=partial(emit, mode='convert'), read=partial(read, mode='convert'))
        bad = replace(fn, body=(replace(guard, body=(fn.body[-1],)), fn.body[-1]))
        with self.assertRaises(Unsupported):
            emit(replace(doc, program=replace(doc.program, functions=(bad,))))

    def test_comment_must_not_reinterpret_utf8_as_another_encoding(self):
        text = '# coding: latin-1\ndef 选(x): return x\n'
        with self.assertRaises(Unsupported):
            read(text, '原文')
        doc = read(text.replace('coding:', 'note:'), '原文')
        with self.assertRaises(Unsupported):
            emit(replace(doc, comments=(replace(doc.comments[0], body=' coding: latin-1'),)))

    def test_reject(self):
        for text in ['', 'import os', '@d\ndef f(x): return x', 'def convert(x): return x',
                     'def f(convert): return convert', 'def f(x,x): return x',
                     'def f(x=1): return x', 'def f(x:int): return x',
                     'def f(x): return x #尾', 'def f(x): return x\n#尾',
                     'def f(x):\n    if x.failed:\n        #内\n        return x\n    return x',
                     'def f(x,y):\n    if x.failed: return y\n    return x',
                     'def f(x):\n    side()\n    return x', 'def f(x):\n    x?\n    return x']:
            with self.subTest(text=text), self.assertRaises(Unsupported):
                read(text, '原文')
        for mode, statement in [('same', 'x ?'), ('convert', 'y?'), ('invalid', 'x?')]:
            with self.subTest(mode=mode), self.assertRaises(Unsupported):
                read(f'def f(x):\n    {statement}\n    return x', '原文', mode=mode)
