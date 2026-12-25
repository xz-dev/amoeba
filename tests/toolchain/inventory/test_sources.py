"""Challenge the inventory using the two actual isolated builds, never the source tree in place."""

import json
import os
import shutil
import sys
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from self.inventory import inventory, read_wheel


class Sources(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.build = Path(os.environ['AMOEBA_BUILD'])
        self.dialects = Path(os.environ['AMOEBA_DIALECTS'])
        for name in ('packages', 'self', 'examples', 'tests'):
            shutil.copytree(Path(os.environ['AMOEBA_ROOT']) / name, self.root / name,
                            symlinks=True, ignore=shutil.ignore_patterns('__pycache__'))

    def check(self):
        return inventory(self.root, self.build, self.dialects)

    def test_relocate_sources_without_changing_the_report(self):
        report = self.check()
        self.assertEqual(report['issues'], [])
        self.assertEqual(json.loads(json.dumps(report)), json.loads((self.build / 'inventory.json').read_bytes()))
        self.assertEqual(report['status'], 'unmodeled')
        self.assertEqual(len(report['configurations']), 10)
        self.assertIn('lsp', report['configurations']['amoeba-tools']['optional'])
        items = report['modules']
        self.assertEqual(len(items['generated:bin/amoeba']['variants']), 7)
        for path in ('packages/core/amoeba_core/discovery.py', 'packages/core/amoeba_core/verify_structure.py',
                     'packages/tools/amoeba_tools/ls.py', 'examples/dialects/personal_c.py',
                     'examples/dialects/personal_python.py'):
            row = items[path]
            self.assertTrue(row['source'] and row['build_input'])
            self.assertEqual({row[key] for key in ('staged', 'built', 'wheel')}, {row['source']})
        for path in ('self/inventory.py', 'self/wheel_inputs.py', 'self/package_graph.py',
                     'tests/isolated.sh', 'tests/inventory/check_inventory.py', 'examples/dialects/neovim.lua'):
            self.assertEqual(items[path]['checkout'], items[path]['source'])
        self.assertIn('examples/dialects/choose.py', report['excluded'])
        self.assertFalse(items.keys() & report['excluded'].keys())

    def test_unowned_private_source_not_in_any_wheel(self):
        path = 'packages/core/amoeba_core/_unowned.py'
        (self.root / path).write_text('raise AssertionError("do not import")')
        report = self.check()
        self.assertIn(['unclassified', path], report['issues'])
        self.assertEqual(report['modules'][path]['status'], 'unclassified')
        self.assertIsNone(report['modules'][path]['wheel'])
        self.assertNotEqual(report['version'], json.loads((self.build / 'inventory.json').read_bytes())['version'])

    def test_entry_only_and_build_only_modules_remain_visible(self):
        path = self.root / 'packages/cli/pyproject.toml'
        path.write_text(path.read_text().replace('amoeba_cli:command', '_entry:run')
                        .replace('py-modules = [', 'py-modules = ["_build", '))
        report = self.check()
        for name in ('_entry', '_build'):
            self.assertIn(f'packages/cli/{name}.py', report['modules'])
        self.assertIn(['unresolved_entry', 'amoeba-cli', 'amoeba.tools', 'default', '_entry:run'], report['issues'])
        self.assertIn(['wheel_metadata', 'amoeba-cli'], report['issues'])

    def test_same_version_changed_source_and_missing_plugin(self):
        path = 'packages/sdk/amoeba_sdk/__init__.py'
        (self.root / path).write_bytes(b'# changed\n')
        (self.root / 'examples/dialects/personal_c.py').unlink()
        report = self.check()
        self.assertIn(['content_mismatch', 'amoeba-sdk', 'amoeba_sdk/__init__.py'], report['issues'])
        self.assertIn(['missing_source', 'examples/dialects/personal_c.py'], report['issues'])

    def copy_stage(self, stage, directories, launchers):
        copy = Path(self.enterContext(TemporaryDirectory()))
        for name in directories:
            shutil.copytree(stage / name, copy / name, symlinks=True)
        for name in launchers:
            target = copy / name / 'bin/amoeba'
            target.parent.mkdir(parents=True)
            shutil.copy2(stage / name / 'bin/amoeba', target)
        return copy

    def copy_build(self):
        copy = self.copy_stage(self.build, ('packages', 'dist', 'tests', 'self', 'examples'),
                               ('tools', 'python', 'lean', 'mermaid', 'joint'))
        shutil.copy2(self.build / 'build.log', copy)
        self.build = copy

    def copy_dialects(self):
        self.dialects = self.copy_stage(self.dialects, ('c', 'python', 'dist'), ('env', 'derived'))

    def test_missing_distribution_does_not_shrink_the_denominator(self):
        self.copy_dialects()
        next((self.dialects / 'dist').glob('amoeba_example_python-*.whl')).unlink()
        report = self.check()
        self.assertIn(['wheel_count', 'amoeba-example-python', 0], report['issues'])
        self.assertIn('examples/dialects/personal_python.py', report['modules'])

    def test_unknown_build_package_keeps_its_modules(self):
        self.copy_build()
        stage = self.build / 'packages/extra'
        member = 'extra/_orphan.py'
        inputs = stage / 'extra.egg-info/SOURCES.txt'
        inputs.parent.mkdir(parents=True)
        inputs.write_text(member + '\n')
        orphan = stage / 'build/lib' / member
        orphan.parent.mkdir(parents=True)
        orphan.write_text('value = 1\n')
        report = self.check()
        self.assertTrue(any(path.endswith(member) for path in report['modules']))
        self.assertEqual(report['status'], 'incomplete')

    def test_build_entry_missing_from_manifest_and_wheel(self):
        self.copy_build()
        entries = self.build / 'packages/cli/amoeba_cli.egg-info/entry_points.txt'
        with entries.open('a') as fp:
            fp.write('\nghost = _x:go\n')
        report = self.check()
        self.assertIn(['build_entries', 'amoeba-cli'], report['issues'])
        self.assertIn('packages/cli/_x.py', report['modules'])

    def test_launcher_must_call_the_imported_target(self):
        self.copy_build()
        launcher = self.build / 'joint/bin/amoeba'
        original = launcher.read_text()
        for before, after in [('sys.exit(main())', 'pass'), ('import main', 'import main as unused')]:
            launcher.write_text(original.replace(before, after))
            self.assertIn(['launcher_target', 'joint'], self.check()['issues'])

    def test_imported_test_helper_is_not_a_fixture(self):
        self.copy_build()
        helper = 'tests/inventory/test_helper.py'
        (self.root / helper).write_text('import unittest\nclass TestHelper(unittest.TestCase): pass\n'
                                       'def run(): return 1\n')
        original = (self.root / 'self/inventory.py').read_text()
        for use in ('import tests.inventory.test_helper', '__import__("tests.inventory.test_helper")'):
            for root in (self.root, self.build):
                (root / 'self/inventory.py').write_text(original + '\n' + use + '\n')
            report = self.check()
            self.assertNotIn(helper, report['excluded'])
            self.assertIn(helper, report['modules'])
            self.assertEqual(report['status'], 'incomplete')

    def test_changed_entry_target_even_when_wheel_agrees(self):
        self.copy_build()
        old, new = 'amoeba_cli:command', 'amoeba_cli:main'
        for root in (self.root, self.build):
            manifest = root / 'packages/cli/pyproject.toml'
            manifest.write_text(manifest.read_text().replace(old, new))

        def changed_wheel(path):
            wheel = read_wheel(path)
            if wheel['name'] == 'amoeba-cli':
                wheel['entries'] = [(group, key, new if target == old else target)
                                    for group, key, target in wheel['entries']]
            return wheel

        with patch('self.inventory.read_wheel', changed_wheel):
            report = self.check()
        self.assertNotIn(['wheel_metadata', 'amoeba-cli'], report['issues'])
        self.assertIn(['entry_set_changed', 'amoeba-cli'], report['issues'])

    def test_two_plugins_package_the_same_source(self):
        self.copy_dialects()
        stage = self.dialects / 'c'
        for folder in (self.root / 'examples/dialects/c', stage):
            manifest = folder / 'pyproject.toml'
            manifest.write_text(manifest.read_text().replace('["personal_c"]', '["personal_c", "personal_python"]'))
        member = 'personal_python.py'
        source = self.root / 'examples/dialects' / member
        shutil.copy2(source, stage)
        shutil.copy2(source, stage / 'build/lib')
        inputs = stage / 'amoeba_example_c.egg-info/SOURCES.txt'
        inputs.write_text(inputs.read_text().rstrip('\n') + '\n' + member + '\n')

        def changed_wheel(path):
            wheel = read_wheel(path)
            if wheel['name'] == 'amoeba-example-c':
                wheel['members'][member] = sha256(source.read_bytes()).hexdigest()
            return wheel

        with patch('self.inventory.read_wheel', changed_wheel):
            report = self.check()
        self.assertIn(['duplicate_import', 'personal_python'], report['issues'])
