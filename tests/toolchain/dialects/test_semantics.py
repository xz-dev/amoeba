"""Run the same consumer in each installed dialect. No reader-specific execution hooks."""

import json
import os
import subprocess
import sys
import unittest
from dataclasses import replace
from importlib.util import find_spec
from itertools import product
from pathlib import Path

import amoeba_lean
import amoeba_mermaid
import amoeba_python
from amoeba_core import analyze, simulate
from amoeba_core.flow import program_flow
from amoeba_mermaid.pages import render_page
from amoeba_sdk import Call, Function, Literal, Name, Record, Return, Span, Unsupported
from amoeba_tools.document import select
from amoeba_tools.recheck import Rechecks

CASES = {
    'python': ('amoeba-example-python:same', None, 'def choose(result, fallback):\n    {}return fallback\n',
               'result?\n    '),
    'c': ('amoeba-example-c:same', 'amoeba-frontend:parse',
          'Result choose(Result result, Result fallback) {{ {}return fallback; }}', 'result?; '),
    'factory': ('amoeba-frontend:factory', None, 'choose(result, fallback) {{ {}return fallback }}',
                'if result.failed { return result } '),
}


def probe(view, failed, other_failed):
    # The public simulator takes scalar inputs. Construct both records in the
    # program, not as host dictionaries. The synthetic caller owns no source text.
    site = Span(view.source, len(view.text), len(view.text))

    def record(flag, number):
        return Record(site, ((Name(site, 'failed'), Literal(site, flag)),
                             (Name(site, 'value'), Literal(site, number))))

    call = Call(site, 'choose', (record(failed, 7), record(other_failed, 29)),
                (Name(site, 'result'), Name(site, 'fallback')))
    caller = Function(site, 'probe', (), (Return(site, call),))
    program = view.analysis.program
    info = analyze(replace(program, functions=(*program.functions, caller)), view.analysis.environment)
    if info.diagnostics:
        raise AssertionError(info.diagnostics)
    return simulate(info, 'probe', (), 'SD')


def control(view):
    flow = program_flow(view.analysis, 'choose')
    guard, last = view.analysis.definition('choose').body
    labels = []
    for point in flow.control_points:
        label = point.kind
        if point.kind == 'branch':
            label += f' {guard.condition.owner.name}.{guard.condition.name}'
        elif point.kind == 'return':
            label += ' ' + (last if point.span == last.span else guard.body[0]).value.name
        elif point.reason:
            label += ' ' + point.reason
        labels.append(label)
    return render_page(flow.control, labels=dict(enumerate(labels)), edge_labels=dict(enumerate(flow.control_edges)))


class Semantics(unittest.TestCase):
    def setUp(self):
        self.case = os.environ['AMOEBA_CASE']
        name, base, self.template, self.guard = CASES[self.case]
        self.service = select(name, base)
        if self.case == 'python':
            for module in ('amoeba_frontend', 'amoeba_cli', 'lark', 'personal_c'):
                self.assertIsNone(find_spec(module))

    def inspect(self, guard):
        view = self.service.inspect(self.template.format(guard), 'choose')
        self.assertFalse(view.diagnostics)
        return view

    def test_original_edit_and_undo(self):
        cache = Rechecks(verify=True)
        original = self.inspect(self.guard)
        for guard in (self.guard, self.guard.replace('result', 'fallback'), self.guard):
            view = self.inspect(guard)
            self.assertEqual(view.version == original.version, guard == self.guard)
            diagram = cache.compute('control', view.analysis, lambda v=view: control(v))
            receiver = 'result' if guard == self.guard else 'fallback'
            self.assertIn(f'branch {receiver}．failed', diagram)
            self.assertIn(f'点4 return {receiver}', diagram)
            self.assertIn('点5 return fallback', diagram)
            for first, second in product((False, True), repeat=2):
                run = cache.compute('choose', (view.analysis, first, second),
                                    lambda v=view, a=first, b=second: probe(v, a, b))
                self.assertFalse(run.error or run.pending or run.events)
                self.assertEqual(run.remaining, ('S', 'D'))
                expected = (True, 7) if first and guard == self.guard else (second, 29)
                self.assertIs(run.result['failed'], expected[0])
                self.assertEqual(run.result['value'], expected[1])
        self.assertEqual((cache.hits, cache.verified, cache.recomputed), (5, 5, 10))

    def test_control_graph_and_direct_generator_limits(self):
        view = self.inspect(self.guard)
        flow = program_flow(view.analysis, 'choose')
        self.assertEqual([p.kind for p in flow.control_points],
                         ['entry', 'function', 'failure', 'branch', 'return', 'return'])
        self.assertEqual(flow.control_points[2].reason, 'field_access')
        self.assertCountEqual([(edge.source, edge.target, flow.control_edges[edge.id]) for edge in flow.control.edges],
                              [(0, 1, 'next'), (1, 2, 'failure'), (1, 3, 'next'), (3, 4, 'true'), (3, 5, 'false')])
        guard = 'result.failed' if self.case == 'factory' else self.guard.strip()
        early = 'return result' if self.case == 'factory' else guard
        expected = [guard, guard, early, 'return fallback' + (';' if self.case == 'c' else '')]
        for i, fragment in enumerate(expected, 2):
            point = flow.control_points[i]
            self.assertEqual(view.text[point.span.start:point.span.end], fragment)
            self.assertEqual(flow.control.sources[i], point.span)
        diagram = control(view)
        for line in ('n3 -->|"边3 条件1 true"| n4', 'n3 -->|"边4 条件2 false"| n5'):
            self.assertIn(line, diagram)
        Path('control.mmd').write_text(diagram, encoding='utf-8')
        # A graph projection does not imply direct compilation of record guards.
        for target, fragment in [(amoeba_python, guard), (amoeba_lean, view.text.strip()),
                                 (amoeba_mermaid, self.guard.strip())]:
            with self.subTest(target=target.__name__), self.assertRaises(Unsupported) as refused:
                target.generate(view.analysis, 'choose')
            span = refused.exception.span
            self.assertEqual(view.text[span.start:span.end], fragment)

    def test_direct_targets_on_an_unguarded_return(self):
        cache = Rechecks(verify=True)
        for name in ('fallback', 'result', 'fallback'):
            source = self.template.format('').replace('return fallback', 'return ' + name)
            view = self.service.inspect(source, 'choose')
            self.assertFalse(view.diagnostics)
            for target in (amoeba_python, amoeba_mermaid):
                artifact = cache.compute(target.__name__, (view.analysis, 'choose'),
                                         lambda t=target, v=view: t.generate(v.analysis, 'choose'))
                self.assertTrue(any(source[s.start:s.end].startswith('return ' + name) for _, s in artifact.origins))
                if target is amoeba_python:
                    args = [{'failed': True, 'value': 7}, {'failed': False, 'value': 29}]
                    inputs = json.dumps({'args': args, 'responses': ['S', 'D']}).encode()
                    run = subprocess.run([sys.executable, '-IBS', '-c', artifact.text], capture_output=True,
                                         input=inputs, check=True, timeout=10)
                    report = json.loads(run.stdout)
                    self.assertEqual(report['result'], args[1 if name == 'fallback' else 0])
                    self.assertEqual(report['result'], probe(view, True, False).result)
                    self.assertEqual((report['error'], report['events'], report['remaining']), (None, [], ['S', 'D']))
                else:
                    self.assertIn('return ' + name, artifact.text)
                    Path('direct.mmd').write_text(artifact.text, encoding='utf-8')
        self.assertEqual((cache.hits, cache.verified, cache.recomputed), (2, 2, 4))
