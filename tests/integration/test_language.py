import unittest
from unittest.mock import patch

from amoeba_core import analyze, simulate
from amoeba_language import read_module
from amoeba_sdk import Environment

MATH = '数学(符号,原写法){return {缩进=true,别名=[{符号,原写法}]}}\n'
HEAD = 'syntax 数学(原写法="+",符号="⊕") {\n'
SUM = '\t合计(a,b):\n\t\treturn a ⊕ b\n'


class Language(unittest.TestCase):
    def test_forward_ordinary_reference_and_explicit_boundary(self):
        text = '普通(){return 合计(a=1,b=2)}\n' + MATH + HEAD + SUM + '}\n'
        read = read_module(text, '数学.al')
        self.assertFalse(read.diagnostics)
        self.assertFalse(analyze(read.program, Environment('test', frozenset())).diagnostics)
        self.assertEqual(read.program.functions[-1].body[0].value.operator, '+')
        rule, head, body = read.steps[1:4]
        self.assertEqual(body.scopes, (head.syntax.span,))
        self.assertEqual(body.definitions, (read.program.functions[1].span,))
        self.assertEqual(rule.language, head.language)
        self.assertEqual(body.language, '数学')
        for bad in [text + '外(){return 1 ⊕ 2}', '外(){return 1 ⊕ 2}\n' + text]:
            error = read_module(bad, '数学.al').diagnostics[0]
            self.assertEqual(error.span.start, bad.index('⊕', bad.index('外()')))

    def test_inline_scope_end_restores_factory(self):
        for body in ('return 1', 'if true:\n  return {值=1}'):
            prefix = MATH + HEAD + 'f():\n ' + body + ' }\n'
            read = read_module(prefix + 'g(){return 2}', '层.al')
            self.assertFalse(read.diagnostics)
            self.assertEqual(read.steps[-1].language, read.steps[0].language)
            for tail in ('g():\n return 2\n}', 'g(){return 1 ⊕ 2}\n}'):
                ordinary = read_module(tail, '层.al').diagnostics[0]
                error = read_module(prefix + tail, '层.al').diagnostics[0]
                self.assertEqual(error.span.start, len(prefix) + ordinary.span.start)

    def test_nested_factory_settings_restore_outer(self):
        prefix = MATH + '内(){return {缩进=true}}\n' + HEAD + '\tsyntax 内() {\n'
        text = prefix + '\t\t甲():\n\t\t\treturn 1\n\t}\n' + SUM + '}\n乙(){return 0}'
        read = read_module(text, '层.al')
        self.assertFalse(read.diagnostics)
        self.assertEqual([s.language for s in read.steps[-5:]], ['内', '内', '数学', '数学', read.steps[0].language])
        self.assertEqual(read.steps[-3].version, read.steps[3].version)
        self.assertTrue(read_module(text.replace('return 1', 'return 1 ⊕ 2'), '层.al').diagnostics)

    def test_explicit_inputs_stop_and_cold_read(self):
        prefix = MATH + HEAD.replace('"⊕"', '输入')
        text = prefix + SUM + '}'
        missing = read_module(text, '输入.al')
        self.assertEqual(missing.diagnostics[0].code, 'missing_syntax_input')
        self.assertEqual(text[missing.pending.start:missing.pending.end], '\n' + SUM + '}')
        supplied = read_module(text, '输入.al', inputs={'输入': '⊕'})
        self.assertFalse(supplied.diagnostics)
        number = read_module(text, '输入.al', inputs={'输入': ord('⊕')})
        self.assertNotEqual(number.version, supplied.version)
        self.assertEqual(missing.version, read_module(text, '输入.al').version)
        self.assertEqual(supplied.version, read_module(text, '输入.al', inputs={'输入': '⊕'}).version)
        for value in ['++', -1, None, 0.0]:
            bad = read_module(text, '输入.al', inputs={'输入': value})
            self.assertEqual(bad.diagnostics[0].code, 'invalid_syntax_input')
        typo = read_module(text.replace('原写法="+"', '错误="+"'), '输入.al')
        self.assertEqual(typo.diagnostics[0].code, 'unknown_argument')

    def test_signature_before_inputs_in_written_order(self):
        prefix = '数学(甲,乙){return {缩进=true}}\nsyntax 数学('
        missing = read_module(prefix + '乙=缺乙) { @', '输入.al')
        self.assertEqual(missing.diagnostics[0].code, 'missing_argument')
        read = read_module(prefix + '乙=缺乙,甲=缺甲) { @', '输入.al')
        self.assertEqual([d.code for d in read.diagnostics], ['missing_syntax_input'])
        self.assertIn('缺乙', read.diagnostics[0].message)

    def test_only_earlier_pure_closure_is_simulated(self):
        helper = '配置(开){return {缩进=开}}\n'
        rule = '方言(){return 配置(开=true)}\n'
        head = 'syntax 方言() {\n\t甲():\n\t\treturn 1\n}'
        unrelated = 'import ./不存在.al as 插件\neffect 读()\n初值=读()\n其他(){return 插件.执行()}\n'
        with patch('amoeba_language.simulate', wraps=simulate) as run:
            read = read_module(unrelated + helper + rule + head, '独立.al')
            self.assertFalse(read.diagnostics)
            program = run.call_args.args[0].program
            self.assertEqual([fn.name for fn in program.functions], ['方言', '配置'])
            self.assertFalse(program.variables or program.imports or program.effects)
            self.assertEqual(run.call_args.args[3], ())
            self.assertEqual(read.steps[-2].definitions, tuple(fn.span for fn in program.functions))
        for code in ['return 初值', 'return 读()', 'return 插件.执行()', 'omit']:
            bad = read_module(unrelated + '方言(){' + code + '}\n' + head, '独立.al')
            self.assertEqual(bad.diagnostics[0].code, 'missing_syntax_input')
        self.assertFalse(read_module(rule + helper + head, '独立.al').diagnostics)
        late = read_module(rule + head + '\n' + helper, '独立.al')
        self.assertEqual(late.diagnostics[0].code, 'unknown_syntax')

    def test_only_earlier_referenced_types_enter_rule_closure(self):
        rule = 'r(x:T){return {缩进=x}}\nsyntax r(x=true){}'
        text = 'T:=布尔\n' + rule
        self.assertFalse(read_module(text, '类型.al').diagnostics)
        for bad, code in [(text.replace('x=true', 'x=1'), 'parameter_type'),
                          (rule + '\nT:=布尔', 'unknown_type'), ('T:=T\n' + rule, 'cyclic_type'),
                          ('T:=自然数\n' + text, 'ambiguous_syntax'), ('T=1\n' + text, 'ambiguous_syntax')]:
            self.assertEqual(read_module(bad, '类型.al').diagnostics[0].code, code)
        helper = ('无关:=不存在\nT:=U\nU:=布尔∪自然数\n'
                  'h(x:T){return {缩进=x}}\nr(){return h(x=true)}\nsyntax r(){f(){}}')
        read = read_module(helper, '类型.al')
        self.assertFalse(read.diagnostics)
        body = read.steps[-2]
        self.assertEqual({helper[s.start:s.end] for s in body.definitions},
                         {'T:=U', 'U:=布尔∪自然数', 'h(x:T){return {缩进=x}}', 'r(){return h(x=true)}'})
        changed = read_module(helper.replace('布尔∪自然数', '自然数∪布尔'), '类型.al')
        self.assertFalse(changed.diagnostics)
        self.assertNotEqual(body.version, changed.steps[-2].version)

    def test_alias_only_and_bounded_evaluation(self):
        text = MATH.replace('缩进=true,', '') + HEAD + '甲(){return 2 ⊕ 1}\n}'
        self.assertFalse(read_module(text, '别名.al').diagnostics)
        loop = '不止(){while true {a=1} return {缩进=true}}\nsyntax 不止() {}'
        self.assertEqual(read_module(loop, '上限.al').diagnostics[0].code, 'step_limit')
        mutual = '甲(){return 乙()}\n乙(){return 甲()}\nsyntax 甲() {}'
        self.assertIn(read_module(mutual, '上限.al').diagnostics[0].code, ('recursion_limit', 'step_limit'))

    def test_conflicting_sources_and_mappings(self):
        for other in [MATH, '数学=1\n', 'effect 数学()\n', '数学:=布尔\n', 'import ./库.al as 数学\n']:
            bad = read_module(other + MATH + HEAD + '}', '重名.al')
            error = bad.diagnostics[0]
            self.assertEqual(error.code, 'ambiguous_syntax')
            self.assertIn('重名.al:0', error.message)
            self.assertIn(f'重名.al:{len(other)}', error.message)
        conflict = MATH.replace('[{符号,原写法}]', '[{符号,原写法},{符号,原写法=45}]')
        bad = read_module(conflict + HEAD + '}', '冲突.al')
        self.assertEqual(bad.diagnostics[0].code, 'ambiguous_syntax')
        self.assertIn('+', bad.diagnostics[0].message)
        self.assertIn('-', bad.diagnostics[0].message)

    def test_strict_settings_and_no_token_override(self):
        for expr in ['{}', '{缩进=1}', '{缩进=true,别的=false}', '{别名=true}',
                     '{别名=[{符号=true,原写法=43}]}', '{别名=[{符号=1114112,原写法=43}]}']:
            read = read_module('方言(){return ' + expr + '}\nsyntax 方言() {}', '配置.al')
            self.assertEqual(read.diagnostics[0].code, 'invalid_syntax_rule')
        for symbol, target in [('+', '-'), ('a', '+'), ('}', '+'), ('⊕', '!'), ('⊕', '{')]:
            head = HEAD.replace('+', target).replace('⊕', symbol)
            read = read_module(MATH + head + '}', '配置.al')
            self.assertEqual(read.diagnostics[0].code, 'invalid_syntax_rule')

    def test_ordinary_syntax_name_and_assignment_never_select(self):
        text = 'syntax(){return {缩进=true}}\n规则=syntax()\n普通(){return 1+2}'
        with patch('amoeba_language.simulate', side_effect=AssertionError):
            self.assertFalse(read_module(text, '普通.al').diagnostics)
            self.assertTrue(read_module(text.replace('+', '⊕'), '普通.al').diagnostics)
