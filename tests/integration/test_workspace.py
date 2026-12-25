"""Saving and loading changes must not take over a live request."""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
from queue import Queue
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from amoeba_session import capture, start, ConfirmationRequired, Pause


ORDERS = Path(__file__).resolve().parents[2] / 'examples/retry/cases/orders.al'


class Workspace(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir='/var/tmp')))
        self.main = self.root / '入口.al'
        self.main.write_text('from ./报表.al import 本月订单\n入口(月份){return 本月订单(当前月份=月份)}')
        self.report = self.root / '报表.al'
        self.report.write_text('from ./订单.al import 本月订单实现\n本月订单(当前月份){return 本月订单实现(当前月份=当前月份)}')
        self.orders = self.root / '订单.al'
        self.old = ORDERS.read_text().replace('本月订单(', '本月订单实现(')
        self.new = self.old.replace('超时最多重试=3', '超时最多重试=0')
        self.orders.write_text(self.old)
        self.language = self.root / '语言'
        self.language.write_bytes(b'one')
        self.a = capture(self.main, externals=('客户端.查询',), timeout_field='超时',
                         language_files=(self.language,))

    def test_content_checks_cover_late_replacements_but_ignore_other_files(self):
        with start(self.a) as run:
            p = run.begin('入口', args=(6,), responses='T')
            self.assertIsInstance(p, Pause)
            (self.root / '无关.al').write_text('x(){omit}')
            self.assertFalse(run.recheck().changes)
            at = self.language.stat().st_mtime_ns
            replacement = self.root / 'replacement'
            replacement.write_bytes(b'two')
            os.utime(replacement, ns=(at, at))
            replacement.replace(self.language)
            notice = run.recheck()
            self.assertEqual((notice.run_id, notice.version), (p.run_id, self.a.version))
            self.assertEqual(notice.changes, {self.language: 'modified'})
            self.assertIn(self.orders, notice.checked)
            self.assertIn('未检查', notice.limit)
            self.orders.unlink()
            self.assertEqual(run.recheck().changes[self.orders], 'deleted')
            self.assertEqual(run.reply(p, 'S', origin='review').simulation.result, 'S')

    def test_watcher_is_independent_of_the_host_request_channel(self):
        with start(self.a) as run:
            # Hold the query at the receive boundary, after dispatch but before it returns.
            sent, release = Event(), Event()
            recv = run._host.recv
            def hold():
                sent.set()
                if not release.wait(10):
                    raise TimeoutError('workspace check blocked by the run')
                return recv()
            notices = Queue()
            with patch.object(run._host, 'recv', hold), ThreadPoolExecutor(1) as pool:
                future = pool.submit(run.begin, '入口', args=(6,), responses='T')
                try:
                    self.assertTrue(sent.wait(5))
                    with run.watch(notices.put, interval=0.02):
                        self.orders.write_text(self.new)
                        notice = notices.get(timeout=5)
                        self.assertEqual(notice.changes, {self.orders: 'modified'})
                        self.assertFalse(future.done())
                finally:
                    release.set()
                p = future.result(timeout=5)
            self.assertEqual(notice.run_id, p.run_id)
            self.assertEqual(run.reply(p, 'S', origin='review').simulation.result, 'S')

    def test_candidate_must_match_the_notice_not_just_both_captures(self):
        with start(self.a) as run:
            self.orders.write_text(self.new)
            notice = run.recheck()
            count = 0

            def switched(*args, **kwargs):
                nonlocal count
                count += 1
                self.orders.write_text(self.old.replace('超时最多重试=3', '超时最多重试=1'))
                candidate = capture(*args, **kwargs)
                if count == 2:
                    self.orders.write_text(self.new)
                return candidate

            with patch('amoeba_session.capture', switched):
                with self.assertRaises(ConfirmationRequired):
                    run.load('入口', notice)

    def test_load_cannot_rebase_the_project_root(self):
        project = self.root / 'project'
        project.mkdir()
        entry = project / '入口.al'
        entry.write_text('入口(){return 1}')
        with start(capture(entry)) as run:
            project.rename(self.root / 'saved')
            other = self.root / 'other'
            other.mkdir()
            (other / '入口.al').write_text('入口(){return 2}')
            project.symlink_to(other)
            notice = run.recheck()
            self.assertEqual(notice.changes[entry], 'outside_root')
            with patch.object(Path, 'read_bytes', side_effect=AssertionError('read outside root')):
                with self.assertRaises(OSError):
                    run.load('入口', notice)
            self.assertEqual(run.inquire('入口', args=()).simulation.result, 1)

    def test_candidate_checks_a_new_dependency_again_before_publication(self):
        extra = self.root / 'extra.al'
        extra.write_text('值(){return 1}')
        with start(self.a) as a:
            point = a.begin('入口', args=(6,), responses='T')
            self.main.write_text('from ./extra.al import 值\n入口(月份){return 值()}')
            notice = a.recheck()
            self.assertNotIn(extra, notice.checked)
            with self.assertRaises(ConfirmationRequired) as first:
                a.load('入口', notice)
            self.assertIn(extra, first.exception.files)
            extra.write_text('值(){return 3}')
            with self.assertRaises(ConfirmationRequired) as second:
                a.load('入口', notice, confirm=first.exception.version)
            self.assertNotEqual(first.exception.version, second.exception.version)
            original = type(a).inquire

            def edit_after_check(candidate, entry):
                result = original(candidate, entry)
                extra.write_text('值(){return 2}')
                return result

            with patch.object(type(a), 'inquire', edit_after_check):
                with self.assertRaises(ConfirmationRequired) as third:
                    a.load('入口', notice, confirm=second.exception.version)
            b = a.load('入口', notice, confirm=third.exception.version)
            with start(b) as fresh:
                self.assertEqual(fresh.inquire('入口', args=(6,)).simulation.result, 2)
            self.assertEqual(a.reply(point, 'S', origin='reader').simulation.result, 'S')

    def test_ignores_unselected_symlink_targets_and_reports_replacement(self):
        other = self.root / 'other'
        other.write_bytes(b'not selected')
        with start(self.a) as run:
            self.language.unlink()
            self.language.symlink_to(other)
            original = Path.read_bytes
            def read(path):
                self.assertNotEqual(path, other)
                return original(path)
            with patch.object(Path, 'read_bytes', read):
                self.assertEqual(run.recheck().changes[self.language], 'retargeted')

    def test_fill_one_hole_while_the_original_definition_stays_omitted(self):
        self.main.write_text('g(x){omit} f(x){return g(x=x)+1}')
        with start(capture(self.main)) as a:
            p = a.begin('f', args=(3,))
            self.main.write_text('g(x){return x+2} f(x){return g(x=x)+1}')
            with start(a.load('f', a.recheck())) as b:
                self.assertEqual(b.inquire('f', args=(3,)).simulation.result, 6)
            self.assertEqual(a.reply(p, 4, origin='reader').simulation.result, 5)
            self.assertEqual(a.inquire('f', args=(3,)).status, 'pending')

    def test_a_survives_failed_load_and_b_starts_from_its_own_input(self):
        with start(self.a) as a:
            p = a.begin('入口', args=(6,), responses='T')
            self.assertEqual((p.request.number, len(p.request.events)), (2, 1))
            self.assertEqual(dict(p.request.locals)['剩余次数'], 2)
            self.assertEqual(p.request.span.source, str(self.orders))
            self.orders.write_text(self.new)
            notice = a.recheck()
            self.orders.write_text(self.new.replace('客户端.查询', '客户端.查洵'))
            with self.assertRaisesRegex(ValueError, 'changed'):
                a.load('入口', notice)
            with self.assertRaisesRegex(ValueError, 'unresolved_call'):
                a.load('入口', a.recheck())
            self.orders.unlink()
            with self.assertRaises(FileNotFoundError):
                a.load('入口', a.recheck())
            self.orders.write_text(self.new)
            b_snapshot = a.load('入口', a.recheck())
            self.assertNotEqual(b_snapshot.version, self.a.version)
            self.assertEqual(len(p.request.events), 1)
            with start(b_snapshot) as b:
                ready = b.inquire('入口')
                self.assertEqual((ready.status, ready.simulation), ('not_computed', None))
                new = b.inquire('入口', args=(6,), responses='TS')
                self.assertEqual((new.simulation.result, new.simulation.remaining), ('T', ('S',)))
                self.assertEqual(len(new.simulation.events), 1)
                self.assertEqual(new.simulation.supplements, ())
            old = a.reply(p, 'S', origin='reader')
            self.assertEqual((old.version, old.simulation.result), (self.a.version, 'S'))
            self.assertEqual([e.response for e in old.simulation.events], ['T', 'S'])
            self.assertEqual(old.simulation.events[0], p.request.events[0])
            self.assertEqual(old.simulation.supplements[0].number, 2)
        for snapshot, actual in ((self.a, old), (b_snapshot, new)):
            with start(snapshot) as fresh:
                cold = fresh.inquire('入口', args=(6,), responses='TS')
                self.assertEqual((cold.version, cold.simulation.result, cold.simulation.events, cold.simulation.remaining),
                                 (actual.version, actual.simulation.result, actual.simulation.events, actual.simulation.remaining))
        with self.assertRaises(RuntimeError):
            a.reply(p, 'S', origin='reader')
