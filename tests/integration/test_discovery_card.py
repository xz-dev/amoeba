import json
import runpy
import subprocess
import sys
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from amoeba_core.selection import project

SCRIPT = Path(__file__).resolve().parents[2] / 'examples/graph/discover.py'


class DiscoveryCard(unittest.TestCase):
    def setUp(self):
        self.file = Path(self.enterContext(TemporaryDirectory())) / '稿.al'
        self.command = [sys.executable, '-B', str(SCRIPT), str(self.file),
                        '--domain', '0', '1', '2', '--streams', 'S', '--budget', '100000']

    def test_comparisons_leave_direct_reachability_unchanged(self):
        data = b'F(x){return x}\r\nG(y){return F(x=y)+F(x=y)}\r\nH(z){return z+z}\r\n'
        self.file.write_bytes(data)
        card = json.loads(subprocess.check_output(self.command))
        self.assertEqual(card['source']['sha256'], sha256(data).hexdigest())
        self.assertEqual(card['tool_sha256']['discover.py'], sha256(SCRIPT.read_bytes()).hexdigest())
        for module in ('simulation', 'flow', 'dataflow', 'contracts'):
            self.assertIn(f'amoeba_core.{module}', card['tool_sha256'])
        self.assertTrue(card['runtime']['python'])
        self.assertTrue(card['runtime']['lark'])
        diagram = runpy.run_path(str(SCRIPT))['diagram']
        shown = diagram(card)
        hidden = diagram(card, compare=False)
        self.assertTrue(shown.comparisons)
        self.assertFalse(hidden.comparisons)
        self.assertEqual(shown.view, hidden.view)
        graph = shown.view.graph
        names = shown.labels
        self.assertEqual([(names[e.source], names[e.target]) for e in graph.edges], [('G', 'F')] * 2)
        self.assertNotEqual(graph.edges[0].origins, graph.edges[1].origins)
        root = next(i for i in names if names[i] == 'G')
        reached = project(graph, version=shown.view.version, relation=shown.view.relation, root=root)
        self.assertEqual({names[v.id] for v in reached.graph.vertices}, {'F', 'G'})
        self.assertIn('H', [names[v.id] for v in graph.vertices])

    def test_rejects_import_before_resolution(self):
        self.file.write_text('import ./missing.al as M\nF(){return 0}\n', encoding='utf-8')
        proc = subprocess.run(self.command, check=False, capture_output=True, text=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('不允许导入', proc.stderr)
        self.assertEqual(proc.stdout, '')
