from pathlib import Path
import json
import unittest

from amoeba_core import analyze, simulate
from amoeba_frontend import parse
from amoeba_sdk import Environment


CASES = Path(__file__).resolve().parents[2] / 'examples/retry/cases'


def evaluate(text, entry, args, responses):
    program, errors = parse(text, 'example.al')
    if errors:
        raise AssertionError(errors)
    env = Environment('A', frozenset({'客户端.查询', '读'}), fields=frozenset({'超时'}))
    return simulate(analyze(program, env), entry, args, responses)


class Simulation(unittest.TestCase):
    def test_arguments_left_to_right_once_and_no_events_after_return(self):
        source = '''
            运行() { return 取左(乙=读(编号=1), 甲=读(编号=2)) }
            取左(甲, 乙) { return 甲 return 读(编号=3) }
        '''
        run = evaluate(source, '运行', [], ['S', 'D', 'T'])
        self.assertEqual(run.result, 'D')
        self.assertEqual([event.args for event in run.events], [(1,), (2,)])
        self.assertEqual(run.remaining, ('T',))

    def test_not_or_and_short_circuit(self):
        for expr in ('¬false ∨ 读().超时 ∧ false', '!false || 读().超时 && false'):
            with self.subTest(expr=expr):
                run = evaluate('f(){return ' + expr + '}', 'f', [], ['S'])
                self.assertIs(run.result, True)
                self.assertEqual(run.events, ())

    def test_short_circuit_and_return_from_loop(self):
        run = evaluate('f(){while 读().超时 ∧ 读().超时 {return 1} return 0}',
                       'f', [], ['D', 'T'])
        self.assertEqual(run.result, 0)
        self.assertEqual(run.remaining, ('T',))
        run = evaluate('f(){while true {return 读()} return 读()}', 'f', [], ['S','T'])
        self.assertEqual((run.result, run.remaining), ('S', ('T',)))

    def test_no_python_truthiness_or_implicit_negative_counts(self):
        for source, code in [('while 1 {return 读()}', 'expected_bool'),
                             ('return true + 1', 'expected_nat'),
                             ('return 0 - 1', 'underflow'),
                             ('return g(x=-1)', 'invalid_budget')]:
            with self.subTest(source=source):
                run = evaluate('f(){' + source + '} g(x){return 读(值=x)}', 'f', [], ['S'])
                self.assertEqual(run.error.code, code)
                self.assertEqual(run.events, ())

    def test_budget_is_checked_before_the_first_request(self):
        base = (CASES / 'orders.al').read_text(encoding='utf-8')
        source = base.replace('超时最多重试=3)', '超时最多重试=0 - 1)')
        run = evaluate(source, '本月订单', [6], ['S'])
        self.assertEqual(run.error.code, 'underflow')
        self.assertEqual(source[run.error.span.start:run.error.span.end], '0 - 1')
        self.assertEqual((run.events, run.remaining), ((), ('S',)))
        run = evaluate(base, '查询订单', [6, -1], ['S'])
        self.assertEqual(run.error.code, 'expected_nat')
        self.assertEqual((run.events, run.remaining), ((), ('S',)))

    def test_reassignment_changes_the_source_of_a_numeric_value(self):
        for body in ('n=x n=0 return n+1', 'x=0 return x+1', 'n=x saved=n n=0 return n+1'):
            run = evaluate('f(x){' + body + '}', 'f', [True], [])
            self.assertEqual(run.result, 1, run.error)
        run = evaluate('f(x){n=0 n=x r=读() return n+1}', 'f', [True], ['S'])
        self.assertEqual(run.error.code, 'expected_nat')
        self.assertEqual(run.events, ())

    def test_counter_is_checked_before_a_short_circuited_guard(self):
        base = (CASES / 'orders.al').read_text(encoding='utf-8').replace('剩余次数', '余量')
        for first in ('S', 'T'):
            for source, entry, args in [(base, '查询订单', [6, True]),
                                        (base.replace('月份=当前月份, 超时最多重试=3', '超时最多重试=true, 月份=当前月份'), '本月订单', [6])]:
                run = evaluate(source, entry, args, [first])
                self.assertEqual(run.events, ())
                self.assertEqual(run.error.code, 'expected_nat')
        self.assertIs(evaluate('f(x){return x}', 'f', [True], []).result, True)

    def test_all_independent_examples(self):
        base = (CASES / 'orders.al').read_text(encoding='utf-8')
        for case in json.loads((CASES / 'cases.json').read_text(encoding='utf-8')):
            with self.subTest(case=case['id']):
                source = base.replace('超时最多重试=3)', f"超时最多重试={case['budget']})")
                run = evaluate(source, '本月订单', [6], case['responses'])
                self.assertEqual(run.result, case['result'])
                self.assertEqual([e.response for e in run.events], case['consumed'])
                self.assertEqual(list(run.remaining), case['remaining'])
                self.assertEqual(run.error.code if run.error else None, case['error'])
                self.assertEqual(run.next_request, case.get('next_request'))
                if run.error:
                    before = source[:run.error.span.start]
                    self.assertEqual(case['position'], {'line': before.count('\n')+1,
                                                       'column': len(before.rpartition('\n')[2])+1})
