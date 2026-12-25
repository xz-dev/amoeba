"""Compare caches with fresh, deterministic computations, including reverse changes."""

import json
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from amoeba_assess import assess
from amoeba_recheck import Rechecks, ReuseMismatch, supported
from amoeba_replay import replay
from amoeba_sdk import Edge, Graph, Span, Vertex, align_sources
from amoeba_session import capture, start

FEES = Path(__file__).resolve().parents[2] / 'examples/fees'


class Incremental(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(TemporaryDirectory(dir='/var/tmp')))
        self.root = self.work / 'model'
        self.root.mkdir()
        self.file = self.root / 'main.al'
        self.cache = Rechecks(verify=True)

    def test_graph_aliases_are_part_of_the_question(self):
        self.file.write_text('入口(甲,乙){for 边 in 甲.边 {边.条件=边.条件+1} for 边 in 乙.边 {return 边.条件} return 0}')
        graph = Graph((Vertex(1, (0,)),), (Edge(2, 1, 1, 3, (0,)),), (Span('s', 0, 1),))
        clone = replace(graph)
        with start(capture(self.file)) as run:
            for cache in (Rechecks(), self.cache):
                shared = run.inquire('入口', args=(graph, graph), reuse=cache)
                separate = run.inquire('入口', args=(graph, clone), reuse=cache)
                again = run.inquire('入口', args=(clone, clone), reuse=cache)
                self.assertEqual(shared.simulation.result, 4)
                self.assertEqual(separate.simulation.result, 3)
                self.assertEqual(again.simulation.result, 4)
                self.assertEqual(cache.hits, 1)
                self.assertEqual(cache.verified, int(cache.verify))
                self.assertEqual(shared.against(separate).status, 'stale')
                self.assertIs(shared.against(again), shared)

        cache = Rechecks()
        for other in (graph, clone):
            result = cache.compute('alias', (graph, other), lambda other=other: graph is other)
            self.assertIs(result, graph is other)

    def test_graph_source_sharing_is_part_of_the_question(self):
        span = Span('a.al', 0, 1)
        graph = Graph((Vertex(1, (0,)),), (), (span,))
        shared = replace(graph)
        separate = replace(graph, sources=(span,))
        cache = Rechecks()
        for other, expected in ((shared, (0,)), (separate, (1,)), (replace(separate), (1,))):
            origins = cache.compute('align', (graph, other),
                                    lambda other=other: align_sources(graph, other)[1].vertices[0].origins)
            self.assertEqual(origins, expected)
        self.assertEqual(cache.hits, 1)

        self.file.write_text('入口(甲,乙){return 0}')
        with start(capture(self.file)) as run:
            first = run.inquire('入口', args=(graph, shared))
            changed = run.inquire('入口', args=(graph, separate))
            again = run.inquire('入口', args=(separate, replace(separate)))
            self.assertEqual(first.against(changed).status, 'stale')
            self.assertIs(first.against(again), first)

    def test_selected_import_and_failed_lookup_are_rebuilt_each_time(self):
        model = 'import ./lib.al as api\nrun(x){return api.f(x=x)}\nother(){return 2}'
        self.file.write_text(model)
        lib = self.root / 'lib.al'
        for source, x, expected in [('f(x){return x}', 1, 1), ('f(x){return x} g(){return 2}', 1, 1),
                                    ('z(x){return x}', 1, None), ('f(x){omit}', 1, None),
                                    ('f(x){return x}', True, True), ('f(x){return x}', 1, 1)]:
            lib.write_text(source)
            snap = capture(self.file)
            with start(snap) as run:
                answer = self.cache.inquire(run, 'run', args=[x])
                cold = run.inquire('run', args=[x])
                self.assertEqual(answer, cold)
                self.assertEqual(answer.version, snap.version)
                if expected is not None:
                    self.assertIs(type(answer.simulation.result), type(expected))
                    self.assertEqual(answer.simulation.result, expected)
                else:
                    self.assertIn(answer.status, ('error', 'pending'))
        self.assertGreaterEqual(self.cache.hits, 1)
        self.assertGreaterEqual(self.cache.recomputed, 4)
        self.assertEqual(self.cache.hits, self.cache.verified)

    def test_replay_reuses_only_untouched_scenarios_and_never_grants_permission(self):
        q = FEES / 'question.json'
        with patch('amoeba_replay._observe', wraps=__import__('amoeba_replay')._observe) as observe:
            reuse = Rechecks()
            first = replay(q, allow_simulation=True, reuse=reuse)
            self.assertEqual(observe.call_count, 3)
            first['rows'][1]['observation']['result'] = 666
            second = replay(q, allow_simulation=True, reuse=reuse)
            self.assertEqual(observe.call_count, 3)
            self.assertEqual(second['rows'][1]['actual'], 8)
            preview = replay(q, reuse=reuse)
            self.assertFalse(preview['checked'])
            self.assertNotIn('actual', preview['rows'][0])
            replay(q, allow_simulation=True, reuse=reuse)
            self.assertEqual(observe.call_count, 6)
        draft = FEES / 'correction.al'
        for path in [draft, None, draft]:
            options = {'candidate': path, 'allow_simulation': True}
            result = replay(q, reuse=self.cache, **options)
            stats = result.pop('reuse')
            self.assertIn('recomputed', stats)
            result['cache'] = 'off'
            self.assertEqual(result, replay(q, **options))

    def test_events_pending_and_environment_are_not_replaced_by_old_success(self):
        self.file.write_text('run(x){return notify(val=x)}')
        for names, responses in [(['notify'], 'T'), (['notify'], 'T'), (['notify'], ''),
                                 ([], ''), (['notify'], 'D'), (['notify'], 'T')]:
            snap = capture(self.file, externals=names)
            with start(snap) as run:
                answer = self.cache.inquire(run, 'run', args=[3], responses=responses)
                self.assertEqual(answer, run.inquire('run', args=[3], responses=responses))
        self.assertGreater(self.cache.verified, 0)

    def test_scope_and_authorization_are_rechecked_on_every_use(self):
        q = FEES / 'uses.json'
        for name in ('fees.al', 'claims.md'):
            (self.root / name).write_bytes((FEES / 'assessment' / name).read_bytes())
        model = self.root / 'fees.al'
        base = model.read_text()
        question = self.work / 'fixed.json'
        assess(q, self.root, out=question, allow_simulation=True)
        for text in [base, base + '\n其他() { return 0 }', base + '\n补单样本() {return [0]}',
                     base.replace('样本', '草稿'), base, base.replace('≥', '>')]:
            model.write_text(text)
            actual = assess(question, self.root, allow_simulation=True, reuse=self.cache)
            counters = actual.pop('reuse')
            actual['cache'] = 'off'
            self.assertEqual(actual, assess(question, self.root, allow_simulation=True))
            if '其他' in text:
                self.assertEqual(counters['recomputed'], 0)
            if '补单' in text:
                self.assertEqual(actual['uses']['换稿']['readings']['补单样本'], [8, 0])
        revoked = assess(question, self.root, reuse=self.cache)
        self.assertNotIn('readings', revoked['uses']['收费'])
        self.assertFalse(revoked['reuse']['hits'])

    def test_bad_member_does_not_veto_an_independent_counterexample(self):
        for name in ('fees.al', 'claims.md'):
            (self.root / name).write_bytes((FEES / 'assessment' / name).read_bytes())
        source = self.root / 'fees.al'
        base = source.read_text()
        pin = self.work / 'base.json'
        assess(FEES / 'uses.json', self.root, allow_simulation=True, out=pin)
        for bad, gap in [('', None), ('坏样本(){return 未知()}', 'missing_definition'),
                         ('坏样本(){return []} 坏样本(){return []}', 'ambiguous_definition'),
                         ('坏样本(){return [1]+[1]}', 'expected_nat'), ('坏样本(){ § }', 'syntax_error'),
                         ('', None)]:
            source.write_text(base + '\n补单样本(){return [0]}\n' + bad)
            for cache in (None, self.cache):
                report = assess(pin, self.root, allow_simulation=True, reuse=cache)
                row = report['uses']['换稿']
                self.assertEqual((report['status'], row['status']), ('counterexample', 'counterexample'))
                self.assertEqual(row['readings'], {'补单样本': [8, 0], '网店样本': [8, 8]})
                self.assertEqual(row['gaps'], {'坏样本': gap} if gap else {})
                self.assertEqual([report['uses'][k]['readings'] for k in ('客服', '收费')], [0, 0])
                if gap == 'missing_definition':
                    self.assertEqual(row['unresolved']['未知'], [])
                    self.assertEqual(report['reverse']['未知'], ['换稿'])
                if gap == 'ambiguous_definition':
                    self.assertEqual(len(row['unresolved']['坏样本']), 2)
        source.write_text(base.replace('整批(金额序列,计费)', '另算(金额序列,计费)'))
        shared = assess(pin, self.root, allow_simulation=True, reuse=self.cache)['uses']['换稿']
        self.assertEqual(shared['gap'], 'missing_definition')
        self.assertNotIn('readings', shared)

    def test_filter_definition_changes_against_fixed_independent_rows(self):
        # Only the filter sentence changes. The expected members do not come from either search.
        plan = json.loads((FEES / 'uses.json').read_text())
        rule = next(iter(plan['uses']['换稿']['scope']))
        plan['uses']['换稿']['scope'] = {rule.replace('样本', k): k for k in ('样本', '草稿', '线索')}
        question = self.work / 'fixed.json'
        question.write_text(json.dumps(plan))
        model = (FEES / 'assessment/fees.al').read_text() + '\n新草稿(){return [0]} 旧样本(){return []}'
        (self.root / 'fees.al').write_text(model)
        claims = (FEES / 'assessment/claims.md').read_text()
        doc = self.root / 'claims.md'
        doc.write_text(claims)
        pin = self.work / 'pin.json'
        assess(question, self.root, allow_simulation=True, out=pin)
        original = ('样本', 'supported', {'网店样本': [8, 8], '旧样本': [0, 0]})
        for suffix, outcome, expected in [original, ('草稿', 'counterexample', {'新草稿': [8, 0]}),
                                          ('线索', 'empty_scope', {}), ('未知', 'scope_unconfirmed', None), original]:
            doc.write_text(claims.replace(rule, rule.replace('样本', suffix)))
            warm = assess(pin, self.root, allow_simulation=True, reuse=self.cache)
            cold = assess(pin, self.root, allow_simulation=True)
            self.assertEqual(warm['uses'], cold['uses'])
            for report in (cold, warm):
                row = report['uses']['换稿']
                self.assertEqual(row.get('gap', row['status']), outcome)
                self.assertEqual(row.get('members'), None if expected is None else sorted(expected))
                self.assertEqual(row.get('readings'), expected or None)
                self.assertEqual([report['uses'][k]['readings'] for k in ('客服', '收费')], [0, 0])
            if suffix != '样本':
                self.assertEqual(warm['reuse']['hits'], 2)

    def test_independent_threshold_and_implementation_mutations(self):
        self.file.write_text('fee(x){if x ≥ 100 {return 0} return 8}')
        question = self.work / 'fees.json'
        (self.root / 'rules.md').write_text(''.join(f'金额 {x}\n' for x in range(99, 122)))
        for limit, op, failures in [(100, '≥ 100', []), (120, '≥ 100', list(range(100, 120))),
                                     (120, '> 120', [120]), (100, '≥ 100', [])]:
            self.file.write_text('fee(x){if x ' + op + ' {return 0} return 8}')
            uses = {str(x): {'entry': 'fee', 'args': {'x': x}, 'expected': 8 if x < limit else 0,
                             'quote': f'金额 {x}', 'purpose': '运费', 'minimum': 'return',
                             'role': 'requirement', 'premise': '元'} for x in range(99, 122)}
            question.write_text(json.dumps({'uses': uses, 'document': 'rules.md', 'source': 'main.al'}))
            a = assess(question, self.root, allow_simulation=True, reuse=self.cache)
            self.assertEqual([int(k) for k, v in a['uses'].items() if v['status'] == 'counterexample'], failures)
            self.assertEqual(a['uses'], assess(question, self.root, allow_simulation=True)['uses'])
            if op == '> 120':
                self.assertEqual(a['reuse']['recomputed'], 23)
            elif limit == 120:
                self.assertEqual(a['reuse']['recomputed'], 20)

    def test_pending_call_still_belongs_to_the_returned_analysis(self):
        for tail in ('', ' other(){return 1}'):
            self.file.write_text('run(){return f()} f(){omit}' + tail)
            with start(capture(self.file)) as run:
                answer = self.cache.inquire(run, 'run', args=[])
                site = answer.simulation.request.site
                self.assertIs(answer.dependencies.callee(site.call), site.target)
                self.assertEqual(answer.version, run.snapshot.version)
        self.assertEqual(self.cache.verified, 1)

    def test_language_artifact_role_and_unrelated_module(self):
        lang = self.root / 'rules'
        extra = self.root / 'other.al'
        self.file.write_text('import ./other.al as other\nrun(){return 7}')
        extra.write_text('unused(){return 2}')
        for content, role, cost in [('a', 'language_files', 1), ('a', 'language_files', 0),
                                    ('a', 'artifacts', 1), ('b', 'language_files', 1), ('a', 'language_files', 0)]:
            lang.write_text(content)
            if cost == 0:
                extra.write_text('unused(){return 3}')
            snap = capture(self.file, **{role: [lang]})
            with start(snap) as run:
                before = self.cache.counts()
                evidence = []
                answer = run.inquire('run', args=[], lookups=evidence, reuse=self.cache)
                self.assertEqual(answer, run.inquire('run', args=[]))
                self.assertEqual(answer.simulation.result, 7)
                self.assertEqual([e['name'] for e in evidence], ['run'])
                self.assertEqual(self.cache.report(before)['recomputed'], cost)

    def test_new_preservation_and_missing_premise_rejudge_old_observations(self):
        data = json.loads((FEES / 'question.json').read_text())
        q = self.work / 'plan.json'
        (self.work / 'current.al').write_bytes((FEES / 'current.al').read_bytes())
        for keep, expected, status, checked in [([], 0, 'supported', 3), (['100'], 0, 'counterexample', 3),
                                                (['100'], None, 'pending', 2), ([], 0, 'supported', 3)]:
            data['preserve'] = keep
            if expected is None:
                del data['expected']['100']
            else:
                data['expected']['100'] = expected
            q.write_text(json.dumps(data))
            opts = {'allow_simulation': True, 'candidate': FEES / 'correction.al'}
            actual = replay(q, reuse=self.cache, **opts)
            self.assertEqual((actual['status'], actual['checked']), (status, checked))
            self.assertEqual(actual['rows'], replay(q, **opts)['rows'])
            if status == 'counterexample':
                self.assertEqual(actual['reuse']['recomputed'], 1)
                self.assertFalse(actual['rows'][1]['preserved'])
            if status == 'pending':
                self.assertNotIn('observation', actual['rows'][1])

    def test_cold_failure_disables_reuse_and_unknown_inputs_bypass_it(self):
        cache = Rechecks(verify=True)
        cache.compute('observation', 'pinned', lambda: [0])
        with self.assertRaises(ReuseMismatch):
            cache.compute('observation', 'pinned', lambda: int('missing'))
        self.assertIn('observation', cache.disabled)
        self.assertEqual(cache.differences[0]['cold']['exception'], 'ValueError')
        self.assertEqual(cache.differences[0]['reused'], [0])
        self.assertEqual(cache.compute('observation', 'pinned', lambda: 4), 4)
        self.assertEqual(cache.compute('observation', 'pinned', lambda: 5), 5)
        dynamic = object()
        for value in (1, 2):
            self.assertEqual(cache.compute('sample', dynamic, lambda value=value: value), value)
        self.assertEqual(cache.counts()['unfixed'], 2)
        cache.revoke()
        self.assertFalse(cache.differences)
        self.assertIn('observation', cache.disabled)

    def test_added_and_removed_imports_invalidate_empty_lookups_and_events(self):
        lib = self.root / 'lib.al'
        lib.write_text('request(){return send()}')
        base = 'run(){return request()}'
        linked = 'from ./lib.al import request\n' + base
        for text, status, result, events in [(base, 'error', None, []), (linked, 'known', 'S', ['S']),
                                              (base + ' request(){return 7}', 'known', 7, []),
                                              (base, 'error', None, []), (linked, 'known', 'S', ['S'])]:
            self.file.write_text(text)
            with start(capture(self.file, externals=['send'])) as run:
                lookups = []
                answer = run.inquire('run', args=[], responses='SD', reuse=self.cache, lookups=lookups)
                cold = run.inquire('run', args=[], responses='SD')
                self.assertEqual(answer, cold)
                self.assertEqual(answer.status, status)
                if status == 'error':
                    self.assertFalse(lookups[-1]['candidates'])
                    self.assertEqual(answer.dependencies.diagnostics[0].message, 'request')
                else:
                    self.assertEqual(answer.simulation.result, result)
                    self.assertEqual([e.response for e in answer.simulation.events], events)
                    self.assertEqual(answer.simulation.remaining, tuple('SD'[len(events):]))
        self.assertEqual((self.cache.recomputed, self.cache.verified), (3, 2))

    def test_reasons_are_grounded_in_current_roots(self):
        rules = {'a': [('table',), ('b',)], 'b': [('a',)], 'test': [('table',)],
                 'proof': [('table',)], 'fee': [('a', 'test', 'proof'), ('independent',)],
                 'unique': [('fee', 'exhaustive')]}
        self.assertIn('unique', supported({'table', 'exhaustive'}, rules))
        self.assertEqual(supported(set(), rules), set())
        self.assertEqual(supported({'independent'}, rules), {'independent', 'fee'})
        self.assertNotIn('unique', supported({'table'}, rules))
        self.assertIn('fee', supported({'table'}, rules))
        with self.assertRaises(ValueError):
            supported(set(), {'assumed': [()]})

    def test_disagreement_stops_this_kind_and_retains_both_answers(self):
        cache = Rechecks(verify=True)
        cache.compute('trial', 'same', lambda: True)
        with self.assertRaises(ReuseMismatch):
            cache.compute('trial', 'same', lambda: 1)
        self.assertIn('trial', cache.disabled)
        self.assertIs(cache.differences[0]['reused'], True)
        self.assertIs(type(cache.differences[0]['cold']), int)
        self.assertEqual(cache.compute('trial', 'same', lambda: 2), 2)
        self.assertEqual(cache.compute('trial', 'same', lambda: 3), 3)
