import unittest
from dataclasses import replace

from amoeba_frontend import parse
from amoeba_sdk import Call, Span, Unsupported, format_source, same_structure
from personal_c import emit, read, read_personal


class CTest(unittest.TestCase):
    def test_personal_layout(self):
        def layout(raw, source):
            doc = read_personal(raw, source, factory=parse)
            return doc.program, doc.layout, ()

        text = '// 🧭 选谁？\nResult 选(Result 结果, Result 备用) {\n  // 结果?\n  结果?;\n  return 备用;\n}\n'
        nested = 'Result f(Result x){\r\n if (x.failed) {\r\nreturn  x;\r\n }\r\n return x; }'
        for raw, expected in ((text, text.replace('\n  ', '\n    ')),
                              (nested, 'Result f(Result x){\r\n    if (x.failed) {\r\n        return  x;\r\n    }\r\n    return x; }')):
            doc = read_personal(raw, 's', factory=parse)
            formatted = format_source(raw, 's', layout, dict(doc.spellings), indent=doc.indent)
            self.assertEqual(formatted, expected)
            self.assertEqual(format_source(formatted, 's', layout, {}, indent=doc.indent), formatted)

    def test_personal_error_spans(self):
        for statement, bad in (('未知?; return x;', '未知'), ('return 未知;', '未知'), ('@;', '@')):
            text = '// 🧭\r\nResult f(Result x){\r\n  ' + statement + '\r\n}'
            with self.subTest(statement=statement), self.assertRaises(Unsupported) as caught:
                read_personal(text, 's', factory=parse)
            start = text.index(bad)
            self.assertEqual(caught.exception.span, Span('s', start, start + len(bad)))

    def test_roundtrip(self):
        for mode in ('same', 'convert'):
            text = ('// 检查\r\nResult 检查(Result 结果, Result b) {\r\n'
                    ' //前\r\n // 后\r\n 结果?;\r\n //尾\r\n return b; }\r\n'
                    'Result g(Result x){return x;}')
            doc = read(text, 's', mode=mode, factory=parse)
            f, g = doc.program.functions
            guard, ret = f.body
            self.assertEqual([c.before for c in doc.comments], [f.span, guard.span, guard.span, ret.span])
            self.assertEqual([c.body for c in doc.comments], [' 检查', '前', ' 后', '尾'])
            self.assertEqual(text[guard.span.start:guard.span.end], '结果?;')
            self.assertEqual(text[g.span.start:g.span.end], 'Result g(Result x){return x;}')
            self.assertEqual(isinstance(guard.body[0].value, Call), mode == 'convert')
            plain = emit(doc)
            self.assertNotIn('\n', plain.replace('\r\n', ''))
            restored = read(plain, 's', factory=parse)
            self.assertTrue(same_structure(doc.program, restored.program))
            self.assertEqual(emit(restored, mode=mode), emit(doc, mode=mode))
            with self.assertRaises(Unsupported):
                emit(doc, mode='same' if mode == 'convert' else 'convert')
            with self.assertRaises(Unsupported):
                emit(replace(doc, program=replace(doc.program, root='g')))

    def test_invalid(self):
        with self.assertRaisesRegex(TypeError, 'factory'):
            read('', 's')
        for text in ('', 'Result f(){return x;}', 'Result f(Result x,Result x){return x;}',
                     'Result convert(Result x){return x;}', 'Result f(Result switch){return switch;}',
                     '#define x y', 'Result f(Result x){return x;} //尾',
                     '//拼接\\\nResult f(Result x){return x;}', 'Result f(Result x){x?; return x;}'):
            with self.subTest(text=text), self.assertRaises(Unsupported):
                read(text, 's', factory=parse)
        for stmt in ('if (x.failed) {return y;}', 'if (x.failed) {return convert(y);}',
                     'if (x.failed) {\n //嵌套\nreturn x;}', 'z?;', 'x++;', 'return x;',
                     'if (x.failed){x?;}', 'return x', '}', 'if (x.failed){'):
            with self.subTest(stmt=stmt), self.assertRaises(Unsupported):
                read('Result f(Result x,Result y){' + stmt + ' return y;}', 's', mode='same', factory=parse)
