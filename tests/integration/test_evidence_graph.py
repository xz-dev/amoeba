"""Project inspected evidence, not possible matches or stdout, onto SDK edges."""

import json
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from amoeba_evidence import evidence_graph, inspect
from amoeba_sdk import Graph, Span


class EvidenceGraph(unittest.TestCase):
    def setUp(self):
        self.work = Path(self.enterContext(TemporaryDirectory(dir='/var/tmp')))
        self.notes = Path('self/response_cursor.json')
        self.root = Path('packages/core/amoeba_core')
        self.model = Path('self/response_cursor.al')
        self.report = inspect(self.notes, self.root, model=self.model)

    def review(self, hits, confirmed=True):
        case = {'binding': self.report['binding'], 'entry': '试跑', 'input': 'D', 'target': 1}
        run = dict(case, kind='observation', source='样本', probe='stdout', hits=hits, output='1')
        rule = dict(case, kind='expectation', source='规范', expected='1')
        paths, digests = [], []
        for item in (run, rule):
            path = self.work / item['kind']
            data = json.dumps(item).encode()
            path.write_bytes(data)
            paths.append(path)
            digests.append(sha256(data).hexdigest())
        return evidence_graph(inspect(self.notes, self.root, model=self.model, records=paths,
                                      confirmations=digests if confirmed else []))

    def relations(self, view, kind):
        graph = view['graph']
        return [(e.source, e.target) for e in graph.edges if view['edges'][e.id]['kind'] == kind]

    def test_history_is_not_an_investigation_report(self):
        with self.assertRaisesRegex(ValueError, 'history'):
            evidence_graph({'status': 'history'})

    def test_real_many_to_many_locations_have_no_implicit_observation(self):
        view = evidence_graph(self.report)
        graph = view['graph']
        self.assertIsInstance(graph, Graph)
        self.assertEqual(view['version'], 1)
        self.assertEqual(view['binding'], self.report['binding'])
        self.assertEqual(self.relations(view, 'implementation_location'),
                         [(0, 2), (0, 3), (0, 4), (0, 5), (1, 4), (1, 5)])
        self.assertFalse(self.relations(view, 'historical_hit'))
        self.assertIn('missing_observation', view['unknown'])
        self.assertEqual(view['vertices'][4]['item'], self.report['regions'][2])
        self.assertEqual(view['model'], self.report['model'])
        for vertex in graph.vertices:
            span = graph.sources[vertex.origins[0]]
            self.assertIn(view['binding'], span.source)
            self.assertEqual((span.start, span.end), (0, 0))
        self.assertEqual(len(set(graph.sources)), len(graph.vertices))
        graph.expression(Span('query', 0, 0))

    def test_target_and_comparison_do_not_imply_hits(self):
        view = self.review([])
        self.assertEqual(self.relations(view, 'checks'), [(6, 1), (7, 1)])
        self.assertEqual(self.relations(view, 'comparison'), [(6, 7)])
        self.assertEqual(view['edges'][-1]['status'], 'match')
        self.assertFalse(self.relations(view, 'historical_hit'))
        self.assertIn('no_hits', view['unknown'])
        view = self.review(['耗尽'])
        self.assertEqual(self.relations(view, 'historical_hit'), [(6, 4)])
        self.assertEqual(view['vertices'][6]['item']['coverage']['记入'], 'unknown')
        self.assertIn(view['vertices'][6]['item']['digest'], view['graph'].sources[6].source)
        self.assertEqual(view['graph'].edges[-1].origins, (6, 7))
        for rows, items in [(view['vertices'], view['graph'].vertices), (view['edges'], view['graph'].edges)]:
            for item in items:
                kind = rows[item.id]['kind']
                self.assertEqual(dict(item.attributes)['类别'], view['categories'][kind])

    def test_missing_record_preserves_reason_and_path(self):
        missing = self.work / 'missing'
        view = evidence_graph(inspect(self.notes, self.root, model=self.model, records=[missing]))
        self.assertIn('unreadable_record', view['unknown'])
        self.assertEqual(view['record_issues'][0]['file'], str(missing))
        self.assertFalse(self.relations(view, 'historical_hit'))

    def test_unconfirmed_and_stale_hits_are_not_edges(self):
        view = self.review(['耗尽'], confirmed=False)
        self.assertIn('unconfirmed', view['unknown'])
        self.assertFalse(self.relations(view, 'historical_hit'))
        self.root = self.work / '原件'
        self.root.mkdir()
        source = self.root / '源码'
        source.write_text('前缀：中文')
        self.notes = self.work / 'notes'
        self.notes.write_text(json.dumps({
            'question': '哪里？', 'regions': [{'id': '甲', 'file': '源码', 'text': '中文'}],
            'links': [{'definition': name, 'regions': ['甲']} for name in ('试跑', '下一项')],
        }))
        saved = self.work / 'saved'
        self.report = inspect(self.notes, self.root, model=self.model, out=saved)
        self.notes = saved
        source.write_text('中文')
        view = self.review(['甲'])
        self.assertIn('stale', view['unknown'])
        self.assertFalse(self.relations(view, 'historical_hit'))
        self.assertFalse(self.relations(view, 'implementation_location'))
        self.assertEqual(view['vertices'][2]['item']['start'], len('前缀：'.encode()))
        self.assertEqual(len(view['vertices']), 5)
