import unittest

from amoeba_frontend import index_source, parse, read_fragment, read_header, read_layout
from amoeba_sdk import Binary, Field, Literal, Name, Span, Variable


class VariableTests(unittest.TestCase):
    def test_parse_variables_and_keep_full_declaration_and_expression_spans(self):
        text = '// 全局設定\n次数 = 1 +\n  配置.默认次数\n下一项 = 次数'
        program, errors = parse(text, '变量.al')
        self.assertEqual(errors, ())
        first, second = program.variables
        self.assertEqual(first, Variable(
            Span('变量.al', text.index('次数'), text.index('\n下一项')),
            '次数',
            Binary(Span('变量.al', text.index('1 +'), text.index('配置.默认次数') + len('配置.默认次数')),
                   Literal(Span('变量.al', text.index('1'), text.index('1') + 1), 1), '+',
                   Field(Span('变量.al', text.index('配置.默认次数'), text.index('配置.默认次数') + len('配置.默认次数')),
                         Name(Span('变量.al', text.index('配置'), text.index('配置') + 2), '配置'), '默认次数')),
        ))
        self.assertEqual((second.name, text[second.span.start:second.span.end]),
                         ('下一项', '下一项 = 次数'))
        self.assertEqual(second.value, Name(Span('变量.al', text.rindex('次数'), len(text)), '次数'))

    def test_fragment_and_header_expose_variable_without_consuming_neighbor(self):
        text = '// 注释\n配置 = [1,\n 2] // 后注释\n使用(输入){return 输入}'
        pos = text.index('配置')
        for fragment in (read_fragment(text, '模块.al', pos), read_header(text, '模块.al', pos)):
            self.assertEqual(fragment.diagnostics, ())
            self.assertEqual(fragment.variable.name, '配置')
            self.assertEqual(text[fragment.variable.span.start:fragment.variable.span.end], '配置 = [1,\n 2]')
            self.assertEqual(fragment.next_pos, text.index(' // 后注释'))

    def test_index_source_extends_optional_list_and_keeps_three_return_values(self):
        text = '次数 = 0\n下一步 = 次数 + 1\n运行(){ § }'
        variables = [Variable(Span('old', 0, 1), 'old', Literal(Span('old', 0, 1), 0))]
        starts, imports, errors = index_source(text, '索引.al', variables=variables)
        self.assertEqual(len((starts, imports, errors)), 3)
        self.assertEqual(starts, {'次数': [0], '下一步': [text.index('下一步')], '运行': [text.index('运行')]})
        self.assertEqual(imports, ())
        self.assertEqual(errors, ())
        self.assertEqual([item.name for item in variables], ['old', '次数', '下一步'])
        self.assertEqual(variables[1].value, Literal(Span('索引.al', text.index('0'), text.index('0') + 1), 0))

    def test_layout_program_contains_variables_and_comment_protection(self):
        text = '// setting\n次数 = 0\n读取(){return 次数}'
        program, tokens, errors = read_layout(text, 'layout.al')
        self.assertEqual(errors, ())
        self.assertEqual([v.name for v in program.variables], ['次数'])
        self.assertTrue(any(text[t.span.start:t.span.end] == '// setting' for t in tokens))

    def test_too_long_initial_value_is_a_diagnostic_even_in_the_index(self):
        import sys
        limit = sys.get_int_max_str_digits()
        if limit:
            text = '次数=' + '1' * (limit + 1)
            for read in (index_source, parse):
                error, = read(text, 'bad.al')[-1]
                self.assertEqual((error.code, error.span.start), ('integer_too_long', 3))

    def test_only_simple_top_level_names_are_variable_targets(self):
        for text in ('对象.字段 = 1', '(对象) = 1'):
            with self.subTest(text=text):
                _, errors = parse(text, 'bad.al')
                self.assertTrue(errors)
                self.assertEqual(errors[0].code, 'syntax_error')


if __name__ == '__main__':
    unittest.main()
