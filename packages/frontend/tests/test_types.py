import unittest

from amoeba_frontend import index_source, parse, read_fragment, read_header
from amoeba_sdk import RecordType, Span, TypeAlias, TypeRef


class TypeSyntaxTests(unittest.TestCase):
    def test_function_annotations_and_boolean_operators(self):
        text = 'f(x: 包.自然数, y): 自然数 { return x >= 1 && y || false }'
        program, errors = parse(text, '类型.al')
        self.assertEqual(errors, ())
        function, = program.functions
        self.assertEqual(function.param_types, (TypeRef(Span('类型.al', 5, 10), '包.自然数'), None))
        pos = text.rindex('自然数')
        self.assertEqual(function.result_type, TypeRef(Span('类型.al', pos, pos + 3), '自然数'))
        self.assertEqual(function.body[0].value.operator, 'or')

    def test_alias_record_parentheses_and_type_operator_precedence(self):
        text = '订单 := {金额: 自然数, 会员: 布尔}\n交付 := (订单 || {取货码: 文本}) && {金额: 自然数}'
        program, errors = parse(text, '类型.al')
        self.assertEqual(errors, ())
        first, second = program.type_aliases
        self.assertIsInstance(first, TypeAlias)
        self.assertIsInstance(first.value, RecordType)
        self.assertEqual(first.value.fields[0][0].name, '金额')
        self.assertEqual(second.value.operator, '∩')
        self.assertEqual(second.value.left.operator, '∪')
        self.assertEqual(index_source(text, '类型.al')[0], {'订单': [0], '交付': [text.index('交付')]})

    def test_header_does_not_parse_body_and_retains_annotations(self):
        text = 'f(x: {金额: 自然数}): 自然数 { § }'
        header = read_header(text, '类型.al')
        self.assertEqual(header.diagnostics, ())
        self.assertEqual(header.next_pos, text.index('{', text.index(': 自然数')) + 1)
        self.assertEqual(header.function.body, ())
        self.assertIsInstance(header.function.param_types[0], RecordType)
        self.assertEqual(header.function.result_type.name, '自然数')

    def test_duplicate_record_type_fields_are_rejected(self):
        text = 'f(x: {值: 自然数, 值: 布尔}) {}'
        _, errors = parse(text, '类型.al')
        self.assertEqual([(error.code, error.span.start) for error in errors],
                         [('duplicate_field', text.rindex('值'))])

    def test_unannotated_parameter_types_are_empty(self):
        function, = parse('f(a,b){}', '类型.al')[0].functions
        self.assertEqual(function.param_types, ())

    def test_multiple_definitions_and_multiline_alias(self):
        text = '// 前置说明\nT := A ∪ B // 注释\n ∩ C U := {id: T} f(x: U): (A ∪ {k: T}) { § }'
        alias = read_fragment(text, 'm')
        self.assertEqual(alias.next_pos, text.index(' U :='))
        self.assertEqual((alias.type_alias.value.operator, alias.type_alias.value.right.operator), ('∪', '∩'))
        starts, _, errors = index_source(text, 'm')
        self.assertFalse(errors)
        self.assertEqual(list(starts), ['T', 'U', 'f'])
        header = read_header(text, 'm', starts['f'][0])
        self.assertEqual(header.function.result_type.operator, '∪')
        self.assertEqual(header.next_pos, text.index(' §'))
        self.assertTrue(read_fragment(text, 'm', starts['f'][0]).diagnostics)

    def test_type_and_value_syntax_cannot_be_mixed(self):
        for bad in ['T := {k: A, k: B}', 'T := {k: A, v=true}', 'T := A ∨ B', 'T := A ∧ B',
                    'f(){return x ∩ y}', 'effect 发(x: 布尔)', 'T := f()']:
            with self.subTest(bad=bad):
                prefix = '其他(){return 1}\n'
                _, errors = parse(prefix + bad, '类型.al')
                self.assertTrue(errors)
                self.assertGreaterEqual(errors[0].span.start, len(prefix))


if __name__ == '__main__':
    unittest.main()
