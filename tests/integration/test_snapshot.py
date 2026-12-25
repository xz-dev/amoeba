import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from amoeba_core import simulate
from amoeba_sdk import Analysis
from amoeba_session import capture, start


class Snapshot(unittest.TestCase):
    def setUp(self):
        work = Path(self.enterContext(tempfile.TemporaryDirectory(dir='/var/tmp')))
        self.root = work / 'project'
        self.root.mkdir()
        self.main = self.root / 'main.al'
        self.main.write_text('from ./middle.al import 中间\n入口(){return 中间()}')
        self.middle = self.root / 'middle.al'
        self.middle.write_text('from ./leaf.al import 取值\n中间(){return 取值()}')
        self.leaf = self.root / 'leaf.al'
        self.language = self.root / 'extra.py'
        self.artifact = self.root / 'generated.bin'
        self.late = self.root / 'extra.al'
        self.original = {
            self.leaf: '取值(){return 1}'.encode(),
            self.language: b'value = 1',
            self.artifact: b'\xff1',
            self.late: '晚(){return 3}'.encode(),
        }
        self.changed = {
            self.leaf: '取值(){return 2}'.encode(),
            self.language: b'value = 2',
            self.artifact: b'\xff2',
            self.late: '晚(){return 4}'.encode(),
        }
        for path, data in self.original.items():
            path.write_bytes(data)

    def capture(self):
        return capture(self.main, root=self.root, language_files=(self.language,),
                       artifacts=(self.artifact,), late=(self.late,))

    def test_analysis_and_reads_use_the_captured_bytes(self):
        a = self.capture()
        for path, data in self.changed.items():
            path.write_bytes(data)
        b = self.capture()
        self.assertNotEqual(a.version, b.version)

        for snapshot, main, late in ((a, 1, 3), (b, 2, 4)):
            info = snapshot.analysis('入口')
            self.assertIsInstance(info, Analysis)
            self.assertEqual(simulate(info, '入口', [], []).result, main)
            info = snapshot.analysis('晚', source=self.late)
            self.assertIsInstance(info, Analysis)
            self.assertEqual(simulate(info, '晚', [], []).result, late)

        for path in self.root.iterdir():
            path.unlink()
        for path, data in self.original.items():
            self.assertEqual(a.read(path), data)
            self.assertEqual(b.read(path), self.changed[path])

    def test_host_does_not_import_a_project_artifact_named_like_a_tool(self):
        tools = {str(Path(sys.modules[name].__file__).parent.parent)
                 for name in ('amoeba_core', 'amoeba_sdk', 'amoeba_frontend')}
        tools.add(str(Path(sys.modules['amoeba_session'].__file__).parent))
        script = '''
import sys
from pathlib import Path
sys.path[:0] = sys.argv[1:]
from amoeba_session import capture, start
if __name__ == '__main__':
    sys.path.insert(0, str(Path.cwd()))
    artifact = Path('amoeba_core.py')
    artifact.write_text('raise AssertionError("project artifact executed")')
    a = capture(Path('main.al'), artifacts=(artifact,))
    with start(a) as run:
        assert run.inquire('入口', args=()).simulation.result == 1
        assert run.read(artifact) == artifact.read_bytes()
'''
        proc = subprocess.run([sys.executable, '-IB', '-c', script, *sorted(tools)],
                              cwd=self.root, capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn('project artifact executed', proc.stderr)

    def test_captured_host_rejects_a_replaced_interpreter_module(self):
        # Alter only a private copy of the installed trusted tools, not a project input.
        tools = self.root.parent / 'tools'
        tools.mkdir()
        for module in ('amoeba_cli', 'amoeba_session', 'amoeba_core', 'amoeba_sdk', 'amoeba_frontend'):
            path = Path(sys.modules[module].__file__)
            if path.name == '__init__.py':
                shutil.copytree(path.parent, tools / module, ignore=shutil.ignore_patterns('__pycache__'))
            else:
                shutil.copyfile(path, tools / path.name)
        script = '''
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from amoeba_session import capture, start
snapshot = capture(Path(sys.argv[2]))
module = Path(sys.argv[1]) / 'amoeba_core/simulation.py'
text = module.read_text()
assert 'return _Object(node.value)' in text
module.write_text(text.replace('return _Object(node.value)', 'return _Object(99)'))
try:
    with start(snapshot) as run:
        raise AssertionError(run.inquire('入口', args=()).simulation.result)
except RuntimeError as exc:
    assert 'tool' in str(exc), exc

# A timestamp cache for a different same-size version cannot override pinned source.
import os, py_compile
original = text.encode()
changed = original.replace(b'_Object(node.value)', b'_Object(99        )')
assert len(changed) == len(original) and changed != original
module.write_bytes(changed)
os.utime(module, (1700000000, 1700000000))
py_compile.compile(str(module), doraise=True, invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP)
module.write_bytes(original)
os.utime(module, (1700000000, 1700000000))
with start(snapshot) as run:
    result = run.inquire('入口', args=()).simulation.result
    assert result == 1, result
'''
        proc = subprocess.run([sys.executable, '-IB', '-c', script, tools, self.main],
                              capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_two_live_hosts_first_use_their_own_deferred_imports(self):
        a = self.capture()
        with start(a) as first:
            for path, data in self.changed.items():
                path.write_bytes(data)
            b = self.capture()
            with start(b) as second:
                self.assertEqual(len({os.getpid(), first.pid, second.pid}), 3)
                for path in self.root.iterdir():
                    path.unlink()
                for run, version, value, late, files in (
                    (second, b.version, 2, 4, self.changed),
                    (first, a.version, 1, 3, self.original),
                ):
                    result = run.inquire('入口', args=())
                    self.assertEqual((result.version, result.simulation.result), (version, value))
                    self.assertEqual(result.dependencies.calls[-1].target.span.source, str(self.leaf))
                    self.assertEqual(run.inquire('晚', source=self.late, args=()).simulation.result, late)
                    self.assertEqual(run.read(self.language), files[self.language])
                    self.assertEqual(run.read(self.artifact), files[self.artifact])
                    with self.assertRaises(KeyError):
                        run.read(self.root / 'not-selected.al')
            self.assertEqual(first.inquire('入口', args=()).simulation.result, 1)
        with self.assertRaises(RuntimeError):
            first.inquire('入口', args=())

    def test_aliases_keep_their_original_identity_after_retargeting(self):
        entry = self.root / 'entry.al'
        late = self.root / 'optional.al'
        language = self.root / 'rules'
        entry.symlink_to(self.main)
        late.symlink_to(self.late)
        language.symlink_to(self.language)
        snapshot = capture(entry, late=(late,), language_files=(language,))
        for path in (entry, late, language):
            path.unlink()
            path.symlink_to(self.middle)
        self.assertEqual(snapshot.read(entry), self.main.read_bytes())
        self.assertEqual(snapshot.read(language), b'value = 1')
        info = snapshot.analysis('晚', source=late)
        self.assertEqual(simulate(info, '晚', [], []).result, 3)

    def test_cached_resolution_survives_retarget_and_does_not_reopen_paths(self):
        alias = self.root / 'alias.al'
        alias.symlink_to(self.leaf)
        self.middle.write_text('from ./alias.al import 取值\n中间(){return 取值()}')
        with patch('amoeba_cli.read_fragment', side_effect=AssertionError):
            a = self.capture()
        alias.unlink()
        alias.symlink_to(self.root.parent / 'missing.al')
        self.leaf.unlink()
        with patch.object(Path, 'resolve', side_effect=AssertionError), \
             patch.object(Path, 'read_bytes', side_effect=AssertionError):
            info = a.analysis('入口')
            self.assertEqual(simulate(info, '入口', [], []).result, 1)
            self.assertEqual(info.environment.version, a.version)
            self.assertEqual(info.calls[-1].target.span.source, str(self.leaf))
            with self.assertRaises(KeyError):
                a.analysis('入口', source=self.artifact)

    def test_metadata_and_generated_bytes_do_not_execute_as_code(self):
        self.language.write_bytes(b'raise AssertionError()')
        self.artifact.write_bytes(b'raise AssertionError()')
        a = self.capture()
        self.assertFalse(a.analysis('入口').diagnostics)
        self.assertNotEqual(a.version, capture(self.main, root=self.root, late=(self.late,)).version)
        with self.assertRaises(KeyError):
            a.read(self.root / 'not-selected.al')
        with self.assertRaises(TypeError):
            a._files[self.main] = b''

    def test_version_tracks_only_selected_content(self):
        unrelated = self.root / 'unused.al'
        unrelated.write_bytes(b'\xff')
        a = self.capture()
        with self.assertRaises(KeyError):
            a.read(unrelated)
        unrelated.write_bytes(b'\xfe')
        self.assertEqual(self.capture().version, a.version)
        for path, data in self.original.items():
            with self.subTest(path=path):
                path.write_bytes(self.changed[path])
                self.assertNotEqual(self.capture().version, a.version)
                path.write_bytes(data)
                self.assertEqual(self.capture().version, a.version)

    def test_capture_rejects_non_regular_file(self):
        self.artifact.unlink()
        self.artifact.mkdir()
        with self.assertRaises((OSError, ValueError)):
            self.capture()

    def test_capture_rejects_import_escaping_root(self):
        outside = self.root.parent / 'outside.al'
        self.leaf.rename(outside)
        self.leaf.symlink_to(outside)
        with self.assertRaises((OSError, ValueError)):
            self.capture()
