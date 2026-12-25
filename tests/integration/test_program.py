import unittest
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from amoeba_core.quotation import quote
from amoeba_program import adopt, preview
from amoeba_sdk import Span
from amoeba_session import capture


class Program(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory(dir='/var/tmp')))
        self.path = root / '报表.al'
        self.lib = root / '库.al'
        self.lib.write_text('查(){return 4}\n', encoding='utf-8')
        self.text = ('import ./库.al as 库\r\neffect 订单(月)\r\n// 3 不动\r\n'
                     '日报(){return 订单(月=3)}\r\n月报(){return 订单(月=3)}\r\n'
                     '另(){return 12}\r\n取(){return 库.查()}')
        self.path.write_bytes(self.text.encode())
        self.snapshot = capture(self.path)
        self.graph = quote(self.snapshot.analysis(), length=len(self.text)).graph
        self.root = self.part(0)
        self.month = self.node('3', self.text.index('月报'))
        self.other = self.node('12')
        self.parts = [dict(self.root, 止=self.month['起']), self.other,
                      dict(self.root, 起=self.month['止'])]

    def part(self, index):
        attrs = dict(self.graph.vertices[index].attributes)
        return {'版本': attrs['版本'], '编号': index, '起': attrs['起'], '止': attrs['止']}

    def node(self, text, offset=0):
        start = self.text.index(text, offset)
        span = Span(str(self.path), start, start + len(text))
        return self.part(self.graph.sources.index(span))

    def test_review_then_rederive_without_effects_or_disk_reads(self):
        with (patch('amoeba_session.simulate', side_effect=AssertionError),
              patch('amoeba_core.simulate', side_effect=AssertionError)):
            draft = preview(self.snapshot, self.parts)
            self.assertEqual(draft, preview(self.snapshot, self.parts))
            self.assertEqual(draft.version, self.snapshot.version)
            self.assertIn('-月报(){return 订单(月=3)}\r\n+月报(){return 订单(月=12)}\r\n', draft.diff)
            self.assertIn(' 取(){return 库.查()}\n\\ No newline at end of file\n', draft.diff)
            self.assertEqual(self.path.read_bytes(), self.text.encode())
            self.parts[1]['编号'] = 0
            self.parts.clear()
            with self.assertRaises(FrozenInstanceError):
                draft.diff = ''
            self.lib.unlink()
            revised = adopt(self.snapshot, draft)
        expected = self.text.replace('月报(){return 订单(月=3)}', '月报(){return 订单(月=12)}')
        self.assertEqual(revised.read(self.path), expected.encode())
        self.assertEqual(draft.candidate, revised.version)
        self.assertNotEqual(revised.version, draft.version)
        self.assertEqual(self.path.read_bytes(), self.text.encode())
        self.assertEqual(self.snapshot.read(self.path), self.text.encode())
        self.assertFalse(revised.analysis().diagnostics)
        old = [f.span for f in self.snapshot.analysis().program.functions]
        new = [f.span for f in revised.analysis().program.functions]
        self.assertTrue(any(s.source == str(self.lib) for s in old))
        self.assertEqual(draft.recheck, tuple((self.snapshot.version, s) for s in old)
                         + tuple((revised.version, s) for s in new))
        with self.assertRaises(ValueError):
            adopt(revised, draft)

    def test_equal_width_edit_keeps_identical_ranges_under_both_versions(self):
        parts = [dict(self.root, 止=self.other['起']), self.month, self.month,
                 dict(self.root, 起=self.other['止'])]
        draft = preview(self.snapshot, parts)
        revised = adopt(self.snapshot, draft)
        self.assertEqual(revised.read(self.path), self.text.replace('12', '33').encode())
        spans = tuple(f.span for f in self.snapshot.analysis().program.functions)
        old = tuple((self.snapshot.version, s) for s in spans)
        new = tuple((revised.version, s) for s in spans)
        self.assertEqual(draft.recheck, old + new)
        with self.assertRaises(ValueError):
            adopt(self.snapshot, replace(draft, recheck=old + old))

    def test_reorder_and_repeat_nodes_with_exact_origins(self):
        a, _, b = self.parts
        parts = [a, self.other, self.month, self.other, b]
        draft = preview(self.snapshot, parts)
        text = adopt(self.snapshot, draft).read(self.path).decode()
        self.assertIn('月报(){return 订单(月=12312)}', text)
        cursor = 0
        for (new, old), part in zip(draft.origins, parts, strict=True):
            self.assertEqual(old, Span(str(self.path), part['起'], part['止']))
            self.assertEqual(new, Span(str(self.path), cursor, cursor + old.end - old.start))
            self.assertEqual(text[new.start:new.end], self.text[old.start:old.end])
            cursor = new.end
        self.assertEqual(cursor, len(text))

    def test_preview_rejects_same_range_from_another_root(self):
        text = 'f(){return f()}\nimport ./库.al as B\n'
        lib = 'g(){return g()}\n'
        self.path.write_text(text, encoding='utf-8')
        self.lib.write_text(lib, encoding='utf-8')
        snapshot = capture(self.path)
        self.graph = quote(snapshot.analysis(), length=len(text)).graph
        local = self.part(1)
        self.graph = quote(capture(self.path).analysis(), length=len(text)).graph
        self.assertEqual(local, self.part(1))
        self.assertEqual(preview(snapshot, [local]).origins[0][1], self.graph.sources[1])
        self.graph = quote(snapshot.analysis(source=self.lib), length=len(lib)).graph
        foreign = self.part(1)
        self.assertEqual(local, dict(foreign, 版本=local['版本']))
        with self.assertRaises(ValueError):
            preview(snapshot, [foreign])
        self.assertNotEqual(local['版本'], foreign['版本'])

    def test_review_final_crlf_removal(self):
        text = '甲(){return 1}\r\n'
        snapshot = self.snapshot.with_source(text.encode())
        graph = quote(snapshot.analysis(), length=len(text)).graph
        part = {'版本': dict(graph.vertices[0].attributes)['版本'], '编号': 1, '起': 0, '止': len(text) - 2}
        draft = preview(snapshot, [part])
        with self.assertRaises(ValueError):
            preview(snapshot, [dict(part, 编号=True)])
        self.assertIn('-甲(){return 1}\r\n+甲(){return 1}\n\\ No newline at end of file\n', draft.diff)

    def test_refuse_changed_review_and_bool_coordinates(self):
        draft = preview(self.snapshot, self.parts)
        first, *rest = draft.origins
        for bad in (None, replace(draft, diff=''), replace(draft, version=''),
                    replace(draft, candidate=''), replace(draft, recheck=draft.recheck[:-1]),
                    replace(draft, origins=tuple(rest)),
                    replace(draft, origins=((replace(first[0], start=False), first[1]), *rest)),
                    replace(draft, parts=((self.root['版本'], False, 0, first[1].end), *draft.parts[1:]))):
            with self.assertRaises(ValueError):
                adopt(self.snapshot, bad)

    def test_reject_bad_records_and_invalid_programs(self):
        a, p, b = self.parts
        foreign = next(self.part(i) for i, s in enumerate(self.graph.sources)
                       if s.source == str(self.lib) and s.end - s.start == 1)
        for bad in (None, [], tuple(self.parts), [self.root], [a, self.month, b],
                    [a, p, b, p], [self.node('取(){return 库.查()}')],
                    [dict(a, 止=p['起'] + 1), self.month, dict(b, 起=p['止'])],
                    [a, foreign, b], [a, {}, b], [a, 1, b],
                    [a, dict(p, 多=0), b], [a, dict(p, 版本=p['版本'] + 1), b],
                    [a, dict(p, 编号=len(self.graph.vertices)), b], [a, dict(p, 编号=-1), b],
                    [a, dict(p, 编号=0), b], [a, dict(p, 止=p['止'] - 1), b],
                    [a, dict(p, 止=p['起']), b], [a, p, dict(b, 止=len(self.text) + 1)],
                    [dict(a, 起=False), p, b], [a, dict(p, 起=float(p['起'])), b]):
            with self.subTest(parts=bad), self.assertRaises(ValueError):
                preview(self.snapshot, bad)
