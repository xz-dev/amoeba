"""3.9 checks the text model. 5.8 also probes the actual request boundary."""

import json
import runpy
import unittest
from difflib import SequenceMatcher
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from trace import Trace

from amoeba_core import analyze, simulate
from amoeba_evidence import inspect
from amoeba_frontend import parse
from amoeba_sdk import Environment, Literal, Record, Sequence

MODEL = Path(__file__).resolve().parents[2] / 'self/response_cursor.al'
EXPECTED = {
    'R1': {'已返回': 2, '剩余项数': 1, '结果': {'超时': False, '成功': True, '拒绝': False}},
    'R5': {'已返回': 1, '剩余项数': 0, '缺第': 2},
}


class CursorModel(unittest.TestCase):
    def evaluate(self, text, samples=None):
        program, errors = parse(text, str(MODEL))
        self.assertFalse(errors)
        analysis = analyze(program, Environment('v'))
        self.assertFalse(analysis.diagnostics)
        if samples is not None:
            examples = {fn.name: fn for fn in program.functions}
            for entry in EXPECTED:
                self.check_inputs(examples[entry], samples[entry])
        results = {}
        for entry in EXPECTED:
            run = simulate(analysis, entry, [], ['D'])
            self.assertIsNone(run.error, entry)
            self.assertEqual(run.events, (), entry)
            self.assertEqual(run.remaining, ('D',), entry)
            results[entry] = run.result
        return results

    def check_inputs(self, fn, case):
        flags = {'T': '超时', 'S': '成功', 'D': '拒绝'}
        values = {}
        for statement in fn.body[:-1]:
            self.assertIsInstance(statement.value, Record)
            fields = statement.value.fields
            self.assertTrue(all(isinstance(v, Literal) and type(v.value) is bool for _, v in fields))
            values[statement.target.name] = {k.name: v.value for k, v in fields}
        call = fn.body[-1].value
        args = {key.name: arg for key, arg in zip(call.keys, call.args, strict=True)}
        self.assertIsInstance(args['预算'], Literal)
        self.assertEqual(args['预算'].value, case['budget'])
        self.assertIsInstance(args['响应序列'], Sequence)
        self.assertEqual([values[item.name] for item in args['响应序列'].items],
                         [{name: code == response for code, name in flags.items()} for response in case['responses']])

    def test_unused_response_still_belongs_to_the_input(self):
        text = MODEL.read_text().replace('[超时, 成功, 拒绝]', '[超时, 成功, 成功]')
        self.assertEqual(self.evaluate(text), EXPECTED)
        program, _ = parse(text, str(MODEL))
        with self.assertRaises(AssertionError):
            self.check_inputs(next(f for f in program.functions if f.name == 'R1'),
                              {'budget': 3, 'responses': ['T', 'S', 'D']})

    def test_returned_counts_change_at_cursor_boundary_and_recover(self):
        source = MODEL.read_text(encoding='utf-8')
        self.assertEqual(self.evaluate(source), EXPECTED)

        boundary = '位置 > 状态.已返回'
        self.assertEqual(source.count(boundary), 1)
        mutated = self.evaluate(source.replace(boundary, '位置 ≥ 状态.已返回'))
        self.assertEqual(mutated['R1'], {**EXPECTED['R1'], '已返回': 3, '剩余项数': 0})
        self.assertEqual(mutated['R5'], {'已返回': 2, '剩余项数': 0, '缺第': 3})
        self.assertEqual(self.evaluate(source), EXPECTED)

    def test_bound_cursor_hits_overcount_and_restoration(self):
        rows = self.observations()
        self.assertEqual([row['case'] for row in rows], ['R1', 'R5'])
        self.assertEqual([row['actual'] for row in rows], [2, 1])
        self.assertEqual([len(row['hits']) for row in rows], [2, 4])

    def observations(self, *, collect_only=False):
        rows = []
        work = Path(self.enterContext(TemporaryDirectory(dir='/var/tmp')))
        package = Path(simulate.__code__.co_filename)
        raw = package.read_bytes()
        mapping = MODEL.with_suffix('.json')
        cases = MODEL.parents[1] / 'examples/retry/cases'
        orders = (cases / 'orders.al').read_bytes()
        program, errors = parse(orders.decode(), 'orders.al')
        self.assertFalse(errors)
        info = analyze(program, Environment(sha256(orders).hexdigest(), frozenset({'客户端.查询'}), frozenset({'超时'})))
        self.assertFalse(info.diagnostics)
        samples = {c['id']: c for c in json.loads((cases / 'cases.json').read_bytes())}
        model = self.evaluate(MODEL.read_text(), samples)

        def check(implementation, entry, *, overcount=False):
            source = Path(implementation.__code__.co_filename)
            code = source.read_bytes()
            binding = inspect(mapping, source.parent, model=MODEL)
            self.assertEqual(binding['links'][0]['definition'], '下一项')
            self.assertEqual({r['sha256'] for r in binding['regions']}, {sha256(code).hexdigest()})
            case = samples[entry]
            self.assertEqual(case['budget'], 3)
            inputs = {'entry': '本月订单', 'args': [6], 'responses': case['responses']}
            tracer = Trace(count=True, trace=False)

            def invoke():
                run = implementation(info, **inputs)
                return run, run.next_request

            result, missing = tracer.runfunc(invoke)
            lines = {r['id']: code[:r['end']].count(b'\n') + 1 for r in binding['regions']}
            executed = {line for (filename, line) in tracer.counts if filename == str(source)}
            hits = [key for key, line in lines.items() if line in executed]
            if implementation is simulate:
                rows.append({'case': entry, 'kind': 'normal' if entry == 'R1' else 'boundary',
                             'input': dict(inputs, program=info.environment.version),
                             'model': model[entry]['已返回'], 'actual': len(result.events),
                             'expectation_source': 'examples/retry/cases/cases.json',
                             'expected': len(case['consumed']), 'hits': [lines[key] for key in hits],
                             'implementation': sha256(code).hexdigest()})
                if collect_only:
                    return None
            changed_hits = {}
            if code != raw:
                current = code.decode().splitlines()
                diff = SequenceMatcher(None, raw.decode().splitlines(), current, autojunk=False)
                for tag, _, _, start, end in diff.get_opcodes():
                    if tag in ('insert', 'replace'):
                        for i in range(start, end):
                            if i + 1 in executed:
                                changed_hits[i + 1] = current[i].strip()

            common = {'binding': binding['binding'], 'target': 0, 'entry': 'amoeba_core.simulate',
                      'input': json.dumps(dict(inputs, program=info.environment.version), sort_keys=True)}
            run = dict(common, kind='observation', source=str(source), probe='len(Simulation.events)',
                       hits=hits, output=str(len(result.events)))
            rule = dict(common, kind='expectation', source=f'hand count: {entry}', expected=str(EXPECTED[entry]['已返回']))
            records, confirmations = [], []
            for row in (run, rule):
                path = work / (row['kind'] + '.json')
                path.write_text(json.dumps(row))
                records.append(path)
                confirmations.append(sha256(path.read_bytes()).hexdigest())
            report = inspect(mapping, source.parent, model=MODEL, records=records, confirmations=confirmations)
            link = report['links'][0]
            summary = (f"{entry} · {source} {sha256(code).hexdigest()[:12]} · {link['definition']} "
                       f"[{link['start']}, {link['end']}) · {report['review']['status']}\n"
                       f"  已返回：手算 {rule['expected']}，模型 {model[entry]['已返回']}，实际 {run['output']}；"
                       f"命中：{', '.join(f'{key}:{lines[key]}' for key in hits)}")
            for number, statement in changed_hits.items():
                summary += f'\n  本次变动且命中：{source}:{number} · {statement}'
            if __name__ == '__main__':
                print(summary)

            self.assertEqual(report['review']['status'], 'counterexample' if overcount else 'supported', summary)
            self.assertEqual(model[entry], EXPECTED[entry], summary)
            self.assertEqual(report['records'][0]['coverage']['耗尽'], 'observed' if entry == 'R5' else 'unknown')
            self.assertEqual(link['checks'], confirmations)
            self.assertEqual(hits, ['取值', '记入'] + (['耗尽', '缺项序号'] if entry == 'R5' else []))
            self.assertEqual(result.result, case['result'])
            self.assertEqual(result.error.code if result.error else None, case['error'])
            self.assertEqual(list(result.remaining), case['remaining'])
            self.assertEqual(len(result.remaining), model[entry]['剩余项数'])
            if overcount:
                self.assertIn('events.append(events[-1])', changed_hits.values())
                self.assertEqual((len(result.events), missing), (2, 3))
                self.assertEqual([e.response for e in result.events], ['T', 'T'])
            else:
                self.assertFalse(changed_hits)
                self.assertEqual([e.response for e in result.events], case['consumed'])
                self.assertEqual(missing, model[entry].get('缺第'))
                self.assertEqual(len(result.events), model[entry]['已返回'])
            return report['binding']

        for entry in EXPECTED:
            check(simulate, entry)
        if collect_only:
            return rows
        copy = work / 'copy' / 'simulation.py'
        copy.parent.mkdir()
        stop = b"\n            raise _Stop(node, 'responses_exhausted')"
        self.assertEqual(raw.count(stop), 1)
        bad = raw.replace(stop, b'\n            if events:\n                events.append(events[-1])' + stop)
        versions = []
        for text in (raw, bad, raw):
            copy.write_bytes(text)
            implementation = runpy.run_path(str(copy), run_name='amoeba_core._trial')['simulate']
            check(implementation, 'R1')
            versions.append(check(implementation, 'R5', overcount=text == bad))
        self.assertNotEqual(versions[0], versions[1])
        self.assertEqual(versions[0], versions[2])
        return rows

    def test_repeated_empty_reads_do_not_advance_or_affect_another_cursor(self):
        text = MODEL.read_text() + '''
        两个游标() {
            甲 = 响应游标(响应序列=[])
            乙 = 响应游标(响应序列=[7, 9])
            return [甲.下一项(), 乙.下一项(), 甲.下一项(), 乙.下一项()]
        }'''
        program, errors = parse(text, str(MODEL))
        self.assertFalse(errors)
        run = simulate(analyze(program, Environment('v')), '两个游标', [], [])
        exhausted = {'耗尽': True, '缺第': 1}
        self.assertEqual(run.result, [exhausted, {'耗尽': False, '值': 7},
                                      exhausted, {'耗尽': False, '值': 9}])


def observations():
    check = CursorModel()
    try:
        return check.observations(collect_only=True)
    finally:
        check.doCleanups()


if __name__ == '__main__':
    unittest.main()
