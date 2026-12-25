import runpy
import shutil
import tempfile
import unittest
from pathlib import Path

from amoeba_sdk import Graph

adapter = runpy.run_path('self/package_graph.py')
package_graph = adapter['package_graph']
check_packages = adapter['check_packages']


def links(result, source, target):
    for edge in result.graph.edges:
        if (edge.source, edge.target) == (result.ids[source], result.ids[target]):
            kind = adapter['EDGE_KINDS'][dict(edge.attributes)['类别']]
            span = result.graph.sources[edge.origins[0]]
            yield kind, Path(span.source).read_text()[span.start:span.end]


class PackageGraphTest(unittest.TestCase):
    def copy_packages(self):
        temp = tempfile.TemporaryDirectory(dir='/var/tmp')
        self.addCleanup(temp.cleanup)
        return shutil.copytree('packages', Path(temp.name) / 'packages',
                               ignore=shutil.ignore_patterns('__pycache__', 'build', '*.egg-info'))

    def test_real_packages(self):
        result = package_graph(Path('packages'))
        self.assertIsInstance(result.graph, Graph)
        self.assertEqual(len(result.graph.vertices), 8)
        for vertex in result.graph.vertices:
            self.assertEqual(adapter['POINT_KINDS'][dict(vertex.attributes)['类别']], 'package')
        for name, targets in [('amoeba-core', {'amoeba-sdk'}), ('amoeba-sdk', set()),
                              ('amoeba-tools', {'amoeba-sdk'}),
                              ('amoeba-cli', {'amoeba-sdk', 'amoeba-core', 'amoeba-frontend', 'amoeba-tools'})]:
            self.assertEqual({e.target for e in result.graph.edges if e.source == result.ids[name]},
                             {result.ids[t] for t in targets})
        self.assertEqual({k for k, _ in links(result, 'amoeba-core', 'amoeba-sdk')},
                         {'import', 'runtime'})
        self.assertIn('dynamic', {g.kind for g in result.gaps['amoeba-cli']})
        self.assertIn('lark==1.3.1', {g.name for g in result.gaps['amoeba-frontend']})
        for name in ('amoeba-sdk', 'amoeba-core'):
            self.assertEqual({g.name for g in result.gaps[name]}, {'setuptools>=77'})

    def test_real_rules(self):
        report = check_packages(Path('packages'))
        self.assertEqual(report['status'], 'pass')
        self.assertEqual(len(report['checks']), 8)
        self.assertTrue(all(c['evidence']['不可达'] for c in report['checks']))
        self.assertEqual(Path(report['analysis']['source']).name, 'graph.al')

    def test_parallel_declarations_and_nested_import_without_execution(self):
        root = self.copy_packages()
        before = package_graph(root)
        config = root / 'core/pyproject.toml'
        config.write_text(config.read_text().replace('"setuptools>=77"', '"AMOEBA.Python>=1"')
                          .replace('"amoeba-sdk==0.1.0"', '"amoeba-sdk==0.1.0", "amoeba_python"'))
        (root / 'core/amoeba_core/probe.py').write_text(
            'raise AssertionError\ndef f(): 中文 = 1; import amoeba_python as p\n')
        (root / 'sdk/amoeba_sdk/probe.py').write_text('from amoeba_lean import generate\n')
        tests = root / 'core/tests'
        tests.mkdir(exist_ok=True)
        (tests / 'test_probe.py').write_text('import amoeba_mermaid\n')
        result = package_graph(root)
        self.assertNotEqual(before.version, result.version)
        self.assertCountEqual(links(result, 'amoeba-core', 'amoeba-python'), [
            ('runtime', 'amoeba_python'), ('build', 'AMOEBA.Python>=1'),
            ('import', 'import amoeba_python as p')])
        self.assertTrue(list(links(result, 'amoeba-sdk', 'amoeba-lean')))
        for target in ('amoeba-lean', 'amoeba-mermaid'):
            self.assertFalse(list(links(result, 'amoeba-core', target)))

    def test_build_backend_edges(self):
        root = self.copy_packages()
        config = root / 'core/pyproject.toml'
        original = config.read_text()
        self.assertEqual(check_packages(root)['status'], 'pass')
        for backend, target in [('amoeba_python.build', 'amoeba-python'),
                                ('amoeba_python:backend', 'amoeba-python'),
                                ('amoeba_session:backend', 'amoeba-cli')]:
            with self.subTest(backend=backend):
                config.write_text(original.replace('setuptools.build_meta', backend))
                result = package_graph(root)
                self.assertIn(('build', backend), links(result, 'amoeba-core', target))
                if target == 'amoeba-python':
                    self.assertEqual(check_packages(root)['status'], 'violation')

    def test_decoded_declarations_keep_source_evidence(self):
        root = self.copy_packages()
        config = root / 'core/pyproject.toml'
        original = config.read_text()
        for old, raw, kind in [('amoeba-sdk==0.1.0', r'amoeba\u002dpython', 'runtime'),
                               ('setuptools.build_meta', r'amoeba\u005fpython:backend', 'build')]:
            with self.subTest(kind=kind):
                config.write_text(original.replace(old, raw))
                result = package_graph(root)
                self.assertTrue(any(k == kind and raw in text for k, text in
                                    links(result, 'amoeba-core', 'amoeba-python')))
                self.assertEqual(check_packages(root)['status'], 'violation')

    def test_escaped_quotes_break_array_offsets(self):
        root = self.copy_packages()
        config = root / 'core/pyproject.toml'
        raw = r'''["amoeba-sdk; sys_platform == \"'amoeba-python'\"", "amoeba-python"]'''
        text = config.read_text().replace('["amoeba-sdk==0.1.0"]', raw)
        config.write_text(text)
        result = package_graph(root)
        for target in ('amoeba-sdk', 'amoeba-python'):
            self.assertIn(('runtime', text), links(result, 'amoeba-core', target))

    def test_expected_plugin_with_missing_or_invalid_manifest(self):
        root = self.copy_packages()
        config = root / 'core/pyproject.toml'
        config.write_text(config.read_text().replace('amoeba-sdk==0.1.0', 'amoeba-python'))
        (root / 'sdk/amoeba_sdk/probe.py').write_text('import amoeba_python\n')
        manifest = root / 'python/pyproject.toml'
        manifest.unlink()
        for invalid in (None, '[project', '[project]\nname = 42'):
            with self.subTest(invalid=invalid):
                if invalid is not None:
                    manifest.write_text(invalid)
                report = check_packages(root)
                self.assertEqual(report['status'], 'violation')
                for check in report['checks']:
                    expected = 'direct' if check['target'] == 'amoeba-python' else 'unknown'
                    self.assertEqual(check['status'], expected)
                    self.assertIn('amoeba-python', check['blockers'])

    def test_core_sources_without_trusted_manifest(self):
        root = self.copy_packages()
        manifest = root / 'core/pyproject.toml'
        manifest.unlink()
        self.assertEqual(check_packages(root)['status'], 'unknown')
        (root / 'core/amoeba_core/probe.py').write_text('import amoeba_python\n')
        for invalid in (None, b'[project', b'\xff'):
            with self.subTest(invalid=invalid):
                if invalid is not None:
                    manifest.write_bytes(invalid)
                self.assertTrue(any(gap.name == str(manifest) for gap in package_graph(root).gaps['amoeba-core']))
                report = check_packages(root)
                self.assertEqual(report['status'], 'violation')
                checks = {(c['source'], c['target']): c for c in report['checks']}
                self.assertEqual(checks['amoeba-core', 'amoeba-python']['status'], 'direct')

    def test_undecodable_python_is_unknown(self):
        root = self.copy_packages()
        probe = root / 'core/amoeba_core/probe.py'
        probe.write_bytes(b'\xff')
        gaps = package_graph(root).gaps['amoeba-core']
        self.assertIn(('unknown', str(probe)), [(gap.kind, gap.name) for gap in gaps])
        self.assertEqual(check_packages(root)['status'], 'unknown')

    def test_missing_manifest_does_not_authorize_linked_sources(self):
        root = self.copy_packages()
        outside = root.parent / 'outside'
        (root / 'core').rename(outside)
        (outside / 'pyproject.toml').unlink()
        (outside / 'amoeba_core/probe.py').write_bytes(b'\xff')
        (root / 'core').symlink_to(outside)
        self.assertEqual(check_packages(root)['status'], 'unknown')

    def test_unresolved_build_backend(self):
        root = self.copy_packages()
        config = root / 'core/pyproject.toml'
        original = config.read_text()
        declaration = 'build-backend = "setuptools.build_meta"'
        for replacement in ('', 'build-backend = "amoeba_unknown"', 'build-backend = "amoeba_sdk:"',
                            'build-backend = 42', declaration + '\nbackend-path = ["."]'):
            with self.subTest(replacement=replacement):
                config.write_text(original.replace(declaration, replacement))
                self.assertEqual(check_packages(root)['status'], 'unknown')

    def test_violation_precedes_open_exits(self):
        root = self.copy_packages()
        (root / 'core/amoeba_core/probe.py').write_text('raise AssertionError\nimport amoeba_python\n')
        probe = root / 'sdk/amoeba_sdk/probe.py'
        probe.write_text('import amoeba_lean\n__import__(name)\n')
        report = check_packages(root)
        self.assertEqual(report['status'], 'violation')
        checks = {(c['source'], c['target']): c for c in report['checks']}
        self.assertEqual(checks['amoeba-core', 'amoeba-python']['status'], 'direct')
        self.assertEqual(checks['amoeba-sdk', 'amoeba-lean']['status'], 'direct')
        indirect = checks['amoeba-core', 'amoeba-lean']
        self.assertEqual(indirect['status'], 'indirect')
        first, last = indirect['evidence']['路径']
        self.assertEqual(first['终点'], report['observation']['ids']['amoeba-sdk'])
        graph = report['observation']['graph']
        edge = graph['edges'][last['编号']]
        self.assertEqual(graph['sources'][edge['origins'][0]]['source'], str(probe))

    def test_reachable_gap_and_out_of_scope_link(self):
        root = self.copy_packages()
        probe = root / 'sdk/amoeba_sdk/probe.py'
        probe.write_text('__import__(name)\nimport amoeba_unknown\n')
        report = check_packages(root)
        self.assertEqual(report['status'], 'unknown')
        for check in report['checks']:
            self.assertEqual(check['blockers'], ['amoeba-sdk'])
            self.assertFalse(check['evidence']['不可达'])
        outside = root.parent / 'outside.py'
        outside.write_text('import amoeba_python\n')
        probe.unlink()
        probe.symlink_to(outside)
        report = check_packages(root)
        self.assertEqual(report['status'], 'unknown')
        self.assertIn('missing', {g['kind'] for g in report['observation']['gaps']['amoeba-sdk']})

    def test_missing_and_unknown_are_not_clean(self):
        root = self.copy_packages()
        shutil.rmtree(root / 'lean')
        self.assertEqual(check_packages(root)['status'], 'unknown')
        (root / 'cli/amoeba_session.py').unlink()
        config = root / 'core/pyproject.toml'
        with config.open('a') as stream:
            stream.write('\n[project.optional-dependencies]\nextra = ["amoeba-absent>=1"]\n')
        (root / 'core/amoeba_core/probe.py').write_text(
            'import amoeba_unknown\nfrom .missing import item\n__import__(name)\n')
        result = package_graph(root)
        for package in ('amoeba-lean', 'amoeba-cli'):
            self.assertIn('missing', {g.kind for g in result.gaps[package]})
        gaps = result.gaps['amoeba-core']
        self.assertIn('dynamic', {g.kind for g in gaps})
        self.assertTrue({'amoeba_unknown', '.missing', 'amoeba-absent>=1'} <=
                        {g.name for g in gaps if g.kind == 'unknown'})
