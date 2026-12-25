"""Check the reference Python target using only the offline standard library."""

from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import sys
import unittest


def run_python(source, executable=sys.executable):
    return subprocess.run(
        [executable, '-I', '-B', '-S', '-'], input=source,
        capture_output=True, encoding='utf-8', timeout=10,
    )


class PythonTarget(unittest.TestCase):
    def test_pinned_interpreter_runs_unicode(self):
        result = run_python('import sys\n值 = 3\nprint(sys.implementation.name, sys.version.split()[0], 值 + 1)')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'cpython 3.14.11 4')

    def test_syntax_error_prevents_execution(self):
        result = run_python('print(1)\nif : pass')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('SyntaxError', result.stderr)
        self.assertEqual(result.stdout, '')

    def test_runtime_error_is_not_a_syntax_error(self):
        result = run_python('print(1)\nraise ValueError(2)')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('ValueError: 2', result.stderr)
        self.assertEqual(result.stdout.strip(), '1')

    def test_missing_tool_is_not_a_program_failure(self):
        with TemporaryDirectory() as empty:
            with self.assertRaises(FileNotFoundError):
                run_python('print(1)', Path(empty) / 'python')
