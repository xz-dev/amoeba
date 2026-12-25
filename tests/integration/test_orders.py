"""Read and bind the same two definitions that a user can edit."""

from pathlib import Path
import unittest

from amoeba_core import analyze
from amoeba_frontend import parse
from amoeba_sdk import Environment


SOURCE = Path(__file__).resolve().parents[2] / 'examples/retry/cases/orders.al'
ENV = Environment('demo', externals=frozenset({'客户端.查询'}), fields=frozenset({'超时'}))


class Orders(unittest.TestCase):
    def bind(self, text):
        program, errors = parse(text, SOURCE.name)
        self.assertFalse(errors)
        return analyze(program, ENV)

    def test_two_distinct_sites_survive_rename(self):
        text = SOURCE.read_text(encoding='utf-8').replace('查询订单', '读取明细')
        info = self.bind(text)
        self.assertFalse(info.diagnostics)
        refs = info.uses_of(info.definition('读取明细').span)
        self.assertEqual([text[s.start:s.end] for s in refs], ['读取明细(月份=当前月份, 超时最多重试=3)'])
        sites = [e.call.span for e in info.calls if e.caller == '读取明细']
        self.assertEqual([text[s.start:s.end] for s in sites], ['客户端.查询(月份=月份)'] * 2)
        self.assertLess(sites[0].start, sites[1].start)

    def test_bad_argument_keys_point_to_the_correct_location(self):
        for args, code, key in [('a=1, a=2', 'duplicate_argument', 'a'),
                                ('a=1, c=2', 'unknown_argument', 'c'),
                                ('a=1', 'missing_argument', 'b')]:
            text = f'调用() {{ return f({args}) }} f(a,b) {{ return b }}'
            with self.subTest(args=args):
                d = self.bind(text).diagnostics[0]
                self.assertEqual((d.code, d.message), (code, key))
                if code != 'missing_argument':
                    self.assertEqual(d.span.start, text.rindex(key + '='))

    def test_misspelling_in_loop_is_not_an_external(self):
        text = SOURCE.read_text(encoding='utf-8')
        before, _, after = text.rpartition('客户端.查询')
        info = self.bind(before + '客户端.查洵' + after)
        self.assertEqual([(d.code, d.span.start, d.message) for d in info.diagnostics],
                         [('unresolved_call', len(before), '客户端.查洵')])
