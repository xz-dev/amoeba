import unittest
from unittest.mock import patch

from amoeba_core import analyze, simulate
from amoeba_frontend.scoped import language
from amoeba_language import read_module
from amoeba_sdk import Call, Diagnostic, Environment, Graph, Name, Span

SITE = Span('调用', 0, 20)
RULE = '写法(){return {块={处理=展开}}}\n'


def call(*names, head='处理'):
    keys = tuple(Name(Span('调用', i, i + 1), name) for i, name in enumerate(names, 3))
    return Call(SITE, head, tuple(Call(SITE, '不得执行', ()) for _ in keys), keys)


INFIX = '选(符号,原写法){return {别名=[{符号,原写法,运算=合}]}}\n'
PAIR = '合(左,右){return 左-右}\n'
ENTER = '选(符号="^",原写法="+")'


class InfixSelection(unittest.TestCase):
    def select(self, text, calls=ENTER, **options):
        settings = []

        def capture(**kwargs):
            if 'name' in kwargs:
                settings.append(kwargs.copy())
                kwargs.pop('infix', None)
            return language(**kwargs)

        with patch('amoeba_language.language', side_effect=capture):
            read = read_module(text + 'syntax ' + calls + '{内(){}}', '主', **options)
        self.assertFalse(read.diagnostics)
        return settings[0], read

    def test_operation_identity_and_dependency_version(self):
        versions = []
        for operator in ('-', '+', '-'):
            text = PAIR.replace('左-右', '另(甲=左,乙=右)') + INFIX + f'另(甲,乙){{return 甲{operator}乙}}\n'
            settings, read = self.select(text)
            (symbol, original, fn), = settings['infix']
            self.assertEqual((symbol, original, settings['aliases']), ('^', '+', ()))
            self.assertIs(fn, read.program.functions[0])
            self.assertEqual(set(read.steps[-2].definitions), {f.span for f in read.program.functions[:-1]})
            versions.append(read.steps[-2].version)
        self.assertEqual(versions[0], versions[2])
        self.assertNotEqual(versions[0], versions[1])

    def test_operation_body_is_not_a_reader_input(self):
        for body in ('return 后定()', 'return 读()', 'return 初值', 'omit'):
            with self.subTest(body=body):
                text = 'effect 读()\n初值=读()\n合(左,右){' + body + '}\n' + INFIX
                settings, read = self.select(text)
                self.assertIs(settings['infix'][0][2], read.program.functions[0])
                definitions = set(read.steps[-2].definitions)
                self.assertIn(read.program.functions[0].span, definitions)
                if body == 'return 初值':
                    self.assertIn(read.program.variables[0].span, definitions)
                if body in ('return 初值', 'return 读()'):
                    self.assertIn(read.program.effects[0].span, definitions)

    def test_deferred_operation_keeps_known_dependencies_and_signature(self):
        versions = []
        for value in ('1', '2'):
            text = PAIR.replace('左-右', '另()') + f'另(){{return 后定()+{value}}}\n' + INFIX
            _, read = self.select(text)
            self.assertIn(read.program.functions[1].span, read.steps[-2].definitions)
            versions.append(read.steps[-2].version)
        self.assertNotEqual(*versions)
        error, = read_module(text.replace('左,右', '左:未知,右') + 'syntax ' + ENTER + '{}', '主').diagnostics
        self.assertEqual(error.code, 'unknown_type')

    def test_unavailable_operation_cannot_run_or_stand_in_for_a_transform(self):
        operation = PAIR.replace('左-右', '后定()')
        only_referenced = INFIX.replace('return', '别=合 return {缩进=true} return')
        unused = read_module(operation + only_referenced + 'syntax ' + ENTER + '{}', '主')
        self.assertFalse(unused.diagnostics or unused.pending)
        for selector in (INFIX.replace('return', '另=合(左=1,右=2) return'),
                         INFIX.replace('return', '别=合 另=别(左=1,右=2) return')):
            with self.subTest(selector=selector):
                read = read_module(operation + selector + 'syntax ' + ENTER + '{}', '主')
                self.assertTrue(read.diagnostics)
        registered = operation + INFIX.replace('别名=', '块={处理=合},别名=') + 'syntax ' + ENTER
        self.assertFalse(read_module(registered + '{}', '主').diagnostics)
        needed = read_module(registered + '{主(){return 处理(左=1){2}}}', '主')
        self.assertEqual(needed.diagnostics[0].code, 'missing_syntax_input')
        self.assertIsNotNone(needed.pending)

    def test_alias_and_operation_compete_for_one_symbol(self):
        alias = '另(){return {别名=[{符号=94,原写法=45}]}}\n'
        for calls in (ENTER + ',另()', '另(),' + ENTER):
            text = PAIR + INFIX + alias
            error, = read_module(text + 'syntax ' + calls + '{}', '主').diagnostics
            self.assertEqual(error.code, 'ambiguous_syntax')
            for winner in ('运算=合', '原写法=45'):
                loser = '原写法=45' if winner == '运算=合' else '运算=合'
                settings, _ = self.select(text.replace(winner, winner + ',覆盖=true')
                                         .replace(loser, loser + ',开放=true'), calls)
                self.assertEqual('infix' in settings, winner == '运算=合')
                self.assertEqual(settings['aliases'], () if winner == '运算=合' else (('^', '-'),))

    def test_invalid_operation(self):
        for text in (INFIX.replace('运算=合', '运算=true'), INFIX.replace('return', PAIR + 'return'),
                     '合(左){return 左}\n' + INFIX, PAIR + INFIX.replace('运算=合', '运算={operation=合}'),
                     PAIR + INFIX.replace('原写法,运算', '原写法=45,运算')):
            with self.subTest(text=text):
                error, = read_module(text + 'syntax ' + ENTER + '{}', '主').diagnostics
                self.assertEqual(error.code, 'invalid_syntax_rule')

    def test_imported_runtime_effect_does_not_make_the_operator_public(self):
        for visibility in ('', 'private '):
            library = 'effect 读()\n' + visibility + PAIR.replace('左-右', '读()')
            module = read_module(library, '库')

            def load(*_, module=module, library=library):
                return module.program, (), {'库': library}

            text = 'from ./库.al import 合\n' + INFIX
            if visibility:
                error, = read_module(text + 'syntax ' + ENTER + '{}', '主', load_rule=load).diagnostics
                self.assertEqual(error.code, 'private_name')
            else:
                settings, _ = self.select(text, load_rule=load)
                self.assertIs(settings['infix'][0][2], module.program.functions[0])

    def test_imported_selector_does_not_reexport_its_operation(self):
        library = PAIR + INFIX
        module = read_module(library, '库')

        def load(*_):
            return module.program, (), {'库': library}

        text = 'from ./库.al import 选\n'
        for shadow in ('', PAIR):
            error, = read_module(text + shadow + 'syntax ' + ENTER + '{}', '主', load_rule=load).diagnostics
            self.assertEqual(error.code, 'invalid_syntax_rule')
        settings, _ = self.select(text + 'from ./库.al import 合\n', load_rule=load)
        self.assertIs(settings['infix'][0][2], module.program.functions[0])


class BlockTransform(unittest.TestCase):
    def select(self, text, **options):
        callbacks = []

        def capture(**kwargs):
            if 'blocks' in kwargs:
                callbacks.append(kwargs.pop('blocks'))
            return language(**kwargs)

        with patch('amoeba_language.language', side_effect=capture):
            read = read_module(text + '\nsyntax 写法(){内(){}}', '主', **options)
        self.assertFalse(read.diagnostics)
        callback, = callbacks
        return callback, read.steps[-2]

    def test_run_per_call_in_parameter_order_without_evaluating_arguments(self):
        versions = []
        for key in ('任务', '动作'):
            text = RULE + '展开(甲,乙,尾){return {一=乙,二=甲,' + key + '=尾}}'
            transform, step = self.select(text)
            versions.append(step.version)
            with patch('amoeba_language.simulate', wraps=simulate) as run:
                for _ in range(2):
                    self.assertEqual(transform(call('乙', '甲')), (step.definitions[1], ('一', '二', key)))
                self.assertEqual(run.call_count, 2)
                for invocation in run.call_args_list:
                    self.assertEqual(invocation.args[1:], ('展开', [2, 1, 3], ()))
                    self.assertEqual(invocation.kwargs['max_steps'], 10_000)
        self.assertNotEqual(*versions)
        self.assertEqual(self.select(text)[1].version, versions[-1])

    def test_key_diagnostics_before_simulation(self):
        transform, step = self.select(RULE + '展开(甲,尾){return {甲,尾}}')
        with patch('amoeba_language.simulate', side_effect=AssertionError):
            for args, code in [((), 'missing_argument'), (('甲', '甲'), 'duplicate_argument'),
                               (('尾',), 'unknown_argument'), (('乙',), 'unknown_argument')]:
                original = call(*args)
                error = transform(original)
                self.assertEqual(error.span, original.keys[-1].span if args else SITE)
                self.assertEqual(error.code, code)
                self.assertIn(f'主:{step.definitions[1].start}', error.message)
            self.assertIsInstance(transform(call(head='其他')), Diagnostic)
            self.assertIsInstance(transform(Call(SITE, '处理', call('甲').args)), Diagnostic)

    def test_only_unique_entry_objects_have_slots(self):
        program = read_module('入口(甲,乙,丙,丁){return {丁,丙,甲,乙,内={丁}}}', '主').program
        analysis = analyze(program, Environment('test', frozenset()))
        graph = Graph((), (), ())
        args = (graph, graph, 1, 1)
        plain = simulate(analysis, '入口', args, ())
        traced = simulate(analysis, '入口', args, (), collect_references=True)
        self.assertEqual(plain.result_inputs, ())
        self.assertEqual(traced.result_inputs, (3, 2, None, None, None))
        self.assertEqual(plain, traced)
        self.assertEqual(repr(plain), repr(traced))

    def test_forwarded_references_survive_assignment_and_helper_call(self):
        transform, step = self.select(RULE + '展开(甲,尾){另=甲 return {一=传(值=另),尾}}\n传(值){return 值}')
        self.assertEqual(transform(call('甲')), (step.definitions[1], ('一', '尾')))

    def test_reject_invalid_reference_records(self):
        for result in ('{甲=1,尾=2}', '{甲=甲+0,尾}', '{甲=副本,尾}', '{甲,尾=2}',
                       '{甲}', '{甲,尾=甲}', '{尾,甲}', '{甲=true,尾}', '{甲,尾={尾}}', '[甲,尾]', '{甲,尾,多=3}'):
            with self.subTest(result=result):
                transform, step = self.select(RULE + '展开(甲,尾){clone 副本=甲 return ' + result + '}')
                error = transform(call('甲'))
                self.assertEqual((error.span, error.code), (SITE, 'invalid_syntax_rule'))
                self.assertIn(f'主:{step.definitions[1].start}', error.message)

    def test_private_transform_explicitly_returned_in_its_own_file(self):
        transform, step = self.select(RULE + 'private 展开(尾){return {动作=尾}}')
        self.assertEqual(transform(call()), (step.definitions[1], ('动作',)))

    def test_reject_nested_forged_and_ambiguous_operations(self):
        fn = '展开(尾){return {尾}}\n'
        for text in (RULE + '展开(){return {尾=1}}',
                     RULE.replace('=展开', '={operation=1}'), RULE.replace('=展开', '={operation=展开}') + fn,
                     RULE.replace('return', fn + 'return'),
                     fn + '取(){return 展开}\n' + RULE.replace('return', '另=取() ' + fn + 'return')):
            with self.subTest(text=text):
                error, = read_module(text + '\nsyntax 写法(){}', '主').diagnostics
                self.assertEqual(error.code, 'invalid_syntax_rule')

    def test_conflict_reports_both_constructors(self):
        text = RULE + RULE.replace('写法', '另写') + '展开(尾){return {尾}}\nsyntax 写法(),另写(){}'
        error, = read_module(text, '主').diagnostics
        self.assertEqual(error.code, 'ambiguous_syntax')
        self.assertIn('主:0', error.message)
        self.assertIn(f'主:{len(RULE)}', error.message)

    def test_same_name_from_two_modules_is_not_resolved_by_spelling(self):
        library = '取(){return 展开}\n展开(尾){return {实际=尾}}'

        def load(imp, member):
            source = imp.name.name
            return read_module(library, source).program, (), {source: library}

        text = ('import ./甲.al as 甲\nimport ./乙.al as 乙\n'
                '写法(){return {块={一=甲.取(),二=乙.取()}}}\nsyntax 写法(){}')
        error, = read_module(text, '主', load_rule=load).diagnostics
        self.assertEqual(error.code, 'invalid_syntax_rule')

    def test_simulation_failure_at_call_with_definition(self):
        transform, step = self.select(RULE + '展开(尾){while true {尾=尾} return {尾}}')
        error = transform(call())
        self.assertEqual((error.code, error.span), ('step_limit', SITE))
        self.assertIn(f'主:{step.definitions[1].start}', error.message)

    def test_imported_operation_uses_its_own_module(self):
        library = '展开(尾){return {实际=尾}}'
        module = read_module(library, '库')
        text = 'from ./库.al import 展开\n' + RULE
        transform, _ = self.select(text, load_rule=lambda *_: (module.program, (), {'库': library}))
        self.assertEqual(transform(call()), (module.program.functions[0].span, ('实际',)))
