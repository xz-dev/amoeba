"""A proposed external command is data, never permission to run it."""

from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from amoeba_cli import main


class Preview(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(TemporaryDirectory(dir='/var/tmp')))
        self.root = self.work / 'project'
        self.root.mkdir()
        self.source = self.root / 'a b.awk'
        self.source.write_bytes(b'# private source text\r\n')
        self.command = ['/usr/bin/gawk', '--sandbox', '-f', '/input/a b.awk']

    def preview(self, *args, source=None, stdin='101\n99\n', status=1):
        argv = ['amoeba', 'preview', '--json', '--root', str(self.root), '--source',
                source or self.source.name, '--stdin', stdin, '--', *args]
        with (patch.object(sys, 'argv', argv), patch.dict(os.environ, TOKEN='ambient-secret'),
              patch('subprocess.Popen') as launch, patch('os.system') as shell,
              redirect_stdout(StringIO()) as output):
            self.assertEqual(main(), status)
        launch.assert_not_called()
        shell.assert_not_called()
        self.assertNotIn('ambient-secret', output.getvalue())
        self.assertNotIn('private source text', output.getvalue())
        return json.loads(output.getvalue())

    def test_exact_plan_does_not_report_an_observation(self):
        result = self.preview(*self.command)
        self.assertEqual(result['status'], 'preview')
        self.assertNotIn('authorized', result)
        self.assertEqual(result['real_observation'], 'not_observed')
        self.assertNotIn('exit_code', result)
        plan = result['plan']
        self.assertEqual(plan, dict(argv=self.command, project=str(self.root), source=self.source.name,
                                   stdin='101\n99\n', source_sha256=sha256(self.source.read_bytes()).hexdigest()))

    def test_special_text_and_changed_inputs_do_not_grant_permission(self):
        text = '$(echo "$TOKEN"); * > out\n'
        argv = [*self.command, text, '--allow-simulation', '--json']
        first = self.preview(*argv, stdin=text)
        self.assertEqual(first['plan']['argv'], argv)
        self.assertEqual(first['plan']['stdin'], text)
        second = self.preview(*argv)
        self.source.write_bytes(b'# another revision\n')
        third = self.preview(*argv)
        self.assertEqual(len({r['plan_sha256'] for r in (first, second, third)}), 3)
        self.assertTrue(all(r['real_observation'] == 'not_observed' for r in (first, second, third)))
        self.assertEqual(list(self.root.iterdir()), [self.source])

    def test_only_a_regular_file_under_direct_directories_is_an_input(self):
        folder = self.root / 'sub'
        folder.mkdir()
        entry = self.source.rename(folder / 'input')
        (self.root / 'redirect').symlink_to(folder, target_is_directory=True)
        command = ['/usr/bin/gawk', '--sandbox', '-f', '/input/sub/input']
        report = self.preview(*command, source='sub/input')
        self.assertEqual(report['plan']['source_sha256'], sha256(entry.read_bytes()).hexdigest())
        for source in ('redirect/input', 'sub', '.'):
            self.assertEqual(self.preview(*command, source=source, status=2)['status'], 'error')

    def test_refuse_redirected_source_and_missing_command(self):
        self.preview(status=2)
        (self.root / 'alias').symlink_to(self.source)
        for source in ('alias', '../outside', str(self.source)):
            self.assertEqual(self.preview(*self.command, source=source, status=2)['status'], 'error')
