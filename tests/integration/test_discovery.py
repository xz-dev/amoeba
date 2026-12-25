import json
import unittest
from dataclasses import asdict, replace
from unittest.mock import patch

from amoeba_core import analyze, simulate
from amoeba_core.discovery import compare_runs, discover
from amoeba_frontend import parse
from amoeba_sdk import Environment


def bind(text):
    tree, errors = parse(text, 'sample.al')
    if errors:
        raise AssertionError(errors)
    return analyze(tree, Environment('v', frozenset({'log'})))


def search(text, *, domain=(0, 1, 2), streams=('',), budget=10000, steps=1000):
    return discover(bind(text), domain=domain, streams=streams, budget=budget, steps=steps)


class Discovery(unittest.TestCase):
    def test_compare_runs_separates_positions_from_outcomes(self):
        info = bind('F(){t=log(p=1) return 0} G(){t=log(p=1) return 0} H(){t=log(p=1) return 0-1}')
        f, g, h = (simulate(info, name, (), 'S') for name in 'FGH')
        same = compare_runs(f, g)
        self.assertEqual(set(json.loads(json.dumps(same))),
                         {'before', 'after', 'different', 'gaps', 'simulation_spans'})
        self.assertNotEqual(*same['simulation_spans'])
        self.assertFalse(same['different'])
        failed = compare_runs(f, h)
        self.assertEqual(failed['gaps'], [None, None])
        self.assertEqual(failed['before']['result'], 0)
        self.assertEqual(failed['after']['failure'], 'underflow')
        self.assertTrue(failed['different'])

    def test_compare_runs_distinguishes_prefix_conflict_from_missing_tail(self):
        info = bind('F(x){t=log(p=x) omit} G(){t=log(p=0) return log(p=1)}')
        after = simulate(info, 'G', (), 'SS')
        for x in (0, 1):
            row = compare_runs(simulate(info, 'F', (x,), 'SS'), after)
            self.assertEqual(row['gaps'], ['incomplete', None])
            self.assertEqual(set(row['before']), {'events'})
            self.assertIs(row['different'], x == 1)

    def test_runtime_failures_are_not_binding_diagnostics(self):
        def run(text):
            return simulate(bind(text), 'f', (), '', collect_context=True)

        good = run('r(){return {a=1}} f(){return r().a}')
        for code, runtime, static in [
            ('unresolved_field', 'r(){return {a=1}} f(){return r().b}', 'f(){r={a=1} return r.b}'),
            ('unknown_argument', 'h(x){return x} f(){a=h return a(y=1)}', 'h(x){return x} f(){return h(y=1)}'),
        ]:
            row = compare_runs(good, run(runtime))
            self.assertTrue(row['different'])
            self.assertEqual(row['after']['failure'], code)
            row = compare_runs(good, run(static))
            self.assertFalse(row['different'])
            self.assertEqual(row['gaps'], [None, code])

    def test_operation_projection_keeps_completed_outcomes(self):
        info = bind('effect A(x) h(){return 9} f(){t=A(x=h) return 1} g(){t=A(x=h) return 2} '
                    'b(){t=A(x=h) return 0-1}')
        f, g, b = (simulate(info, name, (), 'S') for name in 'fgb')
        for other in (g, b):
            row = compare_runs(f, other)
            self.assertEqual(row['gaps'], ['operation_projection'] * 2)
            self.assertTrue(row['different'])
            self.assertEqual(row['before']['result'], 1)
            self.assertEqual(row['after']['remaining'], ())
        self.assertEqual(compare_runs(f, b)['after']['failure'], 'underflow')

    def test_operation_names_do_not_mask_nested_scalars(self):
        for body in ('return {}', 't=log(x={}) return 0'):
            left = body.format('{p=h,v=1}')
            for value, differences in [('1', 0), ('true', 1)]:
                right = body.format(f'{{p=k,v={value}}}')
                text = f'h(i){{return i}} k(i,j){{return j}} f(){{{left}}} g(){{{right}}}'
                report = search(text, streams=('S',))
                self.assertFalse(report['matches'])
                self.assertEqual(report['gaps'][0]['reason'], ['operation_projection'] * 2)
                self.assertEqual(len(report['differences']), differences)

    def test_fixed_mapping_and_all_symmetric_solutions(self):
        result = search('a(x,y){return x-y} b(u,v){return c(m=v,n=u)} c(n,m){return m-n}')
        self.assertEqual([m['mapping'] for m in result['matches'] if m['left'] == 0 and m['right'] == 1],
                         [{'u': 'y', 'v': 'x'}])
        result = search('a(x,y){return x+y} b(v,u){return u+v}')
        self.assertEqual(len(result['matches']), 2)
        self.assertFalse(search('a(x,y){return x} b(u,v){if u>v {return u} return v}')['matches'])

    def test_slices_have_their_own_sources_and_only_needed_bindings(self):
        text = '''a(x,z){t=x+1 unused=log(val=z) u=t+1 return u+6}
                  b(y){return (y+2)+9} c(n){return n+2}'''
        result = search(text, streams=('T',))
        parts = result['parts']
        labels = [(p['owner'], text[p['span']['start']:p['span']['end']]) for p in parts]
        i = labels.index(('a', 't+1'))
        j = labels.index(('b', 'y+2'))
        self.assertEqual(parts[i]['keys'], ['x'])
        self.assertEqual(len(parts[i]['dependencies']), 1)
        self.assertEqual({(m['left'], m['right']) for m in result['matches']}, {(2, i), (2, j), (i, j)})
        dead = search('a(x){return x return (x+2)+1} b(y){return false && y+2>0}')
        self.assertEqual(len(dead['parts']), 2)

    def test_slices_skip_local_definitions_and_dynamic_calls_but_compare_entries(self):
        for body, reason in [('return H(v=x)+1 H(v){return v+9}', 'local_definition'),
                             ('H=x return H(v=x)+1', 'dynamic_call'),
                             ('return x(v=x)+1', 'dynamic_call')]:
            report = search('H(v){return v+2} F(x){' + body + '} G(z){return z+2}', domain=(0,))
            self.assertEqual(report['checked'], 3)
            self.assertEqual([(m['left'], m['right']) for m in report['matches']], [(0, 2)])
            skipped, = report['skipped_slices']
            self.assertEqual((skipped['owner'], skipped['reason']), ('F', reason))

    def test_fragment_match_keeps_entry_counterexample(self):
        a = 'a(x){return (x+x)+1}'
        b = 'b(y){return y+y}'
        for text, results in [(a + b, [1, 0]), (b + a, [0, 1]),
                              (a + 'b(y){return (y+y)+2}', [1, 2])]:
            report = search(text, streams=('S',))
            match, = report['matches']
            outer = match['outer']
            self.assertEqual(outer['outer_status'], 'counterexample')
            witness = outer['difference']
            self.assertIn(witness, report['differences'])
            self.assertEqual((witness['left'], witness['right'], witness['row'], witness['stream']), (0, 1, 0, 'S'))
            self.assertEqual(witness['inputs'], [{report['parts'][i]['keys'][0]: 0} for i in (0, 1)])
            self.assertEqual([o['result'] for o in witness['observations']], results)

    def test_outer_witness_respects_local_mapping(self):
        report = search('a(x,z){return (x+z)+x} b(u,v){return (u+v)+v}')
        first, second = [m for m in report['matches'] if 'outer' in m]
        self.assertEqual(first['outer']['difference']['mapping'], first['mapping'])
        self.assertEqual(second['outer']['outer_status'], 'no_counterexample')
        report = search('a(x,z,w){return (x+x)+z} b(y,v,u){return (y+y)+v}')
        match, = [m for m in report['matches'] if 'outer' in m]
        self.assertEqual(match['mapping'], {'y': 'x'})
        witness = match['outer']['difference']
        self.assertEqual(witness['mapping'], {'y': 'x', 'v': 'w', 'u': 'z'})
        self.assertEqual(witness['row'], 1)
        report = search('a(x,z){return (x+x)+z} b(y){return y+y}')
        self.assertEqual(report['matches'][0]['outer']['outer_status'], 'not_compared')

    def test_boundary_and_ordered_events_replay(self):
        text = '''a(x){return x} b(y){if y>1 {return 7} return y}
                  c(z){v=log(p=z,q=1) return z} d(u){v=log(q=1,p=u) return u}'''
        report = search(text, streams=('SD',))
        rows = {(d['left'], d['right']): d for d in report['differences']}
        self.assertEqual(rows[0, 1]['inputs'], [{'x': 2}, {'y': 2}])
        event = rows[2, 3]['observations'][0]
        self.assertEqual(event['events'][0]['keys'], ['p', 'q'])
        self.assertEqual(event['remaining'], ('D',))
        self.assertEqual(event['events'][0]['response'], 'S')
        self.assertIn((0, 2), rows)
        self.assertEqual(json.dumps(report), json.dumps(search(text, streams=('SD',))))
        typed = search('a(){return true} b(){return 1}')
        self.assertFalse(typed['matches'])
        self.assertEqual(len(typed['differences']), 1)
        event_types = search('a(){v=log(p=true) return 0} b(){v=log(p=1) return 0}', streams=('T',))
        self.assertFalse(event_types['matches'])
        self.assertTrue(search('a(x){return x-1} b(y){return y-1}')['matches'])

    def test_first_counterexample_survives_larger_budget(self):
        text = 'a(x){return x} b(y){return y+6}'
        domain = tuple(range(7))
        partial = search(text, domain=domain, streams=('S',), budget=6)
        complete = search(text, domain=domain, streams=('S',), budget=500)
        self.assertEqual(partial['gaps'][0]['reason'], 'budget')
        self.assertFalse(complete['gaps'])
        self.assertEqual(partial['differences'], complete['differences'])
        witness, = complete['differences']
        self.assertEqual(witness['row'], 0)
        self.assertEqual([o['result'] for o in witness['observations']], [0, 6])

    def test_first_boundary_counterexample_with_most_rows_different(self):
        report = search('a(x){return x} b(y){if y>1 {return y+6} return y}',
                        domain=tuple(range(7)), streams=('S',), budget=500)
        witness, = report['differences']
        self.assertEqual(witness['inputs'], [{'x': 2}, {'y': 2}])
        self.assertEqual([o['result'] for o in witness['observations']], [2, 8])

    def test_gaps_do_not_hide_known_difference_or_make_a_match(self):
        result = search('a(x){return x} b(y){if y>0 {return log(p=y)} return 9}')
        self.assertTrue(result['gaps'])
        self.assertEqual(result['differences'][0]['row'], 0)
        reversed_rows = search('a(x){return x} b(y){if y>0 {return log(p=y)} return 9}', domain=(1, 0))
        self.assertEqual(reversed_rows['differences'][0]['row'], 1)
        for text, steps in [('a(){omit} b(){omit}', 100), ('a(){return 1} b(){return 1}', 1),
                            ('a(){return log()} b(){return log()}', 100)]:
            result = search(text, steps=steps)
            self.assertTrue(result['gaps'])
            self.assertFalse(result['matches'])

    def test_simulation_spans_are_evidence_not_behavior(self):
        text = 'effect A(i) F(x){t=A(i=x) t=A(i=x) return x} G(y){return y}'
        report = search(text, streams=('S',))
        for row in (report['differences'][0], report['gaps'][0]):
            left, right = row['simulation_spans']
            event, = left['events']
            self.assertEqual((event['start'], event['end']), (19, 25))
            stop = left['stop']
            self.assertEqual(stop['code'], 'responses_exhausted')
            self.assertEqual((stop['span']['start'], stop['span']['end']), (28, 34))
            self.assertEqual(right, {'events': [], 'stop': None})
        report = search('effect A(i) F(x){return A(i=x)} G(y){return A(i=y)}', streams=('S',))
        self.assertTrue(report['matches'])
        pending = search('F(){omit} G(){omit}')['gaps'][0]['simulation_spans']
        self.assertEqual([side['stop']['span']['start'] for side in pending], [4, 14])

    def test_simulation_event_replay_fields(self):
        run = simulate(bind('a(){v=log(p=1) return 0}'), 'a', [], ['S'])
        self.assertEqual(run.event_contexts, ())
        self.assertEqual(tuple(asdict(run.events[0])),
                         ('name', 'span', 'args', 'response', 'keys', 'argument_spans'))

    def test_simulation_spans_distinguish_calls_to_the_same_effect_site(self):
        text = 'effect A(i) H(x){return A(i=x)} F(x){t=H(x=x) t=H(x=x) return x} G(y){return y}'
        report = search(text, domain=(0,), streams=('S',))
        for rows in (report['differences'], report['gaps']):
            row, = [r for r in rows if (r['left'], r['right']) == (1, 2)]
            left, right = row['simulation_spans']
            self.assertEqual(left['events'], [left['stop']['span']])
            self.assertEqual(left['stop']['code'], 'responses_exhausted')
            event, = left['event_contexts']
            self.assertEqual([s['start'] for s in event], [32, 39])
            self.assertEqual([s['start'] for s in left['stop_context']], [32, 48])
            self.assertEqual(right, {'events': [], 'stop': None})

    def test_only_known_event_prefix_can_refute_a_gap(self):
        first = 'effect A(i) F(x){t=A(i=x) omit} '
        for other, row in [('G(y){return y}', 0), ('G(y){t=A(i=0) omit}', 1)]:
            report = search(first + other, streams=('S',))
            self.assertTrue(report['gaps'])
            witness = report['differences'][0]
            self.assertEqual((witness['left'], witness['right'], witness['row']), (0, 1, row))
            self.assertEqual(witness['observations'][0]['events'][0]['args'], (row,))
            self.assertNotIn('remaining', witness['observations'][0])
        report = search('effect A(i) F(){omit} G(){t=A(i=0) return 0}', streams=('S',))
        self.assertTrue(report['gaps'])
        self.assertFalse(report['differences'])

    def test_operation_projections_are_not_answers(self):
        classes = 'class A(){x=0 F(){return this.x}} class B(){x=0 F(){return this.x+1}} '
        for text in (classes, classes + 'C(){t=log(p=A()) return 0} D(){t=log(p=B()) return 0}'):
            report = search(text, streams=('S',))
            self.assertFalse(report['matches'])
            self.assertEqual(report['gaps'][-1]['reason'], ['operation_projection'] * 2)

    def test_budget_bounds_cached_permutations_and_unfinished_grid(self):
        keys = ','.join(f'x{i}' for i in range(16))
        with patch('amoeba_core.discovery.simulate', wraps=simulate) as run:
            result = search(f'a({keys}){{return x0}} b({keys}){{return x0}}', domain=(0,), budget=6)
        self.assertEqual(result['spent'], 6)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(result['checked'], 4)
        self.assertEqual(result['gaps'][0]['reason'], 'budget')
        result = search('a(x){return x} b(y){return y+1}', budget=3)
        self.assertEqual(result['differences'][0]['inputs'], [{'x': 0}, {'y': 0}])
        result = search('a(x){return x} b(y){return y}', budget=3)
        self.assertFalse(result['matches'])
        self.assertEqual(result['gaps'][0]['next_row'], 1)

    def test_invalid_scope_and_inputs(self):
        info = bind('a(){return 0}')
        for option in ({'domain': (True,)}, {'domain': ()}, {'streams': ('X',)}, {'steps': 0}, {'budget': -1}):
            with self.assertRaises(ValueError):
                discover(info, **({'domain': (1,), 'streams': ('',), 'budget': 10} | option))
        for invalid in (bind('a(){return unknown()}'), replace(info, program=replace(info.program, root='other'))):
            with self.assertRaises(ValueError):
                discover(invalid, domain=(0,), streams=('',), budget=1)
