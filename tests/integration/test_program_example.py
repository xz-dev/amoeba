import json
import subprocess
import sys
import unittest
from hashlib import sha256
from pathlib import Path

from amoeba_core import simulate
from amoeba_core.quotation import quote
from amoeba_frontend import parse
from amoeba_session import capture

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'examples/retry/cases/orders.al'
PROCESSOR = ROOT / 'examples/program/orders.al'


class ProgramExample(unittest.TestCase):
    def invoke(self, *args, error=None):
        run = subprocess.run([sys.executable, '-B', 'examples/program/orders.py', *args], cwd=ROOT,
                             capture_output=True, encoding='utf-8', check=False)
        if error:
            self.assertNotEqual(run.returncode, 0)
            self.assertIn(error, run.stderr)
            self.assertEqual(run.stdout, '')
            return
        self.assertEqual(run.returncode, 0, run.stderr)
        return json.loads(run.stdout)

    def test_preview_adopt_then_simulate(self):
        before = SOURCE.read_bytes()
        self.assertEqual(sha256(before).hexdigest(), '5cf2784eb1c646193b5d335337a55ecca72b2b9a6435a75c480998ddea31b610')
        report = self.invoke()
        baseline, candidate = report['baseline'], report['candidate']
        self.assertNotEqual(baseline, candidate)
        self.assertEqual(report['processor'], capture(PROCESSOR, root=ROOT).version)
        self.assertNotIn('adopted', report)
        self.assertNotIn('simulation', report)

        def span(start, end):
            return {'source': str(SOURCE), 'start': start, 'end': end}

        view = report['view']
        self.assertEqual(view['首次'], view['再次'])
        self.assertEqual(report['definition'], dict(id=view['首次'], **span(70, 231)))
        use, = view['使用处']
        self.assertEqual(report['uses'], [dict(id=use, **span(43, 66))])
        self.assertEqual(report['origins'], [[span(0, 155), span(0, 155)], [span(155, 156), span(181, 182)],
                                             [span(156, 232), span(156, 232)]])
        functions = [span(0, before.decode().index('\n\n')), span(70, 231)]
        self.assertEqual(report['recheck'], [[v, fn] for v in (baseline, candidate) for fn in functions])
        changes = [line for line in report['diff'].splitlines()[2:] if line.startswith(('-', '+'))]
        self.assertEqual(changes, ['-    while 结果.超时 ∧ 剩余次数 > 0 {', '+    while 结果.超时 ∧ 剩余次数 > 1 {'])

        self.invoke('--simulate', error='需要 --adopt')
        self.invoke('--adopt', candidate[:-1], error='候选版本不符')
        adopted = self.invoke('--adopt', candidate)
        self.assertEqual(adopted, dict(report, adopted=candidate))
        compared = self.invoke('--adopt', candidate, '--simulate')
        simulations = compared.pop('simulation')
        self.assertEqual(compared, adopted)
        for version, budget in (('baseline', 4), ('candidate', 3)):
            for responses in ('TS', 'TTTS', 'TTTT'):
                consumed = responses[:budget]
                events = [{'name': '客户端.查询', 'args': {'月份': 6}, 'response': r} for r in consumed]
                self.assertEqual(simulations[version][responses], {
                    'result': consumed[-1], 'events': events, 'remaining': list(responses[budget:]),
                })
        self.assertEqual(SOURCE.read_bytes(), before)

    def test_assignment_neither_installs_syntax_nor_captures_quoted_name(self):
        invalid = '后继() { return 1 § 2 }'
        before = parse(invalid, '后继.al')
        self.assertTrue(before[1])
        original = capture(SOURCE, externals=('客户端.查询',), timeout_field='超时')
        data = quote(original.analysis(), length=len(original.read(SOURCE).decode()))
        processor = capture(PROCESSOR, root=ROOT)
        shadow = processor.with_source(processor.read(PROCESSOR) + '\n查询订单() { omit }\n'.encode())
        run = simulate(shadow.analysis(), '查看', (data.graph, data.names.index('查询订单')), ())
        self.assertIsNone(run.error)
        self.assertIsNone(run.pending)
        self.assertEqual(run.events, ())
        self.assertEqual(run.result['首次'], run.result['再次'])
        self.assertEqual(data.graph.sources[run.result['首次']], original.analysis().definition('查询订单').span)
        self.assertEqual(parse(invalid, '后继.al'), before)
