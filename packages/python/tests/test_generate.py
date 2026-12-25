import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from amoeba_core import analyze
from amoeba_frontend import parse
from amoeba_python import generate
from amoeba_sdk import Environment, Function, Program, Span, Unsupported


HERE = Path(__file__).resolve().parents[3] / 'examples/retry/cases'
ORDERS = (HERE / 'orders.al').read_text(encoding='utf-8')
CASES = json.loads((HERE / 'cases.json').read_text(encoding='utf-8'))
ENV = Environment('test', frozenset({'客户端.查询'}), frozenset({'超时'}))


def simulate(artifact, responses, args=()):
    with tempfile.TemporaryDirectory(dir='/var/tmp') as directory:
        script = Path(directory) / 'generated.py'
        script.write_text(artifact.text, encoding='utf-8')
        return subprocess.run(
            [sys.executable, '-I', '-B', '-S', script], cwd=directory,
            input=json.dumps(dict(args=args, responses=responses)),
            capture_output=True, text=True, timeout=5,
        )


class GenerateTests(unittest.TestCase):
    def compile_source(self, text, entry='本月订单', env=ENV):
        program, errors = parse(text, 'test.al')
        self.assertFalse(errors)
        return generate(analyze(program, env), entry)

    def report(self, artifact, responses, args=()):
        process = simulate(artifact, responses, args)
        self.assertEqual(process.returncode, 0, process.stderr)
        return json.loads(process.stdout)

    def test_if_and_natural_greater_equal(self):
        fees = HERE.parents[1] / 'fees'
        current = (fees / 'current.al').read_text(encoding='utf-8')
        correction = (fees / 'correction.al').read_text(encoding='utf-8')
        old = self.compile_source(current, '运费')
        fixed = self.compile_source(correction, '运费')
        self.assertEqual([self.report(old, [], [amount])['result'] for amount in (99, 100, 101)], [8, 8, 0])
        self.assertEqual([self.report(fixed, [], [amount])['result'] for amount in (99, 100, 101)], [8, 0, 0])

        source = '''f(amount) {
            if amount >= 100 { return 客户端.查询(月份=1) }
            return 客户端.查询(月份=2)
        }'''
        artifact = self.compile_source(source, 'f')
        for amount, response, call in ((99, 'S', '客户端.查询(月份=2)'), (100, 'D', '客户端.查询(月份=1)')):
            report = self.report(artifact, [response], [amount])
            self.assertEqual(report['result'], response)
            self.assertEqual(len(report['events']), 1)
            start = source.index(call)
            self.assertEqual(report['events'][0][1:3], [start, start + len(call)])

        invalid = simulate(fixed, [], [True])
        self.assertNotEqual(invalid.returncode, 0)
        self.assertIn('expected a natural number', invalid.stderr)

    def test_retry_cases_and_call_origins(self):
        call = '客户端.查询(月份=月份)'
        for case in CASES[:6]:
            with self.subTest(case=case['id']):
                source = ORDERS.replace('超时最多重试=3)', f"超时最多重试={case['budget']})")
                artifact = self.compile_source(source)
                starts = [source.index(call), source.rindex(call)]
                for start in starts:
                    span = Span('test.al', start, start + len(call))
                    lines = [line for line, origin in artifact.origins if origin == span]
                    self.assertEqual(len(lines), 1)
                    self.assertIn('request(', artifact.text.splitlines()[lines[0] - 1])
                expected = {key: case[key] for key in ('result', 'consumed', 'remaining', 'error')}
                expected['events'] = []
                for i, response in enumerate(case['consumed']):
                    start = starts[0] if i == 0 else starts[1]
                    expected['events'].append(['客户端.查询', start, start + len(call), response])
                if case['id'] == 'R5':
                    expected.update(next_request=2, span=[starts[1], starts[1] + len(call)])
                self.assertEqual(self.report(artifact, case['responses'], ['五月']), expected)

    def test_changed_names_and_condition(self):
        source = ORDERS.replace('// step 1 查询订单', '').replace('订单', '天气')
        source = source.replace('客户端.查询', 'api.get').replace('超时', 'late')
        env = Environment('test', frozenset({'api.get'}), frozenset({'late'}))
        for condition, result, consumed, remaining in [('> 0', 'S', 'TTTS', ''), ('> 1', 'T', 'TTT', 'S')]:
            artifact = self.compile_source(source.replace('> 0', condition), '本月天气', env)
            report = self.report(artifact, list('TTTS'), [5])
            self.assertEqual(report['result'], result)
            self.assertEqual(report['consumed'], list(consumed))
            self.assertEqual(report['remaining'], list(remaining))
            self.assertEqual([event[0] for event in report['events']], ['api.get'] * len(consumed))

    def test_argument_order_and_short_circuit(self):
        source = '''run() {
            skip = false ∧ one().late
            skip2 = !false || two().late
            return first(b=one(), a=two())
            return one()
        }
        first(a, b) { return a }'''
        env = Environment('test', frozenset({'one', 'two'}), frozenset({'late'}))
        report = self.report(self.compile_source(source, 'run', env), ['S', 'D'])
        self.assertEqual(report['result'], 'D')
        self.assertEqual([event[0] for event in report['events']], ['one', 'two'])

    def test_fallthrough_cannot_continue_as_none(self):
        src = 'f(){ x = g() return send() } g(){}'
        proc = simulate(self.compile_source(src, 'f', Environment('v', frozenset({'send'}))), ['S'])
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('missing_return', proc.stderr)
        self.assertNotIn('Exhausted', proc.stderr)

    def test_response_stream_is_checked_before_execution(self):
        artifact = self.compile_source('f(){return 客户端.查询(月份=6)}', 'f')
        for responses in (['X'], ['S', 'X']):
            process = simulate(artifact, responses)
            self.assertNotEqual(process.returncode, 0)
            self.assertIn('expected a response', process.stderr)
            self.assertEqual(process.stdout, '')

    def test_overwritten_copy_does_not_constrain_the_input(self):
        artifact = self.compile_source('f(x){n=x n=0 return n+1}', 'f')
        self.assertEqual(self.report(artifact, [], [True])['result'], 1)

    def test_natural_counter_rejected_before_request(self):
        src = ORDERS.replace('剩余次数', '余量')
        artifact = self.compile_source(src, '查询订单')
        for responses in (['S'], ['T'], []):
            proc = simulate(artifact, responses, [6, True])
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn('expected a natural number', proc.stderr)
        with self.assertRaises(Unsupported):
            self.compile_source(src.replace('超时最多重试=3)', '超时最多重试=true)'))
        self.assertIs(self.report(self.compile_source('f(x){ return x }', 'f'), [], [True])['result'], True)

    def test_invalid_operations(self):
        for expression, arg in [('0 - 1', 0), ('x > 0', True), ('1 && true', 0), ('x', -1)]:
            with self.subTest(expression=expression):
                artifact = self.compile_source(f'f(x) {{ return {expression} }}', 'f')
                process = simulate(artifact, [], [arg])
                self.assertNotEqual(process.returncode, 0)
                self.assertIn('ValueError', process.stderr)

    def test_sdk_name_cannot_insert_python(self):
        span = Span('test.al', 0, 1)
        name = 'f(): pass\n    def inserted'
        program = Program((Function(span, name, (), ()),))
        with self.assertRaises(Unsupported) as error:
            generate(analyze(program, ENV), name)
        self.assertEqual(error.exception.span, span)

    def test_rejects_diagnostics_and_ambiguous_response_fields(self):
        for source, entry, env, bad in [
            (ORDERS.replace('超时最多重试=3)', '超时最多重试=-1)'), '本月订单', ENV, '-1'),
            ('f() { return missing() }', 'f', ENV, 'missing()'),
            ('f(x) { return x.a }', 'f', Environment('test', fields=frozenset({'a', 'b'})), 'x.a'),
        ]:
            with self.subTest(bad=bad), self.assertRaises(Unsupported) as error:
                self.compile_source(source, entry, env)
            span = error.exception.span
            self.assertEqual(source[span.start:span.end], bad)
