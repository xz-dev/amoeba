import json
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory

from amoeba_session import capture
from amoeba_trial import Case, Edit, Question, trial


class TrialTests(unittest.TestCase):
    def snapshot(self, text):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / 'trial.al'
        path.write_text(text, encoding='utf-8')
        return capture(path, externals=('读',))

    def test_parallel_edges_reverse_union_and_first_counterexample(self):
        text = (
            '旧(){return 1} 新(){return 2} 原(){return 旧()+旧()} '
            '旁(){return 旧()} 另(){return 新()} 上(){return 原()} 顶(){return 上()}'
        )
        snapshot = self.snapshot(text)
        cases = tuple(Case(name, ()) for name in ('旁', '顶', '原', '另'))
        question = Question(snapshot, cases, budget=3)
        result = trial(question, Edit('原', '旧()+', '新()+'))
        json.dumps(result)
        self.assertEqual(result['status'], 'withdraw')
        self.assertEqual(set(result['required']), set('旧新原旁另上顶'))
        (removed,) = result['removed']
        self.assertEqual(removed['span']['start'], text.index('旧()+'))
        self.assertEqual(result['added'][0]['target'], '新')
        first = result['first_difference']
        self.assertEqual(
            (first['entry'], first['before']['result'], first['after']['result']),
            ('顶', 2, 3),
        )
        self.assertEqual(result['spent'], 3)
        self.assertIn('budget', {g['reason'] for g in result['gaps']})
        self.assertEqual(snapshot.source.read_text(encoding='utf-8'), text)
        self.assertEqual(trial(question, None)['snapshot'], snapshot.version)

    def test_single_body_selection(self):
        snapshot = self.snapshot('f(x){return x+x} g(){return 1}')
        question = Question(snapshot, (Case('f', (2,)),), budget=1)
        for before, after in [
            ('x', '1'),
            ('f(x)', 'f(y)'),
            ('x+x', '1} h(){return 1'),
            ('return', 'h(){return 1} return'),
            ('1', '2'),
            ('x+x', 'x+x'),
        ]:
            with (
                self.subTest(before=before, after=after),
                self.assertRaises(ValueError),
            ):
                trial(question, Edit('f', before, after))
        self.assertEqual(trial(question, Edit('f', 'x+x', 'x'))['decision'], 'withdraw')

    def test_empty_missing_escape_hole_and_limit(self):
        snapshot = self.snapshot('f(){return 1} g(){return f()}')
        edit = Edit('f', '1', '1+0')
        for cases, budget, steps in [
            ((), 1, 20),
            ((Case('f', ()),), 1, 20),
            ((Case('f', ()), Case('g', ())), 2, 1),
        ]:
            report = trial(Question(snapshot, cases, budget=budget, steps=steps), edit)
            self.assertEqual(report['status'], 'pending')
        for body in (
            'return f',
            'inner(){return f()} return 0',
            'inner(){return f} return 0',
        ):
            snapshot = self.snapshot('f(){return 1} g(){' + body + '} h(){return g()}')
            report = trial(Question(snapshot, (Case('f', ()),), budget=1), edit)
            self.assertEqual(report['required'], ['f', 'g', 'h'])
            self.assertEqual(report['status'], 'pending')

    def test_only_relevant_boundaries_block_agreement(self):
        text = 'f(){return 1} g(){sorry} audit(){return 读(k=1)} class C(){m(){return 1}}'
        snapshot = self.snapshot(text)
        edit = Edit('f', '1', '1+0')
        question = Question(snapshot, (Case('f', ()),), budget=2)
        self.assertEqual(trial(question, edit)['status'], 'finite')
        for name, reason in [
            ('g', 'explicit_hole'),
            ('audit', 'external'),
            ('C', 'nested_definition'),
        ]:
            with self.subTest(name=name):
                selected = replace(question, cases=question.cases + (Case(name, ()),))
                linked = self.snapshot(text.replace('f(){', 'f(){if 0 > 1 {a=' + name + '()} '))
                for q in (selected, replace(question, snapshot=linked)):
                    report = trial(q, Edit('f', 'return 1', 'return 1+0'))
                    self.assertEqual(report['status'], 'pending')
                    self.assertIn(reason, {gap['reason'] for gap in report['gaps']})

    def test_preserve_requires_callers(self):
        snapshot = self.snapshot('f(){return 1} g(){return 0} h(){return g()}')
        q = Question(
            snapshot,
            (Case('f', ()), Case('g', ())),
            budget=4,
            followup=Edit('f', '1', '2'),
            preserve=('g',),
        )
        report = trial(q, None)
        self.assertIn('h', report['required'])
        self.assertEqual(report['status'], 'pending')

    def test_reject_unpinned_question_before_sampling(self):
        snapshot = self.snapshot('f(x){return x}')
        case = Case('f', (1,))
        question = Question(snapshot, (case,), budget=6)
        edit = Edit('f', 'return x', 'return 9')
        for cases in (
            iter((case,)),
            [case],
            (None,),
            (Case(1, ()),),
            (Case('f', [1]),),
            (Case('f', iter((1,))),),
            (Case('f', (-1,)),),
            (Case('f', (1,), 'X'),),
            (Case('f', (1,), ['S']),),
        ):
            with self.subTest(cases=cases), self.assertRaises(ValueError):
                trial(replace(question, cases=cases), edit)
        for preserve in (iter(('f',)), ['f'], (1,)):
            with self.subTest(preserve=preserve), self.assertRaises(ValueError):
                trial(replace(question, preserve=preserve), edit)
        self.assertEqual(trial(question, edit)['status'], 'withdraw')

    def test_failed_followup_and_unknown_row_do_not_hide_a_known_failure(self):
        snapshot = self.snapshot('f(){return 0-1} g(){sorry}')
        cases = (Case('f', ()), Case('g', ()))
        question = Question(snapshot, cases, budget=4, followup=Edit('f', '0-1', '3'))
        report = trial(question, Edit('f', '0-1', '1'))
        self.assertEqual(report['status'], 'withdraw')
        first = report['first_difference']
        self.assertEqual(first['phase'], 'current')
        self.assertTrue(first['before']['failure'])
        self.assertEqual(first['after']['result'], 1)
        self.assertIn('followup_unavailable', {g['reason'] for g in report['gaps']})
        json.dumps(report)

    def test_reject_class_signature_and_file_variables(self):
        for source, edit in [
            ('private class F(x){a=1}', Edit('F', '(x)', '(y)')),
            ('a=1 F(){return a}', Edit('F', 'return a', 'return 1')),
        ]:
            with self.subTest(source=source), self.assertRaises(ValueError):
                trial(Question(self.snapshot(source), (), budget=1), edit)

    def test_events_and_unaffected_exit(self):
        snapshot = self.snapshot('f(){a=读(k=1) return 0} g(){return 9}')
        question = Question(snapshot, (Case('f', (), 'ST'), Case('g', ())), budget=2)
        report = trial(question, Edit('f', 'k=1', 'k=2'))
        self.assertEqual(report['status'], 'withdraw')
        first = report['first_difference']
        self.assertTrue(any(g.get('caller') == 'f' and g.get('name') == '读' for g in report['gaps']))
        self.assertNotEqual(first['before']['events'], first['after']['events'])
        self.assertEqual(list(first['after']['remaining']), ['T'])
        self.assertEqual(report['rows'][1]['after']['result'], 9)

    def test_followup_independent_and_protected(self):
        snapshot = self.snapshot('g(){return 1} f(){return 1}')
        cases = (Case('g', ()), Case('f', ()))
        question = Question(snapshot, cases, budget=4, followup=Edit('f', '1', '2'), preserve=('g',))
        report = trial(question, Edit('g', '1', 'f()'))
        first = report['first_difference']
        self.assertEqual(first['check'], 'pair')
        self.assertEqual((first['phase'], first['entry']), ('followup', 'g'))
        self.assertEqual(report['rows'][0]['edit_span'], report['span'])
        self.assertIsNone(first['edit_span'])
        self.assertEqual(
            first['followup_spans'],
            {
                'original': report['followup'][0]['span'],
                'candidate': report['followup'][1]['span'],
            },
        )
        self.assertNotEqual(first['followup_spans']['original'], first['followup_spans']['candidate'])
        self.assertEqual(report['spent'], 4)
        self.assertEqual(trial(question, None)['status'], 'finite')
        protected = Question(snapshot, cases, budget=4, followup=question.followup, preserve=('f',))
        self.assertEqual(trial(protected, None)['first_difference']['check'], 'preserve_original')

    def test_preserve_uses_each_compared_snapshot_and_entry_span(self):
        for prefix, edit in [('', None), ('g(){return 0} ', Edit('g', '0', '0+0'))]:
            with self.subTest(edit=edit):
                text = prefix + 'f(){return 1}'
                original = self.snapshot(text)
                candidate_text = text.replace('0', '0+0')
                candidate = original.with_source(candidate_text.encode()) if edit else original
                question = Question(
                    original, (Case('f', ()),), budget=2, followup=Edit('f', '1', '22'), preserve=('f',)
                )
                report = trial(question, edit)
                current, followup = report['rows']
                first = report['first_difference']
                self.assertEqual(first['check'], 'preserve_original')
                left = original.with_source(text.replace('1', '22').encode())
                right = candidate.with_source(candidate_text.replace('1', '22').encode())
                for pair, before, after in [
                    (current, original, candidate),
                    (followup, left, right),
                    (followup['preserve_original'], original, left),
                    (followup['preserve_candidate'], original, right),
                    (first, original, left),
                ]:
                    self.assertEqual(pair['baseline'], before.version)
                    self.assertEqual(pair['snapshot'], after.version)
                    self.assertEqual(pair['entry_span'], asdict(before.analysis().definition('f').span))
                    self.assertEqual(pair['after_entry_span'], asdict(after.analysis().definition('f').span))

    def test_forward_only_requires_real_key_mapping(self):
        snapshot = self.snapshot('f(x,y){return x} t(a,b){return f(x=b,y=a)} g(){return f(x=1,y=1)}')
        cases = (Case('g', ()), Case('f', (1, 1)), Case('t', (1, 1)))
        question = Question(snapshot, cases, budget=3)
        edit = Edit('g', 'f(x=1,y=1)', 't(b=1,a=1)')
        result = trial(question, edit)
        self.assertEqual(
            (result['status'], result['decision'], result['reason']),
            ('finite', 'keep_original', 'forward_only'),
            result['gaps'],
        )
        self.assertNotEqual(
            trial(question, Edit('g', edit.before, 't(a=1,b=1)'))['reason'],
            'forward_only',
        )
        self.assertEqual(trial(question, None)['reason'], 'unchanged')
