"""A double quote is the only escaped character in the factory dialect."""

import unittest

from amoeba_frontend import index_source, parse, read_fragment


class QuotedText(unittest.TestCase):
    def test_only_the_delimiter_doubles(self):
        for spelling, value in [('""', ''), ('""""', '"'), ('" "" "', ' " '), ('"A""B"', 'A"B'),
                                ('"他说：""你好"""', '他说："你好"'), (r'"C:\Users\a\n\t\\"', r'C:\Users\a\n\t\\'),
                                ('"末尾\\"', '末尾\\'), ('"a\\""b"', 'a\\"b'), ('"A\r\n  B"', 'A\r\n  B')]:
            with self.subTest(spelling=spelling):
                text = '// 🐾\r\n说明(){return ' + spelling + '}'
                program, errors = parse(text, '说明.al')
                self.assertFalse(errors)
                literal = program.functions[0].body[0].value
                self.assertEqual(literal.value, value)
                self.assertEqual(text[literal.span.start:literal.span.end], spelling)

    def test_index_and_fragment_skip_fake_boundaries(self):
        first = '说明(){return "} 假() { // ""引号"" && >=\n未完 {"}'
        text = first + ' 真(){return 1}'
        starts, _, errors = index_source(text, 'm')
        self.assertFalse(errors)
        self.assertEqual(starts, {'说明': [0], '真': [len(first) + 1]})
        self.assertEqual(read_fragment(text, 'm').next_pos, len(first))
        self.assertEqual([f.name for f in parse(text, 'm')[0].functions], ['说明', '真'])

    def test_quoted_import_uses_the_same_delimiter(self):
        text = r'from "./a ""B""\n &&.al" import 取值'
        for result in (parse(text, 'm')[0].imports, index_source(text, 'm')[1]):
            path, = result
            self.assertEqual(path.path, r'./a "B"\n &&.al')
            self.assertEqual(text[path.name.span.start:path.name.span.end], '取值')

    def test_bad_quote_is_not_a_separator_or_an_escape(self):
        for bad in ('"', '"""', '"未闭合""', '"甲" "乙"', r'"甲\"乙"'):
            text = '文(){return ' + bad + '}'
            with self.subTest(bad=bad):
                self.assertTrue(parse(text, 'm')[1])
        for bad in ('"', '"""', '"未闭合""'):
            self.assertTrue(index_source('文(){return ' + bad + '} 后(){return 1}', 'm')[2])
