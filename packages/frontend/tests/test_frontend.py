from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from amoeba_frontend import index_source, parse, read_fragment
from amoeba_sdk import (
    Assign, Binary, Call, Clone, Diagnostic, Field, For, Function, If, Import, Literal,
    Name, Not, Program, Readonly, Record, Return, Sequence, Span, While,
)


ORDERS = Path(__file__).resolve().parents[3] / 'examples/retry/cases/orders.al'


class FragmentTests(unittest.TestCase):
    def test_effect_header_is_a_complete_fragment_with_param_origins(self):
        text = ' // 外部\neffect 查询(月份, 页) // stop\n旁支(){§}'
        fragment = read_fragment(text, '服务.al')
        self.assertFalse(fragment.diagnostics)
        self.assertEqual(fragment.next_pos, text.index(')') + 1)
        self.assertEqual(fragment.effect.name, '查询')
        self.assertEqual([text[p.span.start:p.span.end] for p in fragment.effect.params], ['月份', '页'])
        starts, _, errors = index_source(text, '服务.al')
        self.assertFalse(errors)
        self.assertEqual(starts['查询'], [text.index('effect')])
        program, errors = parse('effect(effect){return effect} effect 取数()', '服务.al')
        self.assertFalse(errors)
        self.assertEqual(program.functions[0].name, 'effect')
        self.assertEqual(program.effects[0].params, ())

    def test_duplicate_effect_parameter_is_a_diagnostic(self):
        text = 'effect 查询(月份, 月份)'
        for diagnostics in (parse(text, '服务.al')[1], index_source(text, '服务.al')[2]):
            self.assertEqual([(d.code, d.span.start) for d in diagnostics],
                             [('duplicate_parameter', text.rindex('月份'))])

    def test_stops_before_later_invalid_symbol(self):
        first = '首段() { // }\n   while true { }\n}'
        text = first + '\n后段() { § }'
        result = read_fragment(text, '两段.al')
        self.assertIs(result.text, text)
        self.assertEqual(result.diagnostics, ())
        self.assertEqual(result.next_pos, 31)
        self.assertEqual(result.function.span, Span('两段.al', 0, 31))
        self.assertIs(result.function.body[0].condition.value, True)

        later = read_fragment(text, '两段.al', result.next_pos)
        self.assertIsNone(later.function)
        error, = later.diagnostics
        self.assertIsInstance(error, Diagnostic)
        self.assertEqual(error.span, Span('两段.al', 39, 40))
        self.assertEqual(later.next_pos, len(text))

    def test_import_stops_at_name_before_comment_and_invalid_fragment(self):
        prefix = '先(){} // 🐙\r\n  '
        line = 'from "../订 单/查-询.v1.al" import 取订单'
        text = prefix + line + ' // }\r\n§'
        start, end = len(prefix), len(prefix + line)
        result = read_fragment(text, '报表.al', len('先(){}'))
        self.assertIs(result.text, text)
        self.assertEqual(result.diagnostics, ())
        self.assertIsNone(result.function)
        self.assertEqual(result.import_, Import(
            Span('报表.al', start, end), '../订 单/查-询.v1.al',
            Name(Span('报表.al', end - 3, end), '取订单'),
        ))
        self.assertEqual(result.next_pos, end)
        later = read_fragment(text, '报表.al', end)
        error, = later.diagnostics
        self.assertEqual(error.span, Span('报表.al', len(text) - 1, len(text)))

    def test_nested_function_and_record_stop_at_outer_brace(self):
        first = '装配(){查询(月份){return 月份}return { 查询, 状态 }}'
        text = first + '\nimport ./订单.al as 订单\n§'
        result = read_fragment(text, '报表.al')
        self.assertEqual(result.diagnostics, ())
        self.assertEqual(result.next_pos, len(first))
        query, ret = result.function.body
        self.assertIsInstance(query, Function)
        self.assertEqual(query.name, '查询')
        self.assertEqual(query.span, Span('报表.al', 5, 22))
        self.assertEqual(query.params, (Name(Span('报表.al', 8, 10), '月份'),))
        self.assertEqual(query.body[0].value, Name(Span('报表.al', 19, 21), '月份'))
        operation = Name(Span('报表.al', 31, 33), '查询')
        state = Name(Span('报表.al', 35, 37), '状态')
        self.assertEqual(ret.value, Record(Span('报表.al', 29, 39), (
            (operation, operation), (state, state),
        )))
        later = read_fragment(text, '报表.al', result.next_pos)
        self.assertEqual(later.import_.name.name, '订单')
        self.assertEqual(later.next_pos, len(text) - 2)

    def test_recovery_skips_nested_block_and_commented_braces(self):
        bad = '// 🐙\r\n坏() { while true { return ) // } }\r\n } }'
        text = bad + '好(){return false}'
        result = read_fragment(text, '坏.al')
        self.assertIsNone(result.function)
        self.assertEqual(result.next_pos, len(bad))
        program, diagnostics = parse(text, '坏.al')
        error, = diagnostics
        pos = bad.index(') //')
        self.assertEqual(error.span, Span('坏.al', pos, pos + 1))
        good, = program.functions
        self.assertEqual(good.span, Span('坏.al', len(bad), len(text)))
        self.assertIs(good.body[0].value.value, False)

    def test_positional_argument_span_and_recovery(self):
        for call, offending in (
            ('查(月份)', '月份'),
            ('查(起点, 终点)', '起点'),
            ('查(1, 次数=2)', '1'),
            ('客户端.查(月份=值, // }\n (次数 + 1))', '(次数 + 1)'),
            ('查(月份=取值(false))', 'false'),
        ):
            with self.subTest(call=call):
                prefix = '先(){} // 🐙\r\n坏(){return '
                bad = prefix + call + '}'
                text = bad + '好(){return 查()}'
                program, diagnostics = parse(text, '坏.al')
                error, = diagnostics
                self.assertEqual(error.code, 'named_argument_required')
                self.assertIn('key=value', error.message)
                pos = bad.index(offending)
                self.assertEqual(error.span, Span('坏.al', pos, pos + len(offending)))
                first, good = program.functions
                self.assertEqual(first.name, '先')
                self.assertEqual(good.span, Span('坏.al', len(bad), len(text)))

    def test_incomplete_definition_stops_at_eof(self):
        text = 'f() { while true {} // }'
        result = read_fragment(text, 'a.al')
        self.assertIsNone(result.function)
        error, = result.diagnostics
        self.assertEqual(error.span, Span('a.al', len(text), len(text)))
        self.assertEqual(result.next_pos, len(text))

    def test_empty_or_trivia_only(self):
        for text in ('', '\n // } §'):
            self.assertEqual(parse(text, 'a.al'), (Program(()), ()))
            result = read_fragment(text, 'a.al')
            self.assertEqual(result.next_pos, len(text))
            self.assertEqual(result.diagnostics, ())
            self.assertIsNone(result.function)
        for start in (-1, 1):
            with self.assertRaises(ValueError):
                read_fragment('', 'a.al', start)

    @unittest.skipUnless(sys.get_int_max_str_digits(), 'host digit limit disabled')
    def test_oversized_integer_is_a_diagnostic(self):
        digits = '9' * (sys.get_int_max_str_digits() + 1)
        program, diagnostics = parse('f(){return ' + digits + '}g(){}', 'a.al')
        error, = diagnostics
        self.assertEqual(error.span, Span('a.al', 11, 11 + len(digits)))
        self.assertEqual(program.functions[0].name, 'g')


class IndexSourceTests(unittest.TestCase):
    def test_skips_bodies_and_keeps_absolute_starts_in_source_order(self):
        text = ('// 🐙 伪造() {\r\n  月报(){§ // }\r\n}日报(){return {值={}}}'
                'class // {\n 报表(月份){字段={} 方法(){内部(){} return {字段}}}'
                '日报(日期){} // }')
        source = '报表.al'
        with patch('amoeba_frontend._Build', side_effect=AssertionError('built a body')):
            starts, imports, diagnostics = index_source(text, source)
        self.assertEqual(diagnostics, ())
        self.assertEqual(imports, ())
        self.assertEqual(starts, {
            '月报': [text.index('月报')],
            '日报': [text.index('日报'), text.rindex('日报')],
            '报表': [text.index('class')],
        })
        bad = read_fragment(text, source, starts['月报'][0])
        error, = bad.diagnostics
        self.assertEqual(error.span, Span(source, text.index('§'), text.index('§') + 1))
        for name in ('日报', '报表'):
            for pos in starts[name]:
                self.assertEqual(read_fragment(text, source, pos).function.name, name)

    def test_only_top_level_imports_use_line_syntax(self):
        text = ('from "../{订 单/a.b.al" import 查 // }\r\n'
                'from // }\n(as){\nimport ./忽略.al as X\n}import(){}\n'
                'import ./查}.v1.al as 查询\n日报(){}')
        starts, imports, diagnostics = index_source(text, '报表.al')
        self.assertEqual(diagnostics, ())
        self.assertEqual(starts, {
            'from': [text.index('from //')], 'import': [text.index('import()')],
            '日报': [text.index('日报')],
        })
        self.assertEqual(imports, (
            read_fragment(text, '报表.al').import_,
            read_fragment(text, '报表.al', text.index('import ./查')).import_,
        ))

    def test_ambiguous_boundaries_headers_and_imports_are_errors(self):
        for suffix in ('§', '}', 'class (){}', '丢失(,){§}', '缺少块()',
                       '月报(){return {} // }', 'from ./a.al import', 'import ./b.al as b§'):
            with self.subTest(suffix=suffix):
                prefix = '// 🐙\n日报(){} '
                text = prefix + suffix
                _, _, diagnostics = index_source(text, '报表.al')
                self.assertEqual(diagnostics, read_fragment(text, '报表.al', len(prefix)).diagnostics)
                error, = diagnostics
                self.assertEqual(error.code, 'syntax_error')


class ProgramTests(unittest.TestCase):
    def test_class_is_one_fragment_and_preserves_field_origins(self):
        text = 'class 计数器(初值){次数=初值 增加(数量){this.次数=this.次数+数量 return this.次数}}'
        first = read_fragment(text + '下一段(){§}', '类.al')
        self.assertEqual(first.diagnostics, ())
        self.assertEqual(first.next_pos, len(text))
        self.assertEqual(first.function.name, '计数器')
        self.assertEqual(first.function.span, Span('类.al', 0, len(text)))
        self.assertEqual(first.function.params[0].name, '初值')

    def test_class_receiver_cannot_be_replaced_by_a_parameter_or_assignment(self):
        for text in ('class C(this){}', 'class C(){f(this){return this}}',
                     'class C(){f(){this=0 return this}}',
                     'class C(){f(){readonly this=0 return this}}'):
            with self.subTest(text=text):
                error, = parse(text, 'class.al')[1]
                self.assertEqual(text[error.span.start:error.span.end], 'this')

    def test_readonly_and_clone_are_statements_with_source_positions(self):
        text = 'f(){readonly a={金额=1} clone b=a readonly b return b}'
        program, errors = parse(text, 'example.al')
        self.assertEqual(errors, ())
        first, second, third, _ = program.functions[0].body
        self.assertIsInstance(first, Readonly)
        self.assertIsInstance(first.initializer, Record)
        self.assertIsInstance(second, Clone)
        self.assertEqual((second.target.name, second.value.name), ('b', 'a'))
        self.assertIsInstance(third, Readonly)
        self.assertIsNone(third.initializer)
        self.assertEqual([text[s.span.start:s.span.end] for s in (first, second, third)],
                         ['readonly a={金额=1}', 'clone b=a', 'readonly b'])
        for bad in ('readonly', 'clone b', 'clone b =', 'readonly a ='):
            self.assertEqual(parse('f(){' + bad + '}', 'bad.al')[1][0].code, 'syntax_error')
    def test_relative_imports_preserve_spelling_and_leave_resolution_to_host(self):
        text = '''from ./a/b.al import c
from "./a b/c.al" import d
import ./a/b.al as b
报表(){return b.c()}
import ../中-文/a.b/c as B
import "./a.b/c.al" as order_source// }
'''
        program, diagnostics = parse(text, '报表.al')
        self.assertEqual(diagnostics, ())
        self.assertIsNone(program.root)
        self.assertEqual([(i.path, i.name.name, i.qualified, i.target) for i in program.imports], [
            ('./a/b.al', 'c', False, None), ('./a b/c.al', 'd', False, None),
            ('./a/b.al', 'b', True, None), ('../中-文/a.b/c', 'B', True, None),
            ('./a.b/c.al', 'order_source', True, None),
        ])
        for item in program.imports:
            self.assertEqual(text[item.name.span.start:item.name.span.end], item.name.name)
        fn, = program.functions
        self.assertEqual(fn.body[0].value.name, 'b.c')

    def test_bad_import_recovery_at_line_end(self):
        for line, offending in (
            ('from /a/b.al import c', '/a/b.al'),
            ('import "包/源.al" as B', '"包/源.al"'),
            ('from 包/源.al import c', '包/源.al'),
            ('import "../" as X', '"../"'),
            ('import ./a.al import b', 'import'),
            ('import ./a.al as 名§', '§'),
            ('import ./a.al as 名.字', '.'),
            ('from ./a.al import x.y', '.'),
            ('from ./a.al import', ''),
            ('import ./a.al', ''),
            ('import ./a.al as 1', '1'),
            ('from "./未结束 import c', '"'),
        ):
            with self.subTest(line=line):
                bad = '// 🐙\r\n' + line
                program, diagnostics = parse(bad + '\r\n好(){}', '报表.al')
                error, = diagnostics
                self.assertEqual(error.code, 'syntax_error')
                pos = bad.rindex(offending)
                self.assertEqual(error.span, Span('报表.al', pos, pos + len(offending)))
                self.assertEqual(program.imports, ())
                self.assertEqual([fn.name for fn in program.functions], ['好'])

    def test_import_words_still_work_as_identifiers(self):
        text = 'from // }\n(as){return import(as=as)}import(as){return as}'
        program, diagnostics = parse(text, 'demo.al')
        self.assertEqual(diagnostics, ())
        self.assertEqual([fn.name for fn in program.functions], ['from', 'import'])

    def test_orders(self):
        text = ORDERS.read_text(encoding='utf-8')
        source = str(ORDERS)
        program, diagnostics = parse(text, source)
        self.assertEqual(diagnostics, ())
        entry, query = program.functions
        self.assertEqual((entry.name, query.name), ('本月订单', '查询订单'))
        self.assertEqual(entry.params, (Name(Span(source, 5, 9), '当前月份'),))
        self.assertEqual(query.params, (
            Name(Span(source, 75, 77), '月份'), Name(Span(source, 79, 85), '超时最多重试'),
        ))
        ret, = entry.body
        self.assertIsInstance(ret, Return)
        self.assertEqual(ret.value, Call(Span(source, 43, 66), '查询订单', (
            Name(Span(source, 51, 55), '当前月份'), Literal(Span(source, 64, 65), 3),
        ), (
            Name(Span(source, 48, 50), '月份'), Name(Span(source, 57, 63), '超时最多重试'),
        )))
        remaining, initial, loop, final = query.body
        self.assertEqual(remaining, Assign(
            Span(source, 93, 106), Name(Span(source, 93, 97), '剩余次数'),
            Name(Span(source, 100, 106), '超时最多重试'),
        ))
        self.assertIsInstance(initial, Assign)
        self.assertIsInstance(initial.target, Name)
        self.assertEqual(initial.target.name, '结果')
        self.assertIsInstance(loop, While)
        condition = loop.condition
        self.assertEqual(condition.operator, 'and')
        self.assertIsInstance(condition.left, Field)
        self.assertEqual((condition.left.owner.name, condition.left.name), ('结果', '超时'))
        self.assertEqual(condition.right.operator, '>')
        self.assertEqual(condition.right.right.value, 0)
        decrement, again = loop.body
        self.assertEqual(decrement.target, Name(Span(source, 167, 171), '剩余次数'))
        self.assertEqual(decrement.value, Binary(
            Span(source, 174, 182), Name(Span(source, 174, 178), '剩余次数'), '-',
            Literal(Span(source, 181, 182), 1),
        ))
        for call, start in ((initial.value, 116), (again.value, 196)):
            self.assertEqual(call, Call(Span(source, start, start + 13), '客户端.查询', (
                Name(Span(source, start + 10, start + 12), '月份'),
            ), (Name(Span(source, start + 7, start + 9), '月份'),)))
        self.assertEqual(final.value.name, '结果')

    def test_empty_sequence_and_sequence_of_record_and_name(self):
        text = 'f(){空=[] return [{金额=99}, 订单]}'
        program, diagnostics = parse(text, 'demo.al')
        self.assertEqual(diagnostics, ())
        assign, ret = program.functions[0].body
        self.assertEqual(assign.value, Sequence(Span('demo.al', 6, 8), ()))
        record = Record(Span('demo.al', 17, 24), (
            (Name(Span('demo.al', 18, 20), '金额'), Literal(Span('demo.al', 21, 23), 99)),
        ))
        self.assertEqual(ret.value, Sequence(Span('demo.al', 16, 29), (
            record, Name(Span('demo.al', 26, 28), '订单'),
        )))

    def test_for_with_if_and_greater_equal(self):
        for op in ('≥', '>='):
            with self.subTest(op=op):
                text = 'f(){for 当前记录 in 记录序列 { if 当前记录.会员 ∨ 当前记录.金额 ' + op + ' 100 { return 0 } }}'
                program, diagnostics = parse(text, 'demo.al')
                self.assertEqual(diagnostics, ())
                loop, = program.functions[0].body
                self.assertIsInstance(loop, For)
                self.assertEqual(loop.span, Span('demo.al', 4, len(text) - 1))
                self.assertEqual(loop.item, Name(Span('demo.al', 8, 12), '当前记录'))
                self.assertEqual(loop.sequence, Name(Span('demo.al', 16, 20), '记录序列'))
                branch, = loop.body
                self.assertIsInstance(branch, If)
                self.assertEqual(branch.span, Span('demo.al', 23, len(text) - 3))
                self.assertEqual(branch.condition.operator, 'or')
                comparison = branch.condition.right
                self.assertEqual((comparison.left.name, comparison.operator, comparison.right.value),
                                 ('金额', '>=', 100))
                self.assertEqual(branch.body[0].value.value, 0)

    def test_nested_records_keep_duplicate_fields_in_source_order(self):
        text = 'f(){return {账单={ 金额=99, 会员=false }, 账单}}'
        program, diagnostics = parse(text, 'demo.al')
        self.assertEqual(diagnostics, ())
        bill = Record(Span('demo.al', 15, 34), (
            (Name(Span('demo.al', 17, 19), '金额'), Literal(Span('demo.al', 20, 22), 99)),
            (Name(Span('demo.al', 24, 26), '会员'), Literal(Span('demo.al', 27, 32), False)),
        ))
        duplicate = Name(Span('demo.al', 36, 38), '账单')
        self.assertEqual(program.functions[0].body[0].value, Record(Span('demo.al', 11, 39), (
            (Name(Span('demo.al', 12, 14), '账单'), bill), (duplicate, duplicate),
        )))

    def test_newline_separates_record_fields(self):
        text = '装配(){报表系统 = {\n 日报 // }\r\n 月报\n}}'
        program, diagnostics = parse(text, '报表.al')
        self.assertEqual(diagnostics, ())
        record = program.functions[0].body[0].value
        self.assertEqual([key.name for key, _ in record.fields], ['日报', '月报'])

    def test_field_update_and_dotted_call(self):
        text = 'f(){a.b.c = 120 return a.b.查询(月份=6)}'
        program, diagnostics = parse(text, 'demo.al')
        self.assertEqual(diagnostics, ())
        update, ret = program.functions[0].body
        owner = Field(Span('demo.al', 4, 7), Name(Span('demo.al', 4, 5), 'a'), 'b')
        self.assertEqual(update, Assign(
            Span('demo.al', 4, 15), Field(Span('demo.al', 4, 9), owner, 'c'),
            Literal(Span('demo.al', 12, 15), 120),
        ))
        self.assertEqual(ret.value, Call(Span('demo.al', 23, 35), 'a.b.查询', (
            Literal(Span('demo.al', 33, 34), 6),
        ), (Name(Span('demo.al', 30, 32), '月份'),)))

    def test_invalid_update_or_record_recovers_at_outer_brace(self):
        for statement in ('a().b = 1', '(a).b = 1', 'return {日报 月报}', 'return {金额=}'):
            with self.subTest(statement=statement):
                program, diagnostics = parse('坏(){' + statement + '}好(){}', 'demo.al')
                error, = diagnostics
                self.assertEqual(error.code, 'syntax_error')
                self.assertEqual([fn.name for fn in program.functions], ['好'])

    def test_duplicate_keys_reach_the_binder_in_source_order(self):
        text = 'f(){return g(x=1, x=2)}'
        program, diagnostics = parse(text, 'demo.al')
        self.assertEqual(diagnostics, ())
        call = program.functions[0].body[0].value
        self.assertEqual(call.keys, (
            Name(Span('demo.al', 13, 14), 'x'), Name(Span('demo.al', 18, 19), 'x'),
        ))
        self.assertEqual([arg.value for arg in call.args], [1, 2])

    def test_logical_symbols_and_precedence(self):
        for expr in ('a ∨ b ∧ ¬c + 1 > 0', 'a || b && !c + 1 > 0'):
            with self.subTest(expr=expr):
                text = 'f(){return ' + expr + '}'
                program, diagnostics = parse(text, 'demo.al')
                self.assertEqual(diagnostics, ())
                root = program.functions[0].body[0].value
                self.assertEqual((root.operator, root.left.name), ('or', 'a'))
                self.assertEqual((root.right.operator, root.right.left.name), ('and', 'b'))
                comparison = root.right.right
                self.assertEqual(comparison.operator, '>')
                self.assertEqual(comparison.left.operator, '+')
                pos = text.index('c')
                self.assertEqual(comparison.left.left, Not(
                    Span('demo.al', pos - 1, pos + 1), Name(Span('demo.al', pos, pos + 1), 'c'),
                ))

    def test_unsupported_syntax(self):
        for statement in (
            'return [1 2]', 'if true {} else {}',
            'x -= 1', 'x += 1', 'x *= 1', 'x /= 1',
            'return a and b', 'return a or b', 'return not a',
            'return a & b', 'return a | b',
        ):
            with self.subTest(statement=statement):
                program, diagnostics = parse('f(){' + statement + '}', 'demo.al')
                self.assertEqual(program.functions, ())
                error, = diagnostics
                self.assertEqual(error.code, 'syntax_error')

    def test_nested_expressions_and_name_boundaries(self):
        text = 'run_2(true值) { return (api . 查(z // }\n = true值, a=f())).ok && 3 - (2 + -1) > 0 }'
        program, diagnostics = parse(text, 'demo.al')
        self.assertEqual(diagnostics, ())
        fn, = program.functions
        self.assertEqual(fn.name, 'run_2')
        expr = fn.body[0].value
        self.assertEqual(expr.operator, 'and')
        self.assertEqual(expr.left.name, 'ok')
        call = expr.left.owner
        self.assertEqual(call.name, 'api.查')
        self.assertEqual([k.name for k in call.keys], ['z', 'a'])
        self.assertEqual(call.args[0].name, 'true值')
        self.assertEqual(call.args[1].args, ())
        self.assertEqual(call.args[1].keys, ())
        self.assertEqual(expr.right.operator, '>')
        diff = expr.right.left
        self.assertEqual(diff.operator, '-')
        self.assertEqual(diff.right.operator, '+')
        self.assertEqual(diff.right.right.value, -1)
