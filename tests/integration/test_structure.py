import unittest
from dataclasses import replace
from pathlib import Path

from amoeba_core import analyze, flow, simulate
from amoeba_core.structure import Query, prove
from amoeba_core.verify_structure import verify
from amoeba_frontend import parse
from amoeba_sdk import Environment
from amoeba_session import capture

ROOT = Path(__file__).resolve().parents[2]


class Structure(unittest.TestCase):
    def test_shared_return_matches_only_its_caller(self):
        source = '甲(){return 共用()} 乙(){return 共用()} 共用(){return 1}'
        program, errors = parse(source, 'shared.al')
        self.assertEqual(errors, ())
        analysis = analyze(program, Environment('v1', frozenset()))
        self.assertEqual(analysis.diagnostics, ())
        model = flow.program_flow(analysis, ['甲', '乙'])
        graph, points = model.control, model.control_points

        def point(caller, kind, owner):
            vertex, = (i for i, p in enumerate(points) if p.kind == kind
                       and p.entry is analysis.definition(caller) and p.definition is analysis.definition(owner))
            return vertex

        entries = tuple(point(name, 'entry', name) for name in '甲乙')
        shared = {name: point(name, 'return', '共用') for name in '甲乙'}
        resumes = {name: point(name, 'resume', name) for name in '甲乙'}
        exits = {name: point(name, 'return', name) for name in '甲乙'}
        for name in '甲乙':
            returned, resume = points[shared[name]], points[resumes[name]]
            self.assertEqual(returned.span.start, source.index('return 1'))
            self.assertEqual(returned.context, (resume.site,))
            self.assertEqual(resume.span.start, source.index('共用()', source.index(name)))
            self.assertEqual(points[exits[name]].span.start, source.index('return', source.index(name)))
        self.assertCountEqual([(e.source, e.target) for e in graph.edges if model.control_edges[e.id] == 'return'],
                              [(shared[name], resumes[name]) for name in '甲乙'])

        reader = capture(ROOT / 'examples/graph/read_flow.al', root=ROOT).analysis('查上游')
        self.assertEqual(reader.diagnostics, ())
        code = flow.POINT_KINDS.index
        run = simulate(reader, '查上游', (graph, code('entry'), code('return')), ())
        self.assertIsNone(run.error)
        witnesses = {}
        for result in run.result:
            self.assertTrue(result['上游']['有效'])
            witness, = result['上游']['见证']
            witnesses[result['目标']] = (witness['入口'], tuple(e['编号'] for e in witness['路径']))
        self.assertCountEqual(witnesses.keys(), [*shared.values(), *exits.values()])

        for name, entry in zip('甲乙', entries):
            other, = (i for i in entries if i != entry)
            for target in (shared[name], resumes[name], exits[name]):
                query = Query(graph, model.version, 'control', '甲乙', 'impact', entries, target)
                impact = prove(query)
                self.assertEqual(impact.status, 'impact')
                self.assertTrue(verify(query, impact))
                self.assertEqual(tuple(i for i, _ in impact.routes), (entry,))
                if target in witnesses:
                    self.assertEqual(impact.routes, (witnesses[target],))
                cross = replace(query, kind='path', entries=(other,))
                blocked = prove(cross)
                self.assertEqual(blocked.status, 'unreachable')
                self.assertIn(other, blocked.closed)
                self.assertNotIn(target, blocked.closed)
                self.assertTrue(verify(cross, blocked))

        edge, = (e for e in graph.edges if e.source == shared['甲'])
        forged = replace(edge, id=len(graph.edges), target=resumes['乙'])
        copy = replace(graph, edges=graph.edges + (forged,))
        trusted = Query(graph, model.version, 'control', '甲乙', 'impact', entries, exits['乙'])
        tampered = replace(trusted, graph=copy)
        certificate = prove(tampered)
        self.assertCountEqual([i for i, _ in certificate.routes], entries)
        self.assertIn(forged.id, dict(certificate.routes)[entries[0]])
        self.assertTrue(verify(tampered, certificate))
        self.assertFalse(verify(trusted, certificate))
