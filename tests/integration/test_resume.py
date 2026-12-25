import json
from pathlib import Path
import tempfile
import unittest

from amoeba_sdk import Graph, Span, Vertex
from amoeba_session import capture, start, Pause


class Resume(unittest.TestCase):
    def setUp(self):
        work = Path(self.enterContext(tempfile.TemporaryDirectory(dir='/var/tmp')))
        self.main = work / 'main.al'

    def test_omitted_entry_observes_graph_arguments(self):
        self.main.write_text('入口(图){omit}')
        graph = Graph((Vertex(1, (0,)),), (), (Span('a.al', 0, 1),))
        with start(capture(self.main)) as run:
            pause = run.begin('入口', args=(graph,))
            arguments = json.loads(json.dumps(pause.request.arguments))
            self.assertEqual(arguments, [['图', {'顶点': [{'编号': 1, '来源': [0], '属性': {}}], '边': []}]])
            self.assertEqual(run.reply(pause, 4, origin='tester').simulation.result, 4)

    def test_only_the_active_request_accepts_one_reply(self):
        self.main.write_text('effect 读(编号)\n入口(){a=读(编号=1) return 读(编号=1)}')
        snapshot = capture(self.main)
        with start(snapshot) as run, start(snapshot) as other:
            first = run.begin('入口', args=(), responses=())
            self.assertIsInstance(first, Pause)
            self.assertEqual((first.version, first.sequence), (snapshot.version, 1))
            self.assertEqual((first.request.operation, first.request.caller), ('读', '入口'))
            self.assertEqual(first.request.events, ())

            foreign = other.begin('入口', args=())
            self.assertEqual((foreign.version, foreign.sequence), (snapshot.version, 1))
            with self.assertRaises(ValueError):
                run.reply(foreign, 'S', origin='tester')
            with self.assertRaises(ValueError):
                run.reply(first, 'X', origin='tester')
            with self.assertRaises(ValueError):
                run.reply(first, 'T', origin='')

            second = run.reply(first, 'T', origin='tester')
            self.assertIsInstance(second, Pause)
            self.assertEqual((second.version, second.sequence), (snapshot.version, 2))
            self.assertEqual((second.request.operation, second.request.caller), ('读', '入口'))
            self.assertEqual(tuple(e.response for e in second.request.events), ('T',))
            with self.assertRaises(ValueError):
                run.reply(first, 'S', origin='tester')

            sim = run.reply(second, 'S', origin='tester').simulation
            self.assertEqual(sim.result, 'S')
            self.assertEqual([(e.name, e.args, e.response) for e in sim.events],
                             [('读', (1,), 'T'), ('读', (1,), 'S')])
            self.assertEqual(sim.remaining, ())
            self.assertEqual([(s.origin, s.value) for s in sim.supplements],
                             [('tester', 'T'), ('tester', 'S')])
            with self.assertRaises(ValueError):
                run.reply(second, 'S', origin='tester')
        with self.assertRaises(RuntimeError):
            other.reply(foreign, 'S', origin='tester')

    def test_resume_preserves_the_frame_instead_of_restarting_the_scenario(self):
        self.main.write_text('effect 取值()\n入口(){记录={次数=0} '
                             '首次=取值() 记录.次数=记录.次数+1 再次=取值() '
                             'return {次数=记录.次数,首次,再次}}')
        with start(capture(self.main)) as run:
            p = run.begin('入口', args=(), responses='T')
            self.assertEqual((p.request.number, len(p.request.events)), (2, 1))
            self.assertEqual(p.request.expected, 'response')
            self.assertEqual(dict(p.request.locals)['首次'], 'T')
            with self.assertRaises(RuntimeError):
                run.begin('入口', args=())
            answer = run.reply(p, 'S', origin='test case')
            self.assertEqual(answer.simulation.result, {'次数': 1, '首次': 'T', '再次': 'S'})
            supplied, = answer.supplements
            self.assertEqual((supplied.run_id, supplied.sequence, supplied.number),
                             (p.run_id, p.sequence, 2))
            self.assertEqual(supplied.span, answer.simulation.events[1].span)
            cold = run.inquire('入口', args=(), responses='TS')
            self.assertEqual(cold.simulation.events, answer.simulation.events)
            self.assertEqual(answer.against(cold).status, 'stale')

    def test_forwarded_return_preserves_the_required_type_until_reply(self):
        for body in ('return g(x=x)', 'if true {return g(x=x)} return 7',
                     'for 项 in [x] {return g(x=项)} return 7',
                     'while true {return g(x=x)}'):
            with self.subTest(body=body):
                self.main.write_text('g(x){omit} 转(x){' + body + '} f(x){return 转(x=x)+1}')
                with start(capture(self.main)) as run:
                    p = run.begin('f', args=(3,))
                    self.assertEqual((p.request.operation, p.request.expected), ('g', 'natural'))
                    with self.assertRaises(ValueError):
                        run.reply(p, True, origin='tester')
                    self.assertEqual(run.reply(p, 4, origin='tester').simulation.result, 5)

    def test_known_parameter_checks_input_before_consuming_point_in_source_order(self):
        self.main.write_text('g(x){omit} 转(x){return g(x=x)} h(标志,y){return y+1} '
                             'f(x){return h(y=转(x=x),标志=g(x=0))}')
        with start(capture(self.main)) as run:
            first = run.begin('f', args=(3,))
            self.assertEqual(first.request.arguments, (('x', 3),))
            self.assertEqual(first.request.expected, 'natural')
            with self.assertRaises(ValueError):
                run.reply(first, True, origin='tester')
            second = run.reply(first, 4, origin='tester')
            self.assertEqual(second.request.arguments, (('x', 0),))
            result = run.reply(second, False, origin='tester')
            self.assertEqual(result.simulation.result, 5)

    def test_reply_does_not_fill_the_omitted_definition(self):
        self.main.write_text('g(x){omit}\nf(x){return g(x=x)+1}')
        with start(capture(self.main)) as run:
            first = run.begin('f', args=(3,))
            self.assertIsInstance(first, Pause)
            self.assertEqual((first.request.operation, first.request.caller), ('g', 'f'))
            self.assertEqual(first.request.expected, 'natural')
            self.assertEqual(first.request.arguments, (('x', 3),))
            for invalid in (True, -1, 'S'):
                with self.assertRaises(ValueError):
                    run.reply(first, invalid, origin='tester')
            sim = run.reply(first, 4, origin='tester').simulation
            self.assertEqual(sim.result, 5)
            self.assertEqual(sim.events, ())
            self.assertEqual([(s.origin, s.value) for s in sim.supplements], [('tester', 4)])

            second = run.begin('f', args=(3,))
            self.assertIsInstance(second, Pause)
            self.assertEqual((first.sequence, second.sequence), (1, 2))
            left = run.leave(second).simulation
            self.assertIsNotNone(left.pending)
            self.assertIsNone(left.result)
            with self.assertRaises(ValueError):
                run.reply(second, 4, origin='tester')
            batch = run.inquire('f', args=(3,)).simulation
            self.assertIsNotNone(batch.pending)
            self.assertIsNone(batch.result)
