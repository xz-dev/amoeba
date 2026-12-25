"""Check generated navigation against the same build without rerunning the cursor."""

import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from self import collect, index


class BuildCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(os.environ['AMOEBA_ROOT'])
        self.build = Path(os.environ['AMOEBA_BUILD'])
        self.dialects = Path(os.environ['AMOEBA_DIALECTS'])

    def browse(self, at=None):
        return '\n\n'.join(index.index(self.root, self.build, self.dialects, at=at)) + '\n'


class Navigation(BuildCase):
    def test_explicit_rerun_is_selected_and_never_overwrites(self):
        out = Path(self.enterContext(TemporaryDirectory(dir='/var/tmp'))) / 'rerun'
        cmd = [sys.executable, '-B', '-m', 'self.collect', self.build, self.dialects,
               '--module', index.VERDICT, '--out', out]
        result = json.loads(subprocess.check_output(cmd, cwd=self.root, timeout=30))
        self.assertEqual(list(result['cases']), [index.VERDICT])
        self.assertEqual(result['failed'], [])
        self.assertEqual({p.name for p in out.iterdir()}, {'verdict.json', 'verdict.err', 'verdict.sha256'})
        before = (out / 'verdict.json').read_bytes()
        again = subprocess.run(cmd, cwd=self.root, timeout=30, capture_output=True, check=False)
        self.assertEqual(again.returncode, 2)
        self.assertEqual((out / 'verdict.json').read_bytes(), before)

    def test_failed_cursor_check_cannot_be_read_as_partial_success(self):
        out = Path(self.enterContext(TemporaryDirectory(dir='/var/tmp')))
        run = subprocess.run

        def failed_check(cmd, **kwargs):
            if '-v' in cmd:
                return subprocess.CompletedProcess(cmd, 1)
            return run(cmd, **kwargs)

        with patch.object(collect.subprocess, 'run', failed_check):
            self.assertTrue(collect._run(self.build, out, index.CURSOR, index.PROBES[index.CURSOR]))
        report = index._checked(self.root, self.build, self.dialects)
        records, gaps, _, _ = index._review_records(self.root, self.build, report, [index.CURSOR], evidence=out)
        self.assertFalse(records)
        self.assertIn('检查失败', gaps[index.CURSOR])

    def test_coverage_uses_every_inventory_path(self):
        result = json.loads((self.build / 'coverage.json').read_bytes())
        inventory = json.loads((self.build / 'inventory.json').read_bytes())
        self.assertEqual(result['version'], inventory['version'])
        self.assertEqual(result['modules'].keys(), inventory['modules'].keys())
        self.assertEqual(result['cases'].keys(), index.PROBES.keys())
        self.assertEqual(result['modules'][index.RULES], 'checked')
        self.assertEqual(result['counts']['partial'] + result['counts']['checked'], len(index.PROBES))
        self.assertEqual(sum(result['counts'].values()), len(inventory['modules']))
        self.assertFalse(result['issues'])
        reading = result['reading']
        for path, row in inventory['modules'].items():
            if row.get('distribution') == 'amoeba-frontend' or any(
                    group in ('amoeba.readers', 'amoeba.parsers', 'amoeba.derived') for group, *_ in row['entries']):
                self.assertIn(path, reading)
        self.assertIn('Occupied', reading['packages/frontend/amoeba_frontend/scoped.py']['cases'])
        self.assertIn('Nested', reading[index.READING]['cases'])
        self.assertIn('版本', reading[index.READING]['remaining'])
        self.assertEqual(result['modules'][index.INDENT], 'checked')
        self.assertEqual(result['modules'][index.READING], 'checked')

    def test_equal_indent_verdict_does_not_replace_the_required_transition(self):
        rows = json.loads((self.build / 'indent.json').read_bytes())
        by_name = {row['case']: row for row in rows}
        probe = index.PROBES[index.INDENT]
        for name, change, gap in [('Dedent', lambda s: s.rsplit('\n', 1)[0], '退层'),
                                  ('Intermediate', lambda s: s.replace('\n   return 2', '\n\t  return 2'), '中间层')]:
            with self.subTest(name=name):
                swapped = [dict(r, input=change(r['input'])) if r['case'] == name else r for r in rows]
                self.assertEqual(probe.uncovered(swapped), [gap])
        for name, other in [('Closing', 'Normal'), ('Stop', 'Alias'), ('Dedent', 'Sibling')]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                row = dict(by_name[name], hits=by_name[other]['hits'])
                index._check_hits(index.INDENT, [row], (self.build / index.INDENT).read_bytes())

    def test_indent_obligations_require_distinct_evidence(self):
        rows = json.loads((self.build / 'indent.json').read_bytes())
        probe = index.PROBES[index.INDENT]
        self.assertFalse(probe.uncovered(rows))
        for row in rows:
            with self.subTest(case=row['case']):
                labels = dict(probe.requirements)
                del labels[row['case']]
                other = [r for r in rows if r is not row]
                reduced = replace(probe, cases=tuple(labels), requirements=labels)
                with patch.dict(index.PROBES, {index.INDENT: reduced}):
                    states = index._summary(tuple(index.PROBES), {index.INDENT: other}, {})
                    self.assertEqual(states[index.INDENT], 'partial')
                    self.assertEqual(len(reduced.uncovered(other)), 1)

    def test_wrong_condition_preserves_readings_and_missing_branch(self):
        read = index._records
        lines = (self.build / index.SCOPED).read_text().splitlines()
        invert = lines.index('        test = Not(expr.span, expr)') + 1
        subject = index.SCOPED

        def changed(*args, **kwargs):
            rows = read(*args, **kwargs)
            if args[-1] == subject:
                row = next(r for r in rows if r['case'] == 'Invert')
                row['actual'] = '[[false,1],[true,1]]'
                row['hits'].remove(invert)
            return rows

        with patch.object(index, '_records', changed):
            failures = set()
            page = '\n'.join(index.index(self.root, self.build, self.dialects, at=subject, failures=failures))
            report = index.coverage(self.root, self.build, self.dialects)
        self.assertEqual(failures, {subject})
        self.assertIn('Invert 实现偏差', page)
        self.assertIn('分支缺口：Invert', page)
        self.assertEqual(report['modules'][subject], 'counterexample')
        self.assertIn('Invert', report['issues'][subject])
        case = next(r for r in report['cases'][subject] if r['case'] == 'Invert')
        self.assertEqual(case['actual'], '[[false,1],[true,1]]')
        for bad in (dict(case, hits=[1]), dict(case, actual=case['expected'])):
            with self.assertRaises(ValueError):
                index._check_hits(subject, [bad], (self.build / subject).read_bytes())

    def test_location_difference_survives_an_unavailable_neighbor(self):
        subject = index.FRONTEND
        read = index._read
        altered = json.loads(read(self.build, 'fragment.json'))
        by_name = {r['case']: r for r in altered}
        by_name['Positional']['actual_span'] = ['原', 12, 14]
        unavailable = by_name['Receiver']
        del unavailable['actual'], unavailable['actual_span']
        unavailable.update(gap='missing diagnostic', hits=[])
        data = json.dumps(altered).encode()
        original = read(self.build, 'fragment.json')
        manifest = read(self.build, 'fragment.sha256').replace(sha256(original).hexdigest().encode(),
                                                               sha256(data).hexdigest().encode())

        def changed(root, path):
            if root == self.build:
                if path == 'fragment.json':
                    return data
                if path == 'fragment.sha256':
                    return manifest
            return read(root, path)

        with patch.object(index, '_read', changed):
            report = index.coverage(self.root, self.build, self.dialects)
            page = self.browse('fragment.json')
        self.assertEqual(report['modules'][subject], 'counterexample')
        self.assertIn('Receiver missing diagnostic', report['issues'][subject])
        self.assertEqual(len(report['cases'][subject]), len(altered) - 1)
        self.assertIn('Positional 实现位置偏差', page)
        self.assertIn('Recover 一致', page)
        self.assertNotIn('Receiver 一致', page)

    def test_binding_sites_and_diagnostics_cannot_trade_hits(self):
        path = index.BINDING
        source = (self.build / path).read_bytes()
        cases = {r['case']: r for r in json.loads((self.build / 'binding.json').read_bytes())}
        for first, second in [('NamedRead', 'NamedCall'), ('PrivateNamed', 'PrivateCall'),
                              ('AliasParameter', 'AliasLocal'), ('ThirdNamed', 'ThirdAlias'),
                              ('IndirectNamed', 'IndirectAlias'), ('MissingFile', 'MissingExport'),
                              ('Local', 'Parameter'), ('Wrong', 'Duplicate'), ('Local', 'Forward'), ('UndefinedName', 'UndefinedCall'),
                              ('Missing', 'Ordered'), ('DynamicDuplicate', 'RepeatedWrong')]:
            for a, b in ((first, second), (second, first)):
                with self.subTest(case=a), self.assertRaises(ValueError):
                    index._check_hits(path, [dict(cases[a], hits=cases[b]['hits'])], source)
        for first, second, code in [('MissingFile', 'MissingExport', b"'unresolved_import'"),
                                    ('PrivateNamed', 'PrivateCall', b"'private_name'"),
                                    ('PrivateCall', 'PrivateRead', b"'private_name'")]:
            for a, b in ((first, second), (second, first)):
                old, = [n for n in cases[a]['hits'] if code in source.splitlines()[n - 1]]
                new, = [n for n in cases[b]['hits'] if code in source.splitlines()[n - 1]]
                changed = sorted(new if n == old else n for n in cases[a]['hits'])
                with self.subTest(target=a, borrowed=b), self.assertRaises(ValueError):
                    index._check_hits(path, [dict(cases[a], hits=changed)], source)
        wrong_report = source.replace(b"imp.span, 'unresolved_import', imp.path",
                                      b"imp.name.span, 'unresolved_import', imp.name.name")
        missing = cases['MissingFile']
        actual = missing['actual'].replace('./缺.al@主.al[0,20)', '函@主.al[19,20)')
        wrong = dict(missing, actual=actual)
        index._check_hits(path, [wrong], wrong_report)
        self.assertTrue(index._different(wrong))
        self.assertIn('missing_branch', wrong)
        lost = dict(cases['UndefinedCall'], actual='')
        lost['hits'] = [n for n in lost['hits'] if b"'unresolved_call'" not in source.splitlines()[n - 1]]
        index._check_hits(path, [lost], source)
        self.assertIn('missing_branch', lost)
        entry, = [n for n, line in enumerate(source.splitlines(), 1) if b'return _bind(program, environment, collect_scopes=' in line]
        self.assertIn(entry, lost['hits'])
        with self.assertRaises(ValueError):
            index._check_hits(path, [dict(lost, hits=[entry])], source)
        positional = source.replace(b'params[key.name].span', b'target.params[len(seen)].span')
        ordered = cases['Ordered']
        reversed_keys = dict(cases['Reversed'], actual=ordered['actual'])
        index._check_hits(path, [ordered, reversed_keys], positional)
        self.assertIn('missing_branch', ordered)
        self.assertTrue(index._different(reversed_keys))
        borrowed = dict(lost, hits=cases['Local']['hits'])
        with self.assertRaises(ValueError):
            index._check_hits(path, [borrowed], source)
        report = index._checked(self.root, self.build, self.dialects)
        with patch.object(index, '_records', return_value=[borrowed, reversed_keys]):
            records, gaps, _, _ = index._review_records(self.root, self.build, report, [path])
        self.assertIn('UndefinedCall', gaps[path])
        self.assertEqual(records[path], [reversed_keys])
        self.assertEqual(index._summary(report['modules'], records, gaps)[path], 'counterexample')
        self.assertIn('Shifted 一致', self.browse('self/binding.al'))

    def test_project_reader_rejects_reusing_an_unread_edge(self):
        path = index.PROJECT_READER
        source = (self.build / path).read_bytes()
        rows = json.loads((self.build / 'project_reader.json').read_bytes())
        cases = {row['case']: row for row in rows}
        for left, right in [('BackEdge', 'UnusedBackEdge'), ('Helper', 'Alias'), ('Private', 'TwoImports')]:
            for a, b in ((left, right), (right, left)):
                with self.subTest(target=a), self.assertRaises(ValueError):
                    index._check_hits(path, [dict(cases[a], hits=cases[b]['hits'])], source)
        for name, file in [('UnusedBackEdge', '主.al'), ('TwoImports', '乙.al'), ('Late', '库.al')]:
            row = cases[name]
            with self.subTest(extra=file), self.assertRaises(ValueError):
                index._check_hits(path, [dict(row, files=[*row['files'], file])], source)

    def test_host_selection_and_order_require_distinct_trials(self):
        probe = index.PROBES[index.TRANSFORM]
        rows = json.loads((self.build / 'transform.json').read_bytes())
        self.assertFalse(probe.uncovered(rows))
        for i, row in enumerate(rows):
            with self.subTest(case=row['case']):
                self.assertEqual(len(probe.uncovered(rows[:i] + rows[i + 1:])), 1)
        source = (self.build / index.TRANSFORM).read_bytes()
        cases = {r['case']: r for r in rows}
        for target, substitute in [('ByAlias', 'InputAdd'), ('UnknownKey', 'DuplicateKey'),
                                   ('NoInput', 'InputAdd'), ('Reselect', 'Inactive'), ('Inactive', 'Reselect')]:
            with self.subTest(target=target), self.assertRaises(ValueError):
                index._check_hits(index.TRANSFORM, [dict(cases[target], hits=cases[substitute]['hits'])], source)
        delegate, = [n for n, line in enumerate(source.splitlines(), 1) if b'return read_scoped(' in line]
        for bad in (dict(cases['Inactive'], hits=[delegate]), dict(cases['Inactive'], callbacks=1),
                    dict(cases['Inactive'], inactive=['数学', 0, 42, 56, 57]),
                    dict(cases['EnvironmentIf'], hits=cases['Reselect']['hits']),
                    dict(cases['Reselect'], hits=cases['EnvironmentIf']['hits']),
                    dict(cases['Reselect'], selections=1)):
            with self.assertRaises(ValueError):
                index._check_hits(index.TRANSFORM, [bad], source)

    def test_frontend_distinguishes_recovery_and_success(self):
        probe = index.PROBES[index.FRONTEND]
        rows = json.loads((self.build / 'fragment.json').read_bytes())
        self.assertFalse(probe.uncovered(rows))
        for row in rows:
            with self.subTest(case=row['case']):
                other = [r for r in rows if r is not row]
                self.assertEqual(len(probe.uncovered(other)), 1)
        source = (self.build / index.FRONTEND).read_bytes()
        by_name = {r['case']: r for r in rows}
        recovery = by_name['Recover']
        other = by_name['Declarations']['hits']
        for hits in (other, sorted(set(recovery['hits']) | set(other))):
            with self.assertRaisesRegex(ValueError, '恢复出口'):
                index._check_hits(index.FRONTEND, [dict(recovery, hits=hits)], source)
        for case in ('Recover', 'Unclosed', 'Headings', 'Absolute'):
            with self.subTest(case=case), self.assertRaises(ValueError):
                index._check_hits(index.FRONTEND, [dict(by_name[case], hits=by_name['Plain']['hits'])], source)

    def test_scoped_evidence_requires_all_five_behaviors(self):
        probe = index.PROBES[index.SCOPED]
        rows = json.loads((self.build / 'scoped.json').read_bytes())
        self.assertFalse(probe.uncovered(rows))
        inactive = [dict(r, input={'行组': [4]}, expected='字(){return "a+b"} // +')
                    if r['case'] == 'Protected' else r for r in rows]
        self.assertEqual(probe.uncovered(inactive), ['保护'])
        for row in rows:
            with self.subTest(case=row['case']):
                labels = dict(probe.requirements)
                del labels[row['case']]
                reduced = replace(probe, cases=tuple(labels), requirements=labels)
                other = [r for r in rows if r is not row]
                with patch.dict(index.PROBES, {index.SCOPED: reduced}):
                    states = index._summary(tuple(index.PROBES), {index.SCOPED: other}, {})
                    self.assertEqual(states[index.SCOPED], 'partial')
                    self.assertEqual(len(reduced.uncovered(other)), 1)

    def test_block_obligations_and_rejection_sites(self):
        probe = index.PROBES[index.BLOCKS]
        rows = json.loads((self.build / 'blocks.json').read_bytes())
        self.assertEqual(probe.uncovered(rows), [])
        for row in rows:
            with self.subTest(case=row['case']):
                other = [r for r in rows if r is not row]
                labels = dict(probe.requirements)
                del labels[row['case']]
                reduced = replace(probe, cases=tuple(labels), requirements=labels)
                with patch.dict(index.PROBES, {index.BLOCKS: reduced}):
                    states = index._summary(tuple(index.PROBES), {index.BLOCKS: other}, {})
                    self.assertEqual(states[index.BLOCKS], 'partial')
                    self.assertEqual(len(reduced.uncovered(other)), 1)
        by_name = {r['case']: r for r in rows}
        rejection = by_name['Damaged']['rejection']
        source = (self.build / index.BLOCKS).read_bytes()
        for bad in (None, dict(rejection, line=1), dict(rejection, sha256='old')):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                index._check_hits(index.BLOCKS, [dict(by_name['Damaged'], rejection=bad)], source, rejection)
        for name in ('Ordered', 'Damaged', 'Overlap', 'Mismatch', 'Missing', 'Escaped'):
            wrong = dict(by_name[name], hits=by_name['Adjacent']['hits'])
            with self.subTest(name=name), self.assertRaises(ValueError):
                index._check_hits(index.BLOCKS, [wrong], source, rejection)

    def test_reading_obligations_survive_removing_registration_and_record(self):
        probe = index.PROBES[index.READING]
        rows = json.loads((self.build / 'reading.json').read_bytes())
        self.assertEqual(probe.uncovered(rows), [])
        for row in rows:
            with self.subTest(case=row['case']):
                labels = dict(probe.requirements)
                del labels[row['case']]
                reduced = replace(probe, cases=tuple(labels), requirements=labels)
                other = [r for r in rows if r is not row]
                with patch.dict(index.PROBES, {index.READING: reduced}):
                    self.assertEqual(len(reduced.uncovered(other)), 1)
                    states = index._summary(tuple(index.PROBES), {index.READING: other}, {})
                    self.assertEqual(states[index.READING], 'partial')
        by_name = {r['case']: r for r in rows}
        for name, tokens in [('Missing', [4, 7, 6]), ('Ambiguous', [2, 5, 8, 6, 6])]:
            changed = [dict(r, input={'片段': tokens}) if r['case'] == name else r for r in rows]
            self.assertEqual(probe.uncovered(changed), [])
        direct, choice = by_name['ReaderMissing'], by_name['Missing']
        source = (self.build / index.READING).read_bytes()
        for row, other in ((direct, choice), (choice, direct)):
            with self.assertRaises(ValueError):
                index._check_hits(index.READING, [dict(row, hits=other['hits'])], source)

    def test_rule_cases_and_decisions_cannot_disappear(self):
        probe = index.PROBES[index.RULES]
        rows = json.loads((self.build / 'rules.json').read_bytes())
        self.assertEqual({r['case'] for r in rows}, probe.requirements.keys())
        for row in rows:
            with self.subTest(case=row['case']):
                other = [r for r in rows if r is not row]
                states = index._summary(tuple(index.PROBES), {index.RULES: other}, {})
                self.assertEqual(states[index.RULES], 'skipped')
                labels = dict(probe.requirements)
                del labels[row['case']]
                reduced = replace(probe, cases=tuple(labels), requirements=labels)
                with patch.dict(index.PROBES, {index.RULES: reduced}):
                    states = index._summary(tuple(index.PROBES), {index.RULES: other}, {})
                    self.assertEqual(states[index.RULES], 'partial')
                    self.assertEqual(len(reduced.uncovered(other)), 1)
                    if row['case'] == 'SwitchedMany':
                        self.assertEqual(reduced.uncovered(other), ['切换歧义'])
                with self.assertRaises(ValueError):
                    index._check_hits(index.RULES, [dict(row, hits=[1])], (self.build / index.RULES).read_bytes())

    def test_guard_needs_both_conversion_sites_and_correct_writer(self):
        for lang in ('python', 'c'):
            path = f'examples/dialects/personal_{lang}.py'
            probe = index.PROBES[path]
            source = (self.build / path).read_bytes()
            rows = json.loads((self.build / f'question_{lang}.json').read_bytes())
            cases = {r['case']: r for r in rows}
            self.assertFalse(probe.uncovered(rows))
            for i, row in enumerate(rows):
                with self.subTest(lang=lang, case=row['case']):
                    self.assertEqual(len(probe.uncovered(rows[:i] + rows[i + 1:])), 1)
            explicit = cases['SamePlain']
            marker = "return [f'    if {p}.failed:" if lang == 'python' else "lines.append(f'    if ({name}.failed)"
            output, = [n for n, text in enumerate(source.decode().splitlines(), 1) if marker in text]
            for field in ('hits', 'writer_hits'):
                reduced = explicit[field].copy()
                reduced.remove(output)
                with self.subTest(lang=lang, field=field), self.assertRaisesRegex(ValueError, '写出'):
                    index._check_hits(path, [{**explicit, field: reduced}], source)
            conversion = cases['ConvertFailure']
            markers = (("value = Call(location, 'convert'", "value = Call(span(expr), 'convert'") if lang == 'python'
                       else ("put('convert', *m.span())", "put('convert', *m.span(2))"))
            for marker in markers:
                line, = [n for n, text in enumerate(source.decode().splitlines(), 1) if marker in text]
                reduced = conversion['hits'].copy()
                reduced.remove(line)
                with self.subTest(lang=lang, missing=marker), self.assertRaises(ValueError):
                    index._check_hits(path, [dict(conversion, hits=reduced)], source)
            for left, right in [('SamePlain', 'ConvertFailure'), ('PlainSame', 'SamePlain'),
                                ('SameMismatch', 'ConvertMismatch'), ('PlainSuffix', 'Success')]:
                for a, b in ((left, right), (right, left)):
                    with self.subTest(lang=lang, target=a, borrowed=b), self.assertRaises(ValueError):
                        index._check_hits(path, [dict(cases[a], hits=cases[b]['hits'])], source)

    def test_shared_model_has_two_independently_checked_readers(self):
        shared = 'self/question.al'
        page = self.browse(shared)
        self.assertEqual(page.count('Retarget 一致'), 2)
        with patch.dict(index.PROBES, clear=True, **dict(reversed(index.PROBES.items()))):
            self.assertEqual(self.browse(shared), page)
        read = index._read
        for lang, other in (('python', 'c'), ('c', 'python')):
            path = f'examples/dialects/personal_{lang}.py'
            self.assertEqual(self.browse(path).count('### M'), 1)
            bad = f'question_{lang}.json'
            replacement = read(self.build, f'question_{other}.json')
            for data in (None, replacement):
                def altered(root, name, bad=bad, data=data):
                    return data if name == bad else read(root, name)

                with patch.object(index, '_read', altered):
                    failed = set()
                    partial = '\n'.join(index.index(self.root, self.build, self.dialects, at=shared, failures=failed))
                    self.assertEqual(failed, {path})
                    self.assertEqual(partial.count('Retarget 一致'), 1)
                    self.assertIn('记录不可用', partial)

    def test_links_and_routes(self):
        report = json.loads((self.build / 'inventory.json').read_bytes())
        paths = sorted(report['modules'])
        self.assertIn('self/index.py', paths)
        self.assertIn('self/navigation.py', paths)
        page = (self.build / 'index.md').read_text()
        self.assertEqual(page, self.browse())
        components, rest = page.split('## 流程\n')
        flow, cards = rest.split('## 模块\n')
        self.assertEqual(set(re.findall(r'\(#m(\d+)\)', components)), set(map(str, range(len(paths)))))
        self.assertEqual(re.findall(r'^### M(\d+)$', cards, re.MULTILINE), list(map(str, range(len(paths)))))
        self.assertIn(f'(#m{paths.index(index.CURSOR)})', flow)
        for name in ('R1', 'R5', 'dynamic'):
            self.assertIn(name, flow)
        for path in re.findall(r'\]\(([^#][^)]*)\)', page):
            self.assertTrue((self.build / path).is_file(), path)
        route = self.browse('self/response_cursor.al')
        self.assertIn('generated:bin/amoeba → packages/tools/amoeba_tools/__init__.py → packages/cli/amoeba_cli.py', route)
        self.assertIn('→ packages/core/amoeba_core/simulation.py', route)
        self.assertIn('下一项 [63, 405)', route)
        self.assertEqual(self.browse('cursor.log'), route)
        with self.assertRaisesRegex(ValueError, '没有对应'):
            self.browse('absent.py')

    def test_old_log_with_its_own_digests_on_another_build(self):
        report = index.inventory(self.root, self.build, self.dialects)
        other = (json.dumps(dict(report, version='other'), ensure_ascii=False, sort_keys=True) + '\n').encode()
        with self.assertRaisesRegex(ValueError, 'cursor.sha256'):
            index._records(self.root, self.build, report, other, index.CURSOR)

    def test_unregistered_dependency_is_visible_without_saved_evidence(self):
        root = Path(self.enterContext(TemporaryDirectory(dir='/var/tmp')))
        for name in ('self', 'tests', 'examples', 'packages'):
            shutil.copytree(self.root / name, root / name, symlinks=True)
        path = 'packages/core/amoeba_core/_missed.py'
        (root / path).write_bytes(b'# coding: latin-1\n# caf\xe9\nraise AssertionError\n')
        with (root / index.CURSOR).open('a') as source:
            source.write('\nfrom . import _missed\n')
        with patch.object(index, '_cursor', side_effect=AssertionError):
            rows = list(index.diagnose(root, self.build, self.dialects, path))
        self.assertTrue(rows[0].startswith('incomplete'))
        self.assertIn(f'{path} · amoeba-core · unclassified', rows)
        self.assertTrue(any(r.startswith('generated:bin/amoeba → ') and r.endswith(f'{index.CURSOR} → {path}')
                            for r in rows))
        with self.assertRaisesRegex(ValueError, '清点有缺口'):
            list(index.index(root, self.build, self.dialects))

    def test_bad_binding_or_model_does_not_hide_other_modules(self):
        with patch.object(index, '_cursor', side_effect=ValueError('bad binding')):
            page = self.browse()
            self.assertIn('记录不可用：bad binding', page)
            self.assertIn('Boundary 一致', page)
        flow = index._flow

        def broken(build, module):
            if module == index.INDENT:
                raise ValueError('bad model')
            return flow(build, module)

        with patch.object(index, '_flow', broken):
            page = self.browse()
            self.assertIn('记录不可用：bad model', page)
            self.assertIn('R5 一致', page)
            self.assertNotIn('Boundary 一致', page)

    def test_unrelated_cursor_drift_does_not_hide_indentation(self):
        read = index._read

        def altered(root, path):
            return b'old' if path == 'cursor.log' else read(root, path)

        with patch.object(index, '_read', altered):
            self.assertIn('Boundary 一致', self.browse('indent.json'))
            page = self.browse()
            self.assertIn('记录不可用', page)
            self.assertIn('Boundary 一致', page)
            self.assertNotIn('R5 一致', page)

    def test_common_error_still_lists_both_modules_and_signals_failure(self):
        collect = index._records

        def changed(*args, **kwargs):
            rows = collect(*args, **kwargs)
            if args[-1] == index.INDENT:
                rows[1].update(model=True, actual=True, hits=rows[0]['hits'])
            return rows

        failures = set()
        with patch.object(index, '_records', changed):
            page = '\n'.join(index.index(self.root, self.build, self.dialects, failures=failures))
        self.assertEqual(failures, {index.INDENT})
        self.assertIn('Boundary 共同错误', page)
        self.assertIn('R5 一致', page)


class ModelEvidence(unittest.TestCase):
    def test_lower_level_summary_never_drops_missing_paths(self):
        paths = [*index.PROBES, 'private.py']
        for bad in ([], paths + paths, ['packages/core']):
            with self.assertRaises(ValueError):
                index._summary(bad, {}, {})
        rows = [{'case': c, 'model': 1, 'actual': 1, 'expected': 0} for c in ('R1', 'R5')]
        states = index._summary(paths, {index.CURSOR: rows}, {index.INDENT: 'stale'})
        self.assertEqual(states, {**dict.fromkeys(index.PROBES, 'skipped'), index.CURSOR: 'counterexample',
                                  index.INDENT: 'invalid', 'private.py': 'missing'})
        for incomplete in ([], rows[:1], rows[:1] * 2):
            self.assertEqual(index._summary(paths, {index.CURSOR: incomplete}, {})[index.CURSOR], 'skipped')

    def test_fixed_expectation_is_not_taken_from_either_answer(self):
        probe = index.PROBES[index.VERDICT]
        sample = {'case': 'Common', 'kind': 'boundary', 'input': {'model': 1, 'actual': 1, 'expected': 0}, 'expected': '共同错误'}
        row = dict(sample, expectation_source=probe.expectation, model='一致', actual='一致')
        index._check_expected(probe, [row], [sample])
        self.assertEqual(index._verdict(row), '共同错误')
        for change in ({'expectation_source': index.VERDICT}, {'expectation_source': 'self/verdict.al'},
                       {'expected': row['actual']}, {'input': dict(sample['input'], actual=True)},
                       {'input': dict(sample['input'], model=2, actual=2)}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                index._check_expected(probe, [row | change], [sample])

    def test_same_answers_without_computing_them(self):
        probe = index.PROBES[index.VERDICT]
        text = Path(probe.materials[0]).read_text()
        algorithm, entries = text.split('Same()', 1)
        literals = '\n'.join(f'{case}() {{ return {i} }}' for i, case in enumerate(probe.cases))
        for bad in (algorithm + literals, algorithm + '\n'.join(f'{c}() {{ omit }}' for c in probe.cases),
                    text.replace('齐备) {', '齐备) { return 0', 1),
                    text.split('Missing()')[0], text.replace('Same() {', 'Same() { return 0 '),
                    '判同(模型, 实现, 预期, 齐备) { return 0 }\nSame()' + entries):
            with self.subTest(source=bad):
                program, errors = index.parse(bad, 'bad.al')
                self.assertFalse(errors)
                info = index.analyze(program, index.Environment('fixed'))
                with self.assertRaises(ValueError):
                    index._check_model(info, probe)


class HitEvidence(unittest.TestCase):
    def test_wrong_initial_number_is_a_difference_not_a_missing_hit(self):
        path = 'packages/frontend/amoeba_frontend/scoped.py'
        source = Path(path).read_bytes()
        lines = source.decode().splitlines()
        emit = lines.index("        yield use, f'__块{index}'") + 1
        row = {'case': 'Single', 'model': '1', 'actual': '2', 'expected': '1', 'hits': [emit]}
        index._check_hits(path, [row], source)
        self.assertEqual(index._verdict(row), '实现偏差')
        with self.assertRaises(ValueError):
            index._check_hits(path, [dict(row, hits=[1])], source)

    def test_hits_require_the_observed_branch_not_just_entry(self):
        source = b'entry\nread\nappend\nstop\nmissing\n'
        binding = {'regions': [{'id': key, 'end': source.index(text) + 1}
                               for key, text in zip(('取值', '记入', '耗尽', '缺项序号'),
                                                    (b'read', b'append', b'stop', b'missing'), strict=True)]}
        rows = [{'case': 'R1', 'hits': [2, 3]}, {'case': 'R5', 'hits': [2, 3, 4, 5]}]
        index._check_hits(index.CURSOR, rows, source, binding)
        for bad in ([1], [999999], [2, 3], [2, 3, 4, 5, 5]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                index._check_hits(index.CURSOR, [rows[0], dict(rows[1], hits=bad)], source, binding)
        source = (b'entry\nraise LayoutError(line if not eof else pos, pos,\nblocks.append((depth, line, prefix, parent))'
                  b"\nblocks.pop()\nyield Token('RBRACE', '}', end, end_pos=end)")
        rows = [{'case': 'Normal', 'actual': True, 'hits': [3, 4, 5]}, {'case': 'Boundary', 'actual': False, 'hits': [2]}]
        index._check_hits(index.INDENT, rows, source)
        for bad in ([1], [3], [999999]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                index._check_hits(index.INDENT, [rows[0], dict(rows[1], hits=bad)], source)


class StaleMaterials(BuildCase):
    def test_missing_checker_evidence_does_not_hide_other_modules(self):
        read = index._read
        with patch.object(index, '_read', lambda root, p: None if p == 'verdict.json' else read(root, p)):
            page = self.browse()
        self.assertIn('R5 一致', page)
        self.assertIn('Boundary 一致', page)
        self.assertIn('记录不可用', page)
        self.assertNotIn('Common 一致', page)

    def test_stale_materials(self):
        read = index._read
        for changed in ('inventory.json', 'cursor.log', 'examples/retry/cases/cases.json'):
            def altered(root, path, changed=changed):
                data = read(root, path)
                return data + b' ' if path == changed and root == self.build else data

            with self.subTest(changed=changed), patch.object(index, '_read', altered), self.assertRaises(ValueError):
                self.browse('cursor.log')
