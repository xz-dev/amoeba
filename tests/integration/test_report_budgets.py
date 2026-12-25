from dataclasses import replace
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from amoeba_core import analyze
from amoeba_core.flow import program_flow
from amoeba_frontend import parse
from amoeba_graph_edit import adopt, fold_bindings, preview
from amoeba_recheck import Rechecks
from amoeba_replay import replay
from amoeba_sdk import Environment
from amoeba_session import capture


ORDERS = Path(__file__).resolve().parents[2] / 'examples/retry/cases/orders.al'
RESPONSES = tuple(product('TSD', repeat=4))


class ReportBudgets(unittest.TestCase):
    def test_both_report_budgets_against_independent_four_response_expectations(self):
        with TemporaryDirectory(dir='/var/tmp') as directory:
            root = Path(directory)
            original = ORDERS.read_text(encoding='utf-8')
            loop = original[original.index('查询订单(月份, 超时最多重试) {'):]
            call = '(当前月份) { return 查询订单(月份=当前月份, 超时最多重试=3) }\n'
            daily, monthly = '日报' + call, '月报' + call
            source = root / 'reports.al'
            source.write_text(daily + monthly + loop, encoding='utf-8')
            baseline = {'reports.al': sha256(source.read_bytes()).hexdigest()}

            cases = {}
            expected = {}
            decisions = {
                '日报': ('保持', '日报不动，仍查原月份。'),
                '月报': ('改动', '只把月报的超时重试从三次降为一次。'),
            }
            requirements = {'日报': 3, '月报': 1}
            for entry, budget in requirements.items():
                for stream in RESPONSES:
                    name = f'{entry}-{"".join(stream)}'
                    cases[name] = {'entry': entry, 'args': [6], 'responses': list(stream)}
                    attempts = next((i for i, response in enumerate(stream[:budget + 1], 1)
                                     if response != 'T'), budget + 1)
                    expected[name] = {
                        'result': stream[attempts - 1],
                        'events': [
                            {'name': '客户端.查询', 'args': {'月份': 6}, 'response': response}
                            for response in stream[:attempts]
                        ],
                        'remaining': list(stream[attempts:]),
                    }

            question = root / 'question.json'
            question.write_text(json.dumps({
                'origin': 'docs/amoeba-v1-design.md §9.8.1:2056 “只把月报的超时重试从三次降为一次。日报不动，仍查原月份。”',
                'source': 'reports.al', 'baseline': baseline, 'cases': cases,
                'expected': expected, 'preserve': [k for k in cases if k.startswith('日报-')],
            }, ensure_ascii=False), encoding='utf-8')

            pin = sha256(question.read_bytes()).hexdigest()
            cache = Rechecks()
            options = dict(question_sha256=pin, allow_simulation=True, externals=['客户端.查询'], timeout_field='超时')
            fixed = json.loads(question.read_bytes())
            before = source.read_text(encoding='utf-8')
            snapshot = capture(source, externals=options['externals'], timeout_field=options['timeout_field'])
            program, errors = parse(before, str(snapshot.source))
            self.assertFalse(errors)
            env = Environment(fixed['baseline'][source.name], frozenset(options['externals']),
                              frozenset({options['timeout_field']}))
            analysis = analyze(program, env)
            self.assertFalse(analysis.diagnostics)
            entries = ('日报', '月报')
            flow = program_flow(analysis, entries)
            query = analysis.definition('查询订单')
            param = next(p for p in query.params if p.name == '超时最多重试')
            spans = {}
            bindings = {}
            for edge in flow.calls.edges:
                if flow.call_edges[edge.id] != 'binds' or flow.call_points[edge.target].key is not param:
                    continue
                actual = flow.call_points[edge.source]
                self.assertIs(actual.site.target, query)
                entry = actual.site.owner.name
                self.assertNotIn(entry, spans)
                bindings[entry] = edge
                spans[entry] = actual.span
                self.assertEqual(before[actual.span.start:actual.span.end], '3')
                ids = {k for k, case in fixed['cases'].items() if case['entry'] == entry}
                self.assertEqual(ids, {f'{entry}-{"".join(s)}' for s in RESPONSES})
                action, clause = decisions[entry]
                self.assertIn(clause, fixed['origin'])
                self.assertEqual(ids.intersection(fixed['preserve']), ids if action == '保持' else set())
                for k in ids:
                    self.assertEqual(fixed['cases'][k], cases[k])
                    self.assertEqual(fixed['expected'][k], expected[k])
                self.assertEqual(len(fixed['expected'][f'{entry}-TTTT']['events']), requirements[entry] + 1)
            self.assertEqual(spans.keys(), requirements.keys())
            self.assertNotEqual(spans['日报'], spans['月报'])

            authorized = tuple(entry for entry, (action, _) in decisions.items() if action == '改动')
            self.assertEqual(authorized, ('月报',))
            rows = fold_bindings(snapshot, entries)
            budget, = (r for r in rows if r.definition.name == '查询订单' and r.parameter.name == param.name)
            self.assertEqual(budget.version, snapshot.version)
            self.assertIs(budget.parameter, budget.definition.params[1])
            self.assertEqual(len(budget.actuals), 2)
            points = {p.site.owner.name: p for p in budget.actuals}
            self.assertEqual(points.keys(), spans.keys())
            for entry, point in points.items():
                self.assertIs(point.site.target, budget.definition)
                self.assertEqual(point, flow.call_points[bindings[entry].source])
            self.assertEqual(snapshot.read(source), before.encode())
            self.assertEqual(source.read_bytes(), before.encode())

            monthly_edge = bindings['月报']
            rewired = replace(flow.calls, edges=tuple(
                replace(edge, source=bindings['日报'].source) if edge is monthly_edge else edge
                for edge in flow.calls.edges
            ))
            self.assertNotEqual(rewired, flow.calls)
            with self.assertRaises(ValueError):
                adopt(snapshot, rewired)
            self.assertEqual(snapshot.read(source), before.encode())
            self.assertEqual(source.read_bytes(), before.encode())

            draft = preview(snapshot, budget, [(points[authorized[0]], requirements['月报'])])
            changed = monthly.replace('=3', '=1')
            self.assertEqual([line for line in draft.diff.splitlines() if line.startswith(('-月报', '+月报'))],
                             ['-' + monthly.strip(), '+' + changed.strip()])
            self.assertEqual(snapshot.read(source), before.encode())
            revised = adopt(snapshot, draft)
            self.assertNotEqual(revised.version, snapshot.version)
            self.assertEqual(snapshot.read(source), before.encode())
            self.assertEqual(source.read_bytes(), before.encode())

            wrong_copy = before
            for span in spans.values():
                wrong_copy = wrong_copy[:span.start] + str(requirements['月报']) + wrong_copy[span.end:]
            for content, expected_daily_failures in ((wrong_copy.encode(), 9), (revised.read(source), 0)):
                text = content.decode()
                self.assertEqual(text.startswith(daily), expected_daily_failures == 0)
                self.assertTrue(text.endswith('月报(当前月份) { return 查询订单(月份=当前月份, 超时最多重试=1) }\n' + loop))
                candidate = root / 'candidate.al'
                candidate.write_bytes(content)
                report = replay(question, candidate=candidate, **options)
                self.assertEqual(report['required'], 162)
                self.assertEqual(report['checked'], 162)
                self.assertEqual(report['status'], 'counterexample' if expected_daily_failures else 'supported')
                daily_failures = [
                    row for row in report['rows']
                    if row['id'].startswith('日报-') and row['status'] == 'counterexample'
                ]
                monthly_failures = [
                    row for row in report['rows']
                    if row['id'].startswith('月报-') and row['status'] == 'counterexample'
                ]
                self.assertEqual({r['observation']['version'] for r in report['rows']}, {report['snapshot']})
                self.assertEqual(len(report['preserve']), 81)
                self.assertEqual({r['id'] for r in report['rows'] if r.get('preserved') is False},
                                 {row['id'] for row in daily_failures})
                self.assertEqual(len(daily_failures), expected_daily_failures)
                self.assertEqual(len(monthly_failures), 0)
                if expected_daily_failures:
                    self.assertEqual(
                        {row['id'] for row in daily_failures},
                        {f'日报-TT{a}{b}' for a, b in product('TSD', repeat=2)},
                    )
                    wrong = report

            proof = root / 'prior.json'
            def recheck(prior):
                proof.write_text(json.dumps(prior), encoding='utf-8')
                return replay(question, candidate=candidate, derivation=proof, reuse=cache, **options)

            exact = recheck(report)
            self.assertEqual(exact['derivation'], {'status': 'verified', 'gaps': []})
            self.assertEqual(exact['rows'], report['rows'])
            old = recheck(wrong)
            self.assertEqual((old['status'], old['direct_status']), ('pending', 'supported'))
            self.assertIn({'reason': 'premise', 'field': 'snapshot'}, old['derivation']['gaps'])
            missing = recheck(dict(report, rows=report['rows'][81:]))
            self.assertEqual(len(missing['derivation']['gaps']), 81)
            self.assertTrue(all(g['reason'] == 'missing_branch' for g in missing['derivation']['gaps']))
            self.assertEqual(missing['status'], 'pending')

            row, *rest = report['rows']
            for change, reason in [({'expected': 0}, 'premise'), ({'observation': wrong['rows'][0]['observation']}, 'changed_leaf')]:
                mixed = recheck(dict(report, rows=[dict(row, **change), *rest]))
                self.assertEqual(mixed['derivation']['gaps'][0]['reason'], reason)
                self.assertEqual((mixed['status'], mixed['reuse']['recomputed']), ('pending', 0))
            del row['observation']
            self.assertEqual(recheck(report)['derivation']['gaps'][0]['reason'], 'missing_leaf')

            shared_text = ('日报(当前月份) { return 公共查询(当前月份=当前月份) }\n'
                           '月报(当前月份) { return 公共查询(当前月份=当前月份) }\n'
                           '公共查询' + call + loop)
            shared = snapshot.with_source(shared_text.encode())
            rows = fold_bindings(shared, entries)
            common, = (r for r in rows if r.definition.name == '公共查询')
            self.assertCountEqual([p.site.owner.name for p in common.actuals], entries)
            budget, = (r for r in rows if r.definition.name == '查询订单' and r.parameter.name == param.name)
            point, = budget.actuals
            self.assertIs(point.site.owner, common.definition)
            self.assertEqual(shared_text[point.span.start:point.span.end], '3')
            # 两个入口的预算必须同时等于这一个实参，不存在既等于 3 又等于 1 的值。
            with self.assertRaisesRegex(ValueError, '冲突'):
                preview(shared, budget, [(point, requirements[entry]) for entry in entries])
            self.assertEqual(shared.read(source), shared_text.encode())
            self.assertEqual(snapshot.read(source), before.encode())
            self.assertEqual(source.read_bytes(), before.encode())
            self.assertEqual(sha256(question.read_bytes()).hexdigest(), pin)
