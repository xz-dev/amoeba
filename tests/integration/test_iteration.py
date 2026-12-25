"""Route 02: a loop iterates references, not copies of the records."""

import unittest

from amoeba_core import analyze, simulate
from amoeba_frontend import parse
from amoeba_sdk import Environment, Import, Name, Program, Span


def evaluate(body, responses=(), helpers=''):
    program, errors = parse('入口(){' + body + '}' + helpers, 'iteration.al')
    if errors:
        raise AssertionError(errors)
    return simulate(analyze(program, Environment('v', frozenset({'取'}))), '入口', [], responses)


class Iteration(unittest.TestCase):
    def test_first_matching_return_stops_the_whole_function(self):
        result = evaluate('for n in [1,2,3] {if n ≥ 2 {return 取(编号=n)}} return 取(编号=4)', ['S','D'])
        self.assertEqual((result.result, result.remaining), ('S', ('D',)))
        self.assertEqual([event.args for event in result.events], [(2,)])

    def test_sequence_expression_evaluates_once_and_loop_name_is_local(self):
        result = evaluate('n=9 sum=0 for n in 取数(){sum=sum+n} return {n,sum}', ['S','T'],
                          '取数(){事件=取() return [1,2,3]}')
        self.assertEqual(result.result, {'n': 9, 'sum': 6}, result.error)
        self.assertEqual(result.remaining, ('T',))
        self.assertEqual(evaluate('for n in [] {} return n').error.code, 'unresolved_name')

    def test_empty_body_and_ordered_sequence_literals(self):
        result = evaluate('x=[取(编号=1),取(编号=2)] for item in x {} return x', ['D','S'])
        self.assertEqual(result.result, ['D','S'])
        self.assertEqual([e.args for e in result.events], [(1,), (2,)])
        self.assertEqual(evaluate('for n in 3 {} return 1').error.code, 'expected_sequence')
        self.assertEqual(evaluate('if 1 {return 3} return 4').error.code, 'expected_bool')

    def test_callable_receives_named_results_in_written_order_once(self):
        body = 'return 应用(操作=取左)'
        helpers = '''应用(操作){return 操作(乙=取(编号=1),甲=取(编号=2))}
                     取左(甲,乙){return 甲}'''
        result = evaluate(body, ['T', 'S', 'D'], helpers)
        self.assertEqual(result.result, 'S')
        self.assertEqual([e.args for e in result.events], [(1,), (2,)])
        self.assertEqual(result.remaining, ('D',))

    def test_operation_argument_is_checked_only_when_called(self):
        helper = '应用(预算,操作){for n in [1,2]{if 预算 ≥ n {结果=操作()}} return 0}'
        lib, errors = parse(helper, 'lib.al')
        self.assertFalse(errors)

        def run(argument, budget):
            source = f'入口(){{return 应用(操作={argument},预算={budget})}} 查(){{return 取()}}'
            main, errors = parse(source, 'main.al')
            self.assertFalse(errors)
            start = source.index(argument)
            span = Span('main.al', start, start + len(argument))
            imp = Import(span, './lib', Name(span, '应用'), target='lib.al')
            program = Program(main.functions + lib.functions, (imp,), 'main.al')
            info = analyze(program, Environment('v', frozenset({'取'})))
            return simulate(info, '入口', [], 'TSD'), span

        bad, span = run('查()', 2)
        self.assertEqual([e.response for e in bad.events], ['T'])
        self.assertEqual(bad.remaining, ('S', 'D'))
        self.assertEqual((bad.error.code, bad.error.span), ('not_callable', span))
        self.assertIn(f'lib.al:{helper.index("操作()")}', bad.error.message)
        unused, _ = run('查()', 0)
        self.assertEqual((unused.result, unused.remaining), (0, ('S', 'D')))
        good, _ = run('查', 2)
        self.assertEqual((good.result, good.remaining), (0, ('D',)))
        self.assertEqual([e.response for e in good.events], ['T', 'S'])

    def test_captured_operation_keeps_each_calls_argument(self):
        for body, helper in (
            ('return 应用(操作=取())', '应用(操作){内(){return 操作()} 操作=0 return 内()}'),
            ('甲=应用(操作=取()) 乙=应用(操作=1) return 甲()',
             '应用(操作){中(){内(){return 操作()} return 内} return 中()}'),
        ):
            with self.subTest(body=body):
                source = '入口(){' + body + '}' + helper
                result = evaluate(body, 'TS', helper)
                start = source.index('取()')
                self.assertEqual(result.remaining, ('S',))
                self.assertEqual((result.error.code, result.error.span),
                                 ('not_callable', Span('iteration.al', start, start + len('取()'))))
                self.assertIn(f'iteration.al:{source.index("操作()")}', result.error.message)

    def test_captured_entry_parameter_has_no_argument_site(self):
        source = '入口(操作){内(){return 操作()} return 内()}'
        program, errors = parse(source, 'iteration.al')
        self.assertFalse(errors)
        result = simulate(analyze(program, Environment('v', frozenset())), '入口', [1], ())
        self.assertEqual((result.error.code, result.error.span.start), ('not_callable', source.index('操作()')))

    def test_rebound_or_shadowed_operation_is_not_the_argument(self):
        for body in ('操作=操作 return 操作()', 'for 操作 in [操作]{return 操作()} return 0',
                     '操作=操作 内(){return 操作()} return 内()',
                     '内(){return 操作()} clone 副=内 return 副()',
                     'for 操作 in [操作]{内(){return 操作()} return 内()} return 0',
                     '内(){return 操作.字段()} return 内()',
                     '内(){操作=1 return 操作()} return 内()', 'return 操作.字段()'):
            with self.subTest(body=body):
                main = 'return 应用(操作={字段=1})'
                helper = '应用(操作){' + body + '}'
                result = evaluate(main, helpers=helper)
                source = '入口(){' + main + '}' + helper
                self.assertEqual(result.error.code, 'not_callable')
                self.assertEqual(result.error.span.start, source.index('return 操作') + len('return '))

    def test_early_return_in_callback_does_not_stop_the_loop(self):
        result = evaluate('return 重复(操作=查询)', ['T', 'S', 'D'], '''
            重复(操作){
                for 月份 in [1,2]{响应=操作(月份=月份)}
                return 3
            }
            查询(月份){return 取(编号=月份)}''')
        self.assertEqual(result.result, 3)
        self.assertEqual([e.args for e in result.events], [(1,), (2,)])
        self.assertEqual(result.remaining, ('D',))

    def test_freeze_and_clone_traverse_sequence_edges(self):
        body = 'x={n=0} readonly a=[x,x] clone b=a for item in b {item.n=item.n+1} '
        result = evaluate(body + 'return {原=a, 副本=b}')
        self.assertEqual(result.result, {'原': [{'n': 0}, {'n': 0}], '副本': [{'n': 2}, {'n': 2}]})
        self.assertEqual(evaluate(body + 'x.n=1 return 0').error.code, 'readonly')

    def test_sequence_cycle_is_preserved_by_clone(self):
        result = evaluate('x={link=0,n=0} a=[x] x.link=a readonly a clone b=a '
                          'for i in b {for j in i.link {j.n=3} return i.n} return 0')
        self.assertEqual(result.result, 3, result.error)
