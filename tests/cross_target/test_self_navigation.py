import sys
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from amoeba_sdk import Graph

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
try:
    from self.navigation import dependencies, impact
finally:
    sys.path.pop(0)


class NavigationTest(unittest.TestCase):
    def setUp(self):
        self.files = {
            'packages/tools/amoeba_tools/__init__.py': 'from . import document',
            'packages/tools/amoeba_tools/document.py': 'raise AssertionError',
            'packages/cli/amoeba_cli.py': 'import helper',
            'packages/cli/helper.py': '中文 = 1; from lib import run',
            'packages/lib/lib/__init__.py': 'from .impl import run',
            'packages/lib/lib/impl.py': 'raise AssertionError',
            'packages/plugin/plugin.py': '',
            'self/main.py': 'from . import other',
            'self/other.py': 'from lib import impl',
            'self/alone.py': '__import__("lib")',
            'self/dotted.py': "#\r'coding:xyz'\rimport lib.impl",
        }
        modules = {'generated:bin/amoeba': {'entries': [('console_scripts', 'amoeba', 'amoeba_tools:main')]},
                   'self/build.sh': {'entries': [], 'checkout': 'script'}}
        for path, text in self.files.items():
            row = modules[path] = {'entries': [], 'source': sha256(text.encode()).hexdigest()}
            if path.startswith('packages/'):
                row['member'] = path.split('/', 2)[2]
            else:
                row['checkout'] = row['source']
        modules['packages/tools/amoeba_tools/__init__.py']['entries'] = modules['generated:bin/amoeba']['entries']
        modules['packages/cli/amoeba_cli.py']['entries'] = [('amoeba.tools', 'default', 'amoeba_cli:command')]
        modules['packages/plugin/plugin.py']['entries'] = [('amoeba.readers', 'custom', 'plugin:read')]
        self.report = {'modules': modules, 'status': 'unmodeled', 'issues': [], 'version': 'fixture'}

    def graph(self):
        with patch('self.navigation._read', side_effect=lambda root, path: self.files[path].encode()):
            return dependencies(ROOT, self.report)

    def test_routes(self):
        graph, paths, labels = self.graph()
        self.assertIsInstance(graph, Graph)
        self.assertEqual([paths[v.id] for v in graph.vertices], sorted(self.report['modules']))
        target = 'packages/lib/lib/impl.py'
        routes = impact(graph, paths, self.report, target)
        self.assertNotIn('self/alone.py', routes)
        self.assertNotIn('packages/plugin/plugin.py', routes)
        self.assertNotIn('packages/cli/helper.py', routes)
        self.assertIn('self/main.py', routes)
        dotted = paths.index('self/dotted.py')
        edge = next(e for e in graph.edges if e.source == dotted)
        origin = graph.sources[edge.origins[0]]
        self.assertEqual(self.files[origin.source][origin.start:origin.end], 'import lib.impl')
        self.assertIn('self/dotted.py', impact(graph, paths, self.report, 'packages/lib/lib/__init__.py'))
        edges = [graph.edges[i] for i in routes['generated:bin/amoeba']]
        self.assertEqual([paths[e.target] for e in edges], [
            'packages/tools/amoeba_tools/__init__.py', 'packages/cli/amoeba_cli.py',
            'packages/cli/helper.py', 'packages/lib/lib/__init__.py', target])
        self.assertIn('amoeba.tools/default', labels[edges[1].id])
        span = graph.sources[edges[-2].origins[0]]
        self.assertEqual(self.files[span.source][span.start:span.end], 'from lib import run')
        readers = impact(graph, paths, self.report, 'packages/plugin/plugin.py')
        self.assertIn('amoeba.readers/custom', labels[readers['generated:bin/amoeba'][-1]])
        self.assertEqual(impact(graph, paths, self.report, 'self/build.sh'), {'self/build.sh': ()})

    def test_unverified_routes(self):
        graph, paths, _ = self.graph()
        with patch('self.navigation.verify', return_value=False), self.assertRaises(ValueError):
            impact(graph, paths, self.report, 'packages/lib/lib/impl.py')

    def test_stale_source(self):
        self.files['self/alone.py'] = 'import lib'
        with self.assertRaisesRegex(ValueError, 'self/alone.py'):
            self.graph()
