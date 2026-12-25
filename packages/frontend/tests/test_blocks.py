import unittest
from dataclasses import replace

from amoeba_frontend import parse, read_derived, read_fragment
from amoeba_frontend.blocks import as_functions
from amoeba_frontend.scoped import language
from amoeba_sdk import (
    Assign,
    Call,
    Diagnostic,
    Function,
    Name,
    Not,
    Record,
    Return,
    Span,
)
from amoeba_sdk.reading import Selection, read_scoped


class BlockTests(unittest.TestCase):
    def test_statements_and_source_ranges(self):
        first = '结果=包装(预算=取()) // } {\n{ 客户端.查询(月份=当前月份) }'
        second = 'return 调用() { x=1 y={a=x,b="}"} f(k=y) }'
        text = f'前文 例(){{ {first} {second} }}§'
        item = read_derived(text, '原', 3, blocks=True)
        self.assertEqual(item.diagnostics, ())
        self.assertEqual(item.next_pos, len(text) - 1)
        for use, stmt, spelling, kind in zip(item.blocks, item.function.body,
                                             (first, second), (Assign, Return), strict=True):
            self.assertIs(use.statement, stmt)
            self.assertIsInstance(stmt, kind)
            self.assertIsInstance(stmt.value, Call)
            start = text.index(spelling)
            end = start + len(spelling)
            self.assertEqual(stmt.span, Span('原', start, end))
            self.assertEqual(use.span, Span('原', text.index('{ ', start), end))
            expected = '包装(预算=取())' if kind is Assign else '调用()'
            self.assertEqual(text[stmt.value.span.start:stmt.value.span.end], expected)
        a, b = item.blocks
        self.assertEqual(a.body, ())
        self.assertEqual(a.result.name, '客户端.查询')
        self.assertEqual([step.target.name for step in b.body], ['x', 'y'])
        self.assertIsInstance(b.body[1].value, Record)
        self.assertEqual(b.result.args[0].name, 'y')

    def test_opt_in_and_recovery(self):
        text = 'a(){return f(){1}}b(){return g(){2}}'
        self.assertEqual(len(parse(text, '原')[1]), 2)
        for read in (read_fragment, read_derived):
            item = read(text, '原')
            self.assertTrue(item.diagnostics)
            self.assertEqual(item.blocks, ())
            self.assertEqual(read_derived(text, '原', item.next_pos, blocks=True).blocks[0].result.value, 2)
        with self.assertRaises(TypeError):
            read_derived(text, '原', blocks=1)

    def test_control_flow_and_record(self):
        text = 'a(){if f() {} while g() {} for i in h() {return k(){ {a="{"} }} }'
        item = read_derived(text, '原', blocks=True)
        self.assertEqual(item.diagnostics, ())
        use, = item.blocks
        self.assertIs(use.statement, item.function.body[2].body[0])
        self.assertIsInstance(use.result, Record)

    def test_record_result_after_a_call_assignment_is_not_a_nested_block(self):
        for record in ('{a=x,b=0}', '{a=x}', '{x}', '{}'):
            text = '主(){return 用(){x=取() ' + record + '}}'
            item = read_derived(text, '原', blocks=True)
            self.assertFalse(item.diagnostics, item.diagnostics)
            use, = item.blocks
            self.assertEqual(use.body[0].value.name, '取')
            self.assertIsInstance(use.result, Record)
            self.assertEqual(text[use.result.span.start:use.result.span.end], record)

    def test_invalid_blocks(self):
        for expr in ('f(){}', 'f(){x=1}', 'f(){return x}', 'x{1}', '1+f(){x}',
                     'f(1){x}', 'f(){g(1)}', 'f(){g(){x}}', 'f(){x=g(){取()}}', 'f(){x=g(){y} x}'):
            with self.subTest(expr=expr):
                text = 'a(){return ' + expr + '}b(){}'
                item = read_derived(text, '原', blocks=True)
                self.assertTrue(item.diagnostics)
                self.assertEqual(item.blocks, ())
                self.assertEqual(item.next_pos, text.index('b()'))


_RULE = Span('定义', 2, 7)


def _resolve(call):
    return _RULE, ('乙', '甲', '动作') if call.args else ('动作',)


class ExpansionTests(unittest.TestCase):
    def test_mapping_and_local_return(self):
        seen = []

        def resolve(call):
            seen.append(call)
            return _resolve(call)

        text = ('主(__块1,结果){内(){while 条件{if 判定{for i in 项{'
                '结果=库.用(b=取乙(),a=取甲()){暂=结果 查询(x=暂,y=i)}'
                'return 用(){结果}}}}} __块2=1} __块3(){}§')
        reader = language(blocks=resolve)
        syntax = reader.reader(text, '原', 0)
        first, second = syntax.expansions
        self.assertEqual((first.operation, second.operation), ('__块3', '__块4'))
        self.assertEqual(first.rule, _RULE)
        for use, entry, call in zip(syntax.value.blocks, syntax.expansions, seen, strict=True):
            self.assertIs(call, use.statement.value)
            self.assertEqual((entry.statement, entry.call, entry.block, entry.result),
                             (use.statement.span, call.span, use.span, use.result.span))
        branch = language(condition=(True, False)).expand(syntax).functions[0].body[0].body[0].body[0]
        self.assertIsInstance(branch.condition, Not)
        op, assignment, other, ret = branch.body[0].body
        use = syntax.value.blocks[0]
        self.assertEqual(op, Function(use.span, first.operation, (), (*use.body, Return(first.result, use.result))))
        self.assertIs(op.body[-1].value, use.result)
        self.assertEqual(assignment.span, first.statement)
        call = assignment.value
        self.assertEqual((call.name, call.span), ('库.用', first.call))
        self.assertEqual(tuple(k.name for k in call.keys), first.keys)
        self.assertEqual(tuple(k.span for k in call.keys), (*[k.span for k in seen[0].keys], use.span))
        self.assertEqual([arg.name for arg in seen[0].args], ['取乙', '取甲'])
        self.assertEqual(call.args, (*seen[0].args, Name(use.span, op.name)))
        self.assertEqual(ret, Return(second.statement, Call(second.call, '用', (Name(other.span, other.name),),
                                                       (Name(other.span, '动作'),))))
        self.assertEqual(len(seen), 2)

    def test_reading_version_includes_actual_expansion(self):
        def version(key):
            reader = language(blocks=lambda _: (_RULE, (key,)))
            return read_scoped('入口(){return 用(){1}}', '原', reader, None).version

        self.assertNotEqual(version('动作'), version('值'))
        self.assertEqual(version('动作'), version('动作'))

    def test_opt_in_and_bad_rules(self):
        text = '主(){return 用(a=1,b=2){3}}'
        self.assertIsInstance(language().reader(text, '原', 0), Diagnostic)
        self.assertNotEqual(language().version, language(blocks=_resolve).version)
        self.assertEqual(language(blocks=_resolve).version, language(blocks=lambda c: _resolve(c)).version)
        span = Span('原', text.index('用'), text.index('){3') + 1)
        for keys in [(), ('x', 'y'), ('x', 'x', 'z'), ('', 'y', 'z'), ('1', 'y', 'z'),
                     ('if', 'y', 'z'), ('true', 'y', 'z'), ('x.y', 'y', 'z'), ('x', None, 'z')]:
            with self.subTest(keys=keys):
                result = language(blocks=lambda call, keys=keys: (_RULE, keys)).reader(text, '原', 0)
                self.assertIsInstance(result, Diagnostic)
                self.assertEqual(result.span, span)
        error = Diagnostic(_RULE, 'ambiguous_syntax', '甲、乙')
        self.assertEqual(language(blocks=lambda call: error).reader(text, '原', 0), replace(error, span=span))

    def test_reverse_preserves_comments_arguments_shadowing_and_scope_exit(self):
        text = ('前=1\nsyntax // 头\n 例(符="/"){\n主(外){内(外){\n'
                '\t值=用(b=读乙(), // 实参\n a=读甲()) // 调用\n {\n 临=(外) // 步\n ((临+前)) // 尾\n }\n'
                '\treturn 用(){(值)}\n} return 外}}\n后() {return 2} // 保留')
        select = lambda *_: Selection(language(blocks=_resolve), (_RULE,))
        reading = read_scoped(text, '原', language(), select)
        self.assertEqual(reading.diagnostics, ())
        output = as_functions(reading)
        self.assertNotIn('syntax', output)
        for comment in ('头', '实参', '调用', '步', '尾', '保留'):
            self.assertEqual(output.count('// ' + comment), 1)
        self.assertIn('return ((临+前))', output)
        self.assertIn('乙=读乙(), // 实参\n 甲=读甲(), 动作=', output)
        self.assertIn('\n\t值=用(', output)
        program, errors = parse(output, '原')
        self.assertEqual(errors, ())
        self.assertEqual([fn.name for fn in program.functions], ['主', '后'])
        self.assertEqual(program.functions[0].body[0].body[0].body[0].value.name, '外')
        bad = read_scoped(text + '\n坏(){return 用(){1}}', '原', language(), select)
        self.assertTrue(bad.diagnostics)
        with self.assertRaises(ValueError):
            as_functions(bad)

    def test_result_next_to_step_needs_a_token_boundary(self):
        text = '主(y){return 用(){x=y"字"}}'
        reading = read_scoped(text, '原', language(blocks=_resolve), None)
        self.assertIn('x=y return "字"', as_functions(reading))

    def test_missing_forged_or_incompatible_readings(self):
        text = '主(){if true {return 用(){1}}}'
        reading = read_scoped(text, '原', language(blocks=_resolve), None)
        step, = reading.steps
        entry, = step.syntax.expansions
        for entries in [(), (replace(entry, block=entry.result),), (replace(entry, operation='主'),)]:
            syntax = replace(step.syntax, expansions=entries)
            with self.assertRaises(ValueError):
                language().expand(syntax)
            with self.assertRaises(ValueError):
                as_functions(replace(reading, steps=(replace(step, syntax=syntax),)))
        for bad in [read_scoped(text, '原', language(blocks=_resolve, condition=(True, False)), None),
                    read_scoped(text.replace('1', '1⊕1'), '原',
                                language(blocks=_resolve, aliases=(('⊕', '+'),)), None),
                    replace(reading, pending=entry.call)]:
            with self.assertRaises(ValueError):
                as_functions(bad)
