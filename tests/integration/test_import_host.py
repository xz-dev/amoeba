from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import amoeba_cli
from amoeba_sdk import Function, Import, Name, Program, Span


class ImportHost(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.entry = self.root / 'app/main.al'
        self.entry.parent.mkdir()
        self.entry.write_bytes(b'\r\n  main')
        self.paths = {}

    def parse(self, text, source):
        span = Span(source, text.index('  ') + 2, len(text))
        name = Path(source).stem
        imports = tuple(Import(span, path, Name(span, f'lib{i}'), qualified=True)
                        for i, path in enumerate(self.paths.get(name, ())))
        return Program((Function(span, name, (), ()),), imports), ()

    def check(self, *args, status=0):
        argv = ['amoeba', 'check', str(self.entry), '--entry', 'main', '--scope', 'all', '--json', *args]
        with (patch('sys.argv', argv), redirect_stdout(StringIO()) as output,
              patch.object(amoeba_cli, 'parse', self.parse),
              patch.object(amoeba_cli, 'analyze', wraps=amoeba_cli.analyze) as analyze):
            self.assertEqual(amoeba_cli.main(), status, output.getvalue())
        self.program = analyze.call_args.args[0]
        return json.loads(output.getvalue())

    def test_single_file_snapshot_and_report_are_unchanged(self):
        report = self.check()
        self.assertEqual(report['snapshot'], sha256(b'[[], null]\0' + self.entry.read_bytes()).hexdigest())
        self.assertNotIn('bindings', report)

    def test_only_explicit_files_once_even_with_aliases_and_cycle(self):
        folder = self.entry.parent
        lib = folder / 'a b/c.d.al'
        lib.parent.mkdir()
        lib.write_bytes(b'  lib')
        (folder / 'alias.al').symlink_to(lib)
        (folder / 'ignored.al').write_bytes(b'\xff')
        leaf = folder / 'leaf.al'
        leaf.write_bytes(b'  leaf')
        self.paths = {'main': ['./a b/c.d.al', './alias.al'], 'c.d': ['../leaf.al'], 'leaf': ['./main.al']}
        report = self.check()
        self.assertEqual(self.program.root, str(self.entry))
        self.assertCountEqual([f.span.source for f in self.program.functions],
                              list(map(str, (self.entry, lib, leaf))))
        self.assertCountEqual([i.target for i in self.program.imports],
                              list(map(str, (lib, lib, leaf, self.entry))))
        self.assertEqual(report['bindings'], [])
        leaf.write_bytes(b'  changed')
        self.assertNotEqual(self.check()['snapshot'], report['snapshot'])

    def test_only_relative_paths_to_regular_files_within_root(self):
        shared = self.root / 'shared.al'
        shared.write_bytes(b'  shared')
        (self.entry.parent / 'link.al').symlink_to(shared)
        for path in ('main.al', str(self.entry), '../shared.al', './link.al', './', './missing.al'):
            with self.subTest(path=path):
                self.paths = {'main': [path]}
                d, = self.check(status=1)['diagnostics']
                self.assertEqual((d['code'], d['source'], d['line'], d['column']),
                                 ('import_error', str(self.entry), 2, 3))
        self.paths = {'main': ['../shared.al']}
        self.check('--root', str(self.root))
        self.assertEqual(self.program.imports[0].target, str(shared))

    def test_bad_encoding_points_to_nested_import(self):
        lib = self.entry.parent / 'lib.al'
        lib.write_bytes(b'\n\n\n  lib')
        (lib.parent / 'bad.al').write_bytes(b'\xff')
        self.paths = {'main': ['./lib.al'], 'lib': ['./bad.al']}
        d, = self.check(status=1)['diagnostics']
        self.assertEqual((d['source'], d['line'], d['column']), (str(lib), 4, 3))
        self.assertIn('bad.al', d['message'])
