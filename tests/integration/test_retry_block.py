"""Compare edits and observations, not generated spellings or iteration counts alone."""

import json
import subprocess
import sys
import unittest
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

from amoeba_cli import read_project
from amoeba_core import Supplement, analyze, simulate
from amoeba_frontend.blocks import as_functions
from amoeba_sdk import Environment
from amoeba_session import capture, start

EXAMPLES = Path(__file__).resolve().parents[2] / 'examples'
CLIENT = '客户端.查询'


class RetryBlock(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.operation = root / 'operation.al'
        self.source = root / 'retry.al'
        self.expanded = root / 'expanded.al'
        for path in (self.operation, self.source):
            path.write_bytes((EXAMPLES / 'language' / path.name).read_bytes())

    def read(self, path):
        reading = read_project(path, path.parent)
        self.assertFalse(reading.diagnostics or reading.pending, reading.diagnostics)
        return reading

    def bind(self, path):
        r = self.read(path)
        info = analyze(r.program, Environment(r.version, frozenset({CLIENT}), frozenset({'超时'})))
        self.assertFalse(info.diagnostics, info.diagnostics)
        return info

    def check_run(self, run, stream, *, loop=False):
        n = next((i for i, code in enumerate(stream, 1) if code != 'T'), 4)
        expected = stream[n - 1]
        self.assertIsNone(run.error)
        if not loop:
            expected = {'订单': expected, '结果': 17, '统计': {'取预算': 1, '尝试': n}}
        self.assertEqual(run.result, expected)
        self.assertEqual(run.remaining, tuple(stream[n:]))
        self.assertEqual([(e.name, tuple(k.name for k in e.keys), e.args, e.response) for e in run.events],
                         [(CLIENT, ('月份',), (6,), code) for code in stream[:n]])

    def test_only_one_reference_sequence_preserves_both_inputs(self):
        text = self.source.read_text()
        for size in range(1, 4):
            for refs in product(('最多重试', '块'), repeat=size):
                fields = ', '.join(f'{k}={v}' for k, v in zip(('最多重试', '操作', '其他')[:size], refs, strict=True))
                self.source.write_text(text.replace('最多重试, 操作=块', fields))
                result = read_project(self.source, self.source.parent)
                expected = [] if refs == ('最多重试', '块') else ['invalid_syntax_rule']
                self.assertEqual([d.code for d in result.diagnostics], expected, refs)
                self.assertIsNone(result.pending)

    def test_four_forms_reach_the_same_nine_prefixes(self):
        self.expanded.write_text(as_functions(self.read(self.source)))
        self.assertNotIn('syntax 重试写法', self.expanded.read_text())
        loop = self.bind(EXAMPLES / 'retry/cases/orders.al')
        forms = [(self.bind(self.operation), '具名'), (self.bind(self.source), '局部'),
                 (self.bind(self.expanded), '局部')]
        prefixes = set()
        for stream in product('TSD', repeat=4):
            self.check_run(simulate(loop, '查询订单', (6, 3), stream), stream, loop=True)
            for info, entry in forms:
                run = simulate(info, entry, (6, 3), stream)
                self.check_run(run, stream)
                prefixes.add(tuple(e.response for e in run.events))
        self.assertEqual(len(prefixes), 9)

    def test_one_reply_at_a_time_and_fresh_function_session(self):
        self.expanded.write_text(as_functions(self.read(self.source)))
        snap = capture(self.expanded, externals=(CLIENT,), timeout_field='超时')
        for stream in ('TS', 'TTTS'):
            def reply(request, stream=stream):
                self.assertEqual(request.arguments, (('月份', 6),))
                n = request.number
                return Supplement('block', n, '原题', stream[n-1], request.operation, request.span, request.call_span, n)

            info = self.bind(self.source)
            active = simulate(info, '局部', (6, 3), (), on_input=reply)
            self.check_run(active, stream)
            self.assertEqual(active.events, simulate(self.bind(self.source), '局部', (6, 3), stream).events)
            with start(snap) as session:
                point = session.begin('局部', args=(6, 3))
                for i, code in enumerate(stream, 1):
                    self.assertEqual(point.request.number, i)
                    point = session.reply(point, code, origin='原题')
                self.check_run(point.simulation, stream)
            with start(snap) as cold:
                self.check_run(cold.inquire('局部', args=(6, 3), responses=stream).simulation, stream)

    def test_original_use_and_transform_remain_locatable(self):
        report = json.loads(subprocess.check_output([sys.executable, '-B', '-m', 'amoeba_cli', 'read',
                                                      self.source, '--root', self.source.parent, '--json'], timeout=15))
        use, = [e for step in report['steps'] for e in step.get('expansions', ())]
        text = self.source.read_text()

        def original(key):
            span = use[key]
            self.assertEqual(span['source'], str(self.source))
            return text[span['start']:span['end']]

        self.assertEqual(original('call'), '超时重试(最多重试=读取预算())')
        self.assertTrue(original('rule').startswith('展开('))
        self.assertEqual(original('result'), '客户端.查询(月份=当前月份)')
        self.assertIn(original('result'), original('block'))
        info = self.bind(self.source)
        stopped = simulate(info, '局部', (6, 3), 'T')
        self.assertEqual((stopped.error.code, stopped.next_request), ('responses_exhausted', 2))
        self.assertEqual(stopped.error.span, stopped.events[0].span)
        self.assertEqual(stopped.error.span.start, use['result']['start'])
        self.source.write_text(text.replace('操作=块', '另一个键=块'))
        edited = self.read(self.source)
        self.assertNotEqual(edited.version, report['version'])
        changed = analyze(edited.program, Environment(edited.version, frozenset({CLIENT}), frozenset({'超时'})))
        self.assertIn('unknown_argument', [d.code for d in changed.diagnostics])
        self.source.write_text(text.replace('syntax 重试写法() {', '').rstrip()[:-1])
        self.assertTrue(read_project(self.source, self.source.parent).diagnostics)

    def test_eager_argument_reuse_and_budget_edits(self):
        original = self.operation.read_text()
        self.operation.write_text(original.replace('操作=查询本月订单)', '操作=查询本月订单())'))
        bad = simulate(self.bind(self.operation), '具名', (6, 3), 'TS')
        self.assertEqual((bad.error.code, bad.remaining), ('not_callable', ('S',)))
        self.assertEqual(self.operation.read_text()[bad.error.span.start:bad.error.span.end], '查询本月订单()')
        cached = original.replace('订单 = 超时重试', '首次 = 查询本月订单()\n\t复用(){return 首次}\n\t订单 = 超时重试')
        self.operation.write_text(cached.replace('操作=查询本月订单)', '操作=复用)'))
        same = self.bind(self.operation)
        self.operation.write_text(original.replace('剩余次数 > 0', '剩余次数 > 1'))
        short = self.bind(self.source)
        self.operation.write_text(original)
        correct = self.bind(self.source)
        self.assertEqual(simulate(short, '局部', (6, 0), 'TTTS').result,
                         simulate(correct, '局部', (6, 0), 'TTTS').result)
        counts = [0, 0]
        for stream in product('TSD', repeat=4):
            expected = simulate(correct, '局部', (6, 3), stream)
            for i, other in enumerate((simulate(same, '具名', (6, 3), stream), simulate(short, '局部', (6, 3), stream))):
                self.assertIsNone(other.error)
                counts[i] += other.remaining != expected.remaining
        self.assertEqual(counts, [27, 3])
        self.assertEqual(simulate(correct, '局部', (6, 3), 'TTTS').result['订单'], 'S')
        self.assertEqual(simulate(short, '局部', (6, 3), 'TTTS').result['订单'], 'T')
