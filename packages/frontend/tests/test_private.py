import unittest

from amoeba_frontend import index_source, parse, read_fragment, read_header, read_layout
from amoeba_sdk import Assign, Function, Name, Record, Span


class PrivateTests(unittest.TestCase):
    def test_private_file_declarations_keep_flags_spans_and_index_starts(self):
        text = ('private run(){return 1}\n'
                'private count = 1\n'
                'private Result := Number\n'
                'private effect send(value)')
        program, errors = parse(text, 'private.al')
        self.assertEqual(errors, ())
        self.assertEqual([item.private for item in program.functions], [True])
        self.assertEqual([item.private for item in program.variables], [True])
        self.assertEqual([item.private for item in program.type_aliases], [True])
        self.assertEqual([item.private for item in program.effects], [True])
        for item, spelling in zip(
                (*program.functions, *program.variables, *program.type_aliases, *program.effects),
                ('private run(){return 1}', 'private count = 1',
                 'private Result := Number', 'private effect send(value)'), strict=True):
            self.assertEqual(text[item.span.start:item.span.end], spelling)
        starts, _, diagnostics = index_source(text, 'private.al')
        self.assertEqual(diagnostics, ())
        self.assertEqual(starts, {
            'run': [0], 'count': [text.index('private count')],
            'Result': [text.index('private Result')],
            'send': [text.index('private effect')],
        })
        indexed_variables = []
        index_source(text, 'private.al', variables=indexed_variables)
        self.assertEqual(indexed_variables, list(program.variables))

    def test_private_class_and_members_preserve_member_origins(self):
        text = ('private // class note\nclass Counter(start){private // field note\ncount=start\n'
                'private step(){return this.count} show(){return this.count}}')
        program, errors = parse(text, 'class.al')
        self.assertEqual(errors, ())
        constructor, = program.functions
        self.assertTrue(constructor.private)
        assignment = constructor.body[0]
        self.assertIsInstance(assignment, Assign)
        record = assignment.value
        self.assertIsInstance(record, Record)
        self.assertEqual(record.private_members, frozenset({'count', 'step'}))
        field_key, method_key, public_key = (entry[0] for entry in record.fields)
        self.assertEqual(text[field_key.span.start:field_key.span.end], 'count')
        self.assertEqual(text[method_key.span.start:method_key.span.end], 'step')
        self.assertEqual(text[public_key.span.start:public_key.span.end], 'show')
        self.assertEqual([item.name for item in constructor.body if isinstance(item, Function)],
                         ['step', 'show'])
        self.assertFalse(constructor.body[1].private)

    def test_private_prefix_flows_through_fragment_header_and_layout(self):
        text = '// comment\nprivate amount = 3\nprivate f(){return amount}'
        start = text.index('private amount')
        for fragment in (read_fragment(text, 'a.al', start), read_header(text, 'a.al', start)):
            self.assertEqual(fragment.diagnostics, ())
            self.assertTrue(fragment.variable.private)
            self.assertEqual(text[fragment.variable.span.start:fragment.variable.span.end],
                             'private amount = 3')
            self.assertEqual(fragment.next_pos, text.index('\nprivate f'))
        program, tokens, diagnostics = read_layout(text, 'a.al')
        self.assertEqual(diagnostics, ())
        self.assertEqual([variable.private for variable in program.variables], [True])
        self.assertTrue(any(text[token.span.start:token.span.end] == '// comment'
                            for token in tokens))
        class_header = read_header('private class C(){private field=1}', 'a.al')
        self.assertEqual(class_header.diagnostics, ())
        self.assertTrue(class_header.function.private)
        self.assertEqual(class_header.function.body, ())

    def test_private_does_not_split_a_name_or_consume_previous_expression(self):
        text = 'private_field=1\nprivateFoo(private){a=private b=1 return a+b}\nprivate // header\n计数=2'
        program, errors = parse(text, 'separate.al')
        self.assertFalse(errors)
        self.assertEqual([(v.name, v.private) for v in program.variables], [('private_field', False), ('计数', True)])
        self.assertEqual(program.functions[0].name, 'privateFoo')
        self.assertFalse(program.functions[0].private)

    def test_modifier_cannot_hide_invalid_declarations(self):
        for text, code in [('private class C(this){}', 'reserved_receiver'),
                           ('private class C(){private f(this){return this}}', 'reserved_receiver'),
                           ('private effect f(x,x)', 'duplicate_parameter'),
                           ('private effect f(x: 自然数)', 'syntax_error'),
                           ('class C(){private private x=1}', 'syntax_error'),
                           ('private import ./a.al as a', 'syntax_error')]:
            with self.subTest(text=text):
                self.assertEqual(parse(text, 'bad.al')[1][0].code, code)

    def test_private_remains_an_identifier_when_not_a_modifier(self):
        program, errors = parse('private = 1\nprivate(){return private}', 'a.al')
        self.assertEqual(errors, ())
        variable, = program.variables
        function, = program.functions
        self.assertEqual((variable.name, variable.private), ('private', False))
        self.assertEqual((function.name, function.private), ('private', False))
        self.assertEqual(function.body[0].value, Name(Span('a.al', 29, 36), 'private'))


if __name__ == '__main__':
    unittest.main()
