"""Check dependencies by lexical use, including callable values."""

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import amoeba_cli


class SelectedDefinitions(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir='/var/tmp')))
        self.main = self.root / 'main.al'

    def check(self, *flags, status=0):
        args = ['amoeba', 'check', str(self.main), '--entry', 'run', '--json', *flags]
        with patch('sys.argv', args), redirect_stdout(StringIO()) as out:
            self.assertEqual(amoeba_cli.main(), status, out.getvalue())
        return json.loads(out.getvalue())

    def test_check_does_not_parse_the_unused_body(self):
        self.main.write_text('run(){return good()} bad(){§} good(){return 42}')
        with patch.object(amoeba_cli, 'parse', side_effect=AssertionError('full parse')):
            report = self.check()
        self.assertEqual([d['name'] for d in report['checked']], ['run', 'good'])
        self.assertEqual(self.check('--scope', 'all', status=1)['diagnostics'][0]['code'], 'syntax_error')

    def test_first_class_operation_is_a_dependency(self):
        self.main.write_text('from ./lib.al import fee\nrun(){return apply(op=fee)} apply(op){return op()}')
        (self.root / 'lib.al').write_text('fee(){return missing()}')
        report = self.check(status=1)
        self.assertEqual(report['diagnostics'][0]['message'], 'missing')
        self.assertEqual({d['name'] for d in report['checked']}, {'run', 'apply', 'fee'})

    def test_unrelated_class_and_second_alias_do_not_expand(self):
        self.main.write_text('import ./shared.al as a\nimport ./shared.al as b\n'
                             'run(){return a.ok()+b.more()} class Other(){missing(){return typo()}}')
        (self.root / 'shared.al').write_text('ok(){return 1} more(){return 2} unused(){§}')
        report = self.check()
        self.assertEqual({d['name'] for d in report['checked']}, {'run', 'ok', 'more'})
        self.assertEqual(len(report['sources']), 2)

    def test_unrequested_missing_import_is_not_a_dependency_of_a_nested_method(self):
        self.main.write_text('from ./unused.al import get\nclass Counter(n){value=n get(){return this.value}} '
                             'run(){c=Counter(n=1) return c.get()}')
        self.assertEqual(self.check()['sources'], [str(self.main)])
        self.assertEqual(self.check('--scope', 'all', status=1)['diagnostics'][0]['code'], 'import_error')
