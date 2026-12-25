import unittest
from unittest.mock import Mock, patch

from amoeba_language import read_module
from amoeba_sdk import Not

ADD = '加(符号){return {别名=[{符号,原写法=43,开放=true}]}}\n'
SUB = '减(符号){return {别名=[{符号,原写法=45,覆盖=true}]}}\n'
CALLS = '加(符号="⊕"),减(符号="⊕")'
BODY = '内(){return 2 ⊕ 1}'


class LanguageRules(unittest.TestCase):
    def test_both_permissions_in_either_order(self):
        for opened, override, code in [('false', 'false', 'ambiguous_syntax'), ('true', 'false', 'ambiguous_syntax'),
                                       ('false', 'true', 'closed_rule'), ('true', 'true', None)]:
            rules = ADD.replace('true', opened) + SUB.replace('true', override)
            for calls in (CALLS, ','.join(reversed(CALLS.split(',')))):
                read = read_module(rules + 'syntax ' + calls + '{' + BODY + '}', '主')
                if code:
                    error, = read.diagnostics
                    self.assertEqual(error.code, code)
                    self.assertIn('主:0', error.message)
                    self.assertIn(f'主:{rules.index("减")}', error.message)
                    self.assertEqual(len(read.steps), 3)
                else:
                    self.assertFalse(read.diagnostics)
                    self.assertEqual(read.program.functions[-1].body[0].value.operator, '-')
                    self.assertEqual(len(read.steps[-2].definitions), 2)
                    for name in ('加', '减'):
                        self.assertIn(name, read.steps[-2].language)

    def test_unmatched_or_multiple_overrides_and_duplicate_indent(self):
        sub = CALLS.split(',')[1]
        for rules, calls, code in [(SUB, sub, 'unknown_override'), (ADD + SUB, CALLS + ',' + sub, 'ambiguous_syntax'),
                                   ('甲(){return {缩进=false}}\n乙(){return {缩进=true}}\n', '甲(),乙()', 'ambiguous_syntax')]:
            read = read_module(rules + 'syntax ' + calls + '{ @', '主')
            self.assertEqual(read.diagnostics[0].code, code)

    def test_nested_head_reselects_and_restores(self):
        rules = ADD + SUB.replace('覆盖=true', '覆盖=false')
        add, sub = CALLS.split(',')
        text = rules + 'syntax ' + add + '{syntax ' + sub + '{' + BODY + '}\n' + BODY.replace('内', '外') + '}'
        read = read_module(text, '主')
        self.assertFalse(read.diagnostics)
        self.assertEqual([f.body[0].value.operator for f in read.program.functions[-2:]], ['-', '+'])

    def test_condition_requires_explicit_switch_and_restores(self):
        rule = '反(){return {条件=[true,false]}}\n'
        body = '甲(){if true {return 1}}'
        read = read_module(rule + 'syntax 反(){ @', '主')
        self.assertEqual(read.diagnostics[0].code, 'sealed_rule')
        read = read_module(rule + 'language 反(){' + body + '}\n' + body.replace('甲', '乙'), '主')
        self.assertFalse(read.diagnostics)
        self.assertIsInstance(read.program.functions[1].body[0].condition, Not)
        self.assertNotIsInstance(read.program.functions[2].body[0].condition, Not)

    def test_strict_booleans(self):
        for field in ['条件=[1,false]', '条件=[true]', '缩进=0', '别名=[{符号=8853,原写法=43,开放=1}]',
                      '别名=[{符号=8853,原写法=43,覆盖=0}]']:
            read = read_module('甲(){return {' + field + '}}\nlanguage 甲(){ @', '主')
            self.assertEqual(read.diagnostics[0].code, 'invalid_syntax_rule')

    def test_import_only_on_activation_and_component_version(self):
        for statement, prefix in [('from ./库.al import 减', ''), ('import ./库.al as 库', '库.')]:
            text = statement + '\n' + ADD
            load = Mock()
            self.assertTrue(read_module(text + BODY, '主', load_rule=load).diagnostics)
            load.assert_not_called()
            versions = []
            for library in (SUB, SUB.replace('45', '44+1')):
                module = read_module(library, '库.al')
                load.return_value = module.program, module.diagnostics, {'库.al': library}
                head = 'syntax ' + CALLS.replace('减', prefix + '减')
                read = read_module(text + head + '{' + BODY + '}', '主', load_rule=load)
                self.assertFalse(read.diagnostics)
                versions.append(read.steps[-2].version)
            self.assertEqual([c.args[1] for c in load.call_args_list], ['减', '减'])
            self.assertNotEqual(*versions)

    def test_import_boundaries_before_simulation(self):
        load = Mock()
        statement = 'import ./库.al as 库\n'
        head = 'syntax 库.甲(){ @'
        for text in (head, statement + 'syntax 库(){ @', 'from ./库.al import 库\n' + head):
            self.assertTrue(read_module(text, '主', load_rule=load).diagnostics)
        conflict = read_module(statement + 'import ./乙.al as 库\n' + head, '主', load_rule=load)
        for path in ('./库.al', './乙.al'):
            self.assertIn(path, conflict.diagnostics[0].message)
        load.assert_not_called()
        with patch('amoeba_language.simulate', side_effect=AssertionError):
            for library in ('private 甲(){return {缩进=true}}', '值=true\n甲(){return {缩进=值}}',
                            'effect 值()\n甲(){return 值()}', '甲(){omit}'):
                module = read_module(library, '库.al')
                self.assertFalse(module.diagnostics)
                load.return_value = module.program, (), {'库.al': library}
                error, = read_module(statement + head, '主', load_rule=load).diagnostics
                self.assertEqual(error.span.start, len(statement))
                self.assertIn('库.al:', error.message)

    def test_imported_writes_are_not_local_bindings(self):
        prefix = 'from ./库.al import v\n'
        library = 'v=0'
        load = Mock(return_value=(read_module(library, '库').program, (), {'库': library}))
        with patch('amoeba_language.simulate', side_effect=AssertionError):
            for loader in (None, load):
                for write in ('v=true', 'x=true clone v=x', 'readonly v=true'):
                    text = prefix + 'r(){' + write + ' return {缩进=v}}\nsyntax r(){}'
                    error, = read_module(text, '主', load_rule=loader).diagnostics
                    self.assertEqual(error.code, 'missing_syntax_input')
        load.reset_mock()
        text = prefix + 'r(v){v=true return {缩进=v}}\nsyntax r(v=false){}'
        self.assertFalse(read_module(text, '主', load_rule=load).diagnostics)
        load.assert_not_called()

    def test_local_write_does_not_import_function_dependencies(self):
        text = 'from ./库.al import h\nr(){h=true return {缩进=h}}\nsyntax r(){}'
        library = 'v=true\nh(){return v}'
        module = read_module(library, '库')
        load = Mock(return_value=(module.program, module.diagnostics, {'库': library}))
        read = read_module(text, '主', load_rule=load)
        self.assertFalse(read.diagnostics)
        self.assertEqual([s.source for s in read.steps[-2].definitions], ['主'])
        load.assert_called_once()
        broken = read_module(library + '\n@', '库')
        load.return_value = module.program, broken.diagnostics, {'库': library}
        with patch('amoeba_language.simulate', side_effect=AssertionError):
            error, = read_module(text, '主', load_rule=load).diagnostics
            self.assertEqual(error.code, broken.diagnostics[0].code)

    def test_local_rule_imports_shared_helpers_and_types(self):
        for statement, prefix in [('import ./库.al as 库', '库.'),
                                  ('from ./库.al import h\nfrom ./库.al import T', '')]:
            text = statement + f'\nr(x:{prefix}T){{return {{缩进={prefix}h(x=x)}}}}\nsyntax r(x=true){{f(){{}}}}'
            versions = []
            for library in ('T:=布尔\nh(x:T){return x}', 'T:=布尔\nh(x:T){return  x}'):
                module = read_module(library, '实际库')
                load = Mock(return_value=(module.program, module.diagnostics, {'实际库': library}))
                read = read_module(text, '主', load_rule=load)
                self.assertFalse(read.diagnostics)
                self.assertEqual([c.args[1] for c in load.call_args_list], ['h', 'T'])
                self.assertEqual([s.source for s in read.steps[-2].definitions], ['主', '实际库', '实际库'])
                versions.append(read.steps[-2].version)
            self.assertNotEqual(*versions)

    def test_local_rule_import_boundaries_before_simulation(self):
        text = 'import ./库.al as 库\nr(){return 库.h()}\nsyntax r(){ @'
        with patch('amoeba_language.simulate', side_effect=AssertionError):
            for library, code in [('private h(){return {缩进=true}}', 'private_name'),
                                  ('effect h()', 'missing_syntax_input'), ('h(){omit}', 'missing_syntax_input')]:
                module = read_module(library, '库')
                load = Mock(return_value=(module.program, module.diagnostics, {'库': library}))
                error, = read_module(text, '主', load_rule=load).diagnostics
                self.assertEqual(error.code, code)

    def test_local_components_keep_separate_imports_and_arguments(self):
        text = ('import ./甲.al as 甲\nimport ./乙.al as 乙\n'
                '加(x){return 甲.h(符号=x)}\n减(x){return 乙.h(符号=x)}\n'
                'syntax 加(x=左),减(x=右){' + BODY + '}')

        def load(imp, member):
            source = imp.name.name
            library = member + (ADD if source == '甲' else SUB)[1:]
            module = read_module(library, source)
            return module.program, module.diagnostics, {source: library}

        read = read_module(text, '主', inputs={'左': '⊕', '右': '⊕'}, load_rule=load)
        self.assertFalse(read.diagnostics)
        self.assertEqual(read.program.functions[-1].body[0].value.operator, '-')
        self.assertEqual([s.source for s in read.steps[-2].definitions], ['主', '甲', '主', '乙'])
        bad = read_module(text, '主', inputs={'左': '⊕', '右': '⊖'}, load_rule=load)
        self.assertEqual(bad.diagnostics[0].code, 'unknown_override')
