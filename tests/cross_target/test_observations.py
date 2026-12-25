"""Cross-check the trusted retry fixture, including a deliberate semantic mutation."""

from hashlib import sha256
import json
import platform
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from amoeba_core import analyze
from amoeba_frontend import parse
from amoeba_mermaid import graph
from amoeba_sdk import Binary, Environment, Field
from emitted_graph import check_emitted


ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / 'examples/retry/cases'
SOURCE = (FIXTURES / 'orders.al').read_text(encoding='utf-8')
CASES = json.loads((FIXTURES / 'cases.json').read_text(encoding='utf-8'))
PIN = (ROOT / 'tests/toolchain/lean/lean-toolchain').read_text().strip()
LEAN = (Path(os.environ.get('ELAN_HOME', Path.home() / '.elan')).resolve()
        / 'toolchains' / PIN.replace('/', '--').replace(':', '---') / 'bin/lean')


def compare(left, right):
    for key in ('snapshot', 'entry', 'scope', 'input_sha256', 'inputs', 'counted', 'count', 'result'):
        if left[key] != right[key]:
            raise ValueError(f'{key}: {left[key]} != {right[key]}')


def check_path(flow, trace):
    """Walk the exported graph's source operations with the observed responses."""
    node = flow.nodes[0]
    i = 0
    current = budget = None
    for _ in range((len(trace['events']) + 1) * len(flow.nodes)):
        condition = None
        if node.kind == 'tail_call':
            budget = next(arg.value for key, arg in zip(node.operation.keys, node.operation.args)
                          if key.name == '超时最多重试')
        elif node.kind == 'call':
            if i == len(trace['events']) and trace['error'] == 'responses_exhausted':
                return [node.span.start, node.span.end] == trace['span'] and trace['next_request'] == i + 1
            name, start, end, current = trace['events'][i]
            if (node.operation.name, node.span.start, node.span.end) != (name, start, end):
                return False
            i += 1
        elif node.kind == 'test':
            match node.operation:
                case Field(name='超时'):
                    condition = current == 'T'
                case Binary(operator='>', right=limit):
                    condition = budget > limit.value
                case _:
                    raise ValueError(node.label)
        elif node.kind == 'assign' and isinstance(node.operation.value, Binary):
            budget -= node.operation.value.right.value
        elif node.kind == 'return':
            return current == trace['result'] and i == len(trace['events'])
        edge, = [e for e in flow.edges if e.source == node.id and e.condition is condition]
        node = flow.nodes[edge.target]
    return False


class JointChecks(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory(dir='/var/tmp')))

    def generate(self, case, *, mutant=False):
        source = self.work / 'orders.al'
        text = SOURCE.replace('超时最多重试=3)', f"超时最多重试={case['budget']})")
        if mutant:
            text = text.replace('> 0', '> 1')
        source.write_text(text, encoding='utf-8')
        inputs = {'args': [6], 'responses': case['responses']}
        scenario = self.work / 'scenario.json'
        scenario.write_text(json.dumps(inputs), encoding='utf-8')
        common = [str(source), '--entry', '本月订单', '--external', '客户端.查询', '--timeout-field', '超时']
        cli = [sys.executable, '-B', '-m', 'amoeba_cli', '--json']
        sim = subprocess.run([*cli, 'simulate', *common, '--scenario', str(scenario)],
                             capture_output=True, text=True, timeout=15)
        self.assertEqual(sim.returncode, 1 if case['error'] else 0, sim.stderr)
        reports = {'reference': json.loads(sim.stdout)}
        for target, extension in [('python', 'py'), ('lean', 'lean'), ('mermaid', 'mmd')]:
            out = self.work / f'Generated.{extension}'
            cmd = [*cli, 'generate', *common, '--target', target, '--out', str(out)]
            report = json.loads(subprocess.check_output(cmd, timeout=15))
            self.assertTrue(report['origins'])
            self.assertEqual(report['relation'], 'generation_source')
            self.assertEqual(report['unit'], 'unicode-codepoints')
            self.assertEqual(report['real_observation'], 'not_observed')
            self.assertNotIn('events', report)
            self.assertEqual(report['target_tool'], 'not_invoked')
            self.assertTrue(report['generator_version'])
            report['inputs'] = json.loads(scenario.read_text(encoding='utf-8'))
            report['input_sha256'] = sha256(json.dumps(report['inputs'], sort_keys=True).encode()).hexdigest()
            reports[target] = report
        self.assertEqual(len({r['snapshot'] for r in reports.values()}), 1)
        return reports

    def observe(self, reports):
        reference = reports['reference']
        reference['count'] = reference['completed']
        for target in ('python', 'lean', 'mermaid'):
            item = reports[target]
            for key in ('snapshot', 'entry', 'scope', 'input_sha256'):
                self.assertEqual(item[key], reference[key], key)
            self.assertEqual(sha256(Path(item['source']).read_bytes()).hexdigest(), item['source_sha256'])
            self.assertEqual(sha256(Path(item['output']).read_bytes()).hexdigest(), item['output_sha256'])
        py = reports['python']
        trace = json.loads(subprocess.check_output(
            [sys.executable, '-IBS', py['output']], input=json.dumps(py['inputs']),
            text=True, timeout=10,
        ))
        py.update(target_tool=platform.python_version(), count=len(trace['events']), result=trace['result'])
        compare(py, reference)
        self.assertEqual(trace['error'], reference.get('error'))
        diagram = reports['mermaid']
        text = Path(diagram['source']).read_text(encoding='utf-8')
        program, errors = parse(text, diagram['source'])
        self.assertFalse(errors)
        env = Environment(diagram['snapshot'], frozenset({'客户端.查询'}), frozenset({'超时'}))
        flow = graph(analyze(program, env), diagram['entry'])
        check_emitted(Path(diagram['output']), flow)
        self.assertTrue(check_path(flow, trace))
        if trace['error']:
            return trace  # No total-response comparison for a missing input.

        lean = reports['lean']
        responses = lean['inputs']['responses']
        branches = ''.join(f'| {i} => .{response}\n' for i, response in enumerate(responses))
        probe = 'import Generated\nopen Amoeba\ndef stream : Nat → Response\n' + branches
        probe += '| _ => .D\n#eval entry stream\n'
        env = {'LEAN_PATH': str(self.work), 'TMPDIR': str(self.work)}
        subprocess.run([LEAN, '-o', 'Generated.olean', lean['output']], cwd=self.work,
                       env=env, check=True, timeout=30)
        output = subprocess.check_output([LEAN, '--stdin'], input=probe, text=True,
                                         cwd=self.work, env=env, timeout=30)
        result, count = output.strip().removeprefix('(Amoeba.Response.').removesuffix(')').split(', ')
        lean.update(target_tool=subprocess.check_output([LEAN, '--version'], text=True).strip(),
                    count=int(count), result=result)
        self.assertLessEqual(lean['count'], len(responses))
        compare(py, lean)
        return trace

    def test_equal_numbers_are_not_equal_observations(self):
        reports = self.generate(CASES[1])
        trace = self.observe(reports)
        self.assertEqual(trace['consumed'], ['T', 'S'])
        py, lean = reports['python'], reports['lean']
        self.assertEqual((py['count'], lean['count']), (2, 2))
        for key, value in [('counted', 'physical_sends'), ('snapshot', 'old'), ('entry', 'other')]:
            with self.assertRaisesRegex(ValueError, key):
                compare(py, {**lean, key: value})

    def test_missing_or_relabelled_artifact_is_not_evidence(self):
        reports = self.generate(CASES[1])
        diagram = reports['mermaid']
        path = Path(diagram['output'])
        original = path.read_text(encoding='utf-8')
        path.unlink()
        with self.assertRaises(FileNotFoundError):
            self.observe(reports)
        path.write_text(original.replace('|true|', '|false|', 1), encoding='utf-8')
        with self.assertRaises(AssertionError):
            self.observe(reports)
        diagram['output_sha256'] = sha256(path.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError, 'edge mismatch'):
            self.observe(reports)

    def test_exhaustion_is_not_a_second_completion(self):
        reports = self.generate(CASES[5])
        trace = self.observe(reports)
        self.assertEqual((reports['python']['count'], trace['next_request']), (1, 2))
        self.assertNotIn('count', reports['lean'])

    def test_mutant_is_not_saved_by_target_agreement(self):
        case = CASES[3]
        reports = self.generate(case, mutant=True)
        trace = self.observe(reports)
        self.assertEqual((trace['result'], trace['remaining']), ('T', ['S']))
        self.assertNotEqual(trace['result'], case['result'])
        self.assertNotEqual(trace['consumed'], case['consumed'])
        diagram = reports['mermaid']
        lines = Path(diagram['output']).read_text().splitlines()
        origin, = [o for o in diagram['origins'] if '> 1' in lines[o['output_line'] - 1]]
        self.assertEqual(origin['line'], 9)
        self.assertEqual((reports['lean']['result'], reports['lean']['count']), ('T', 3))
