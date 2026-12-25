import json
import unittest
from contextlib import redirect_stdout
from importlib import metadata
from io import StringIO
from pathlib import Path
from unittest.mock import Mock, patch

import amoeba_tools


class ToolsEntry(unittest.TestCase):
    def setUp(self):
        self.distribution = self.enterContext(patch.object(metadata, 'distribution'))
        self.output = self.enterContext(redirect_stdout(StringIO()))

    def test_help_and_explicit_factory_skip_discovery(self):
        with patch('sys.argv', ['amoeba', '--help']), self.assertRaises(SystemExit) as exit:
            amoeba_tools.main()
        self.assertEqual(exit.exception.code, 0)
        self.assertIn('--format', self.output.getvalue())
        factory = Mock(return_value=1)
        with patch('sys.argv', ['amoeba', '--format', 'main.al']):
            self.assertEqual(amoeba_tools.main(factory=factory), 1)
        self.assertEqual(factory.call_args.args[0].format, Path('main.al'))
        self.distribution.assert_not_called()

    def test_standalone_json(self):
        self.distribution.side_effect = metadata.PackageNotFoundError('amoeba-cli')
        with patch('sys.argv', ['amoeba', 'read', 'main.al', '--json']):
            self.assertEqual(amoeba_tools.main(), 2)
        report = json.loads(self.output.getvalue())
        self.assertEqual(report['error'], 'missing_component')
        self.assertIn('amoeba-cli', report['message'])

    def test_only_exact_cli_entry_loads(self):
        expected = metadata.EntryPoint('default', 'amoeba_cli:command', 'amoeba.tools')
        others = (metadata.EntryPoint('other', expected.value, expected.group),
                  metadata.EntryPoint(expected.name, 'other:command', expected.group),
                  metadata.EntryPoint(expected.name, expected.value, 'other'))
        with (patch('sys.argv', ['amoeba', 'read', 'main.al']),
              patch.object(metadata.EntryPoint, 'load', autospec=True) as load):
            self.distribution.return_value.entry_points = metadata.EntryPoints(others)
            self.assertEqual(amoeba_tools.main(), 2)
            self.distribution.assert_called_once_with('amoeba-cli')
            load.assert_not_called()
            self.distribution.return_value.entry_points = metadata.EntryPoints((*others, expected))
            load.return_value.return_value = 0
            self.assertEqual(amoeba_tools.main(), 0)
            load.assert_called_once_with(expected)
            self.assertEqual(load.return_value.call_args.args[0].action, 'read')
