"""The graph algorithms are ordinary, independently analyzable Amoeba programs."""

import unittest
from pathlib import Path

from amoeba_core import analyze, simulate
from amoeba_frontend import parse
from amoeba_sdk import Edge, Environment, Graph, Span, Vertex, align_sources
from amoeba_session import capture

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / 'examples/graph/analysis.al'
LIBRARY = ROOT / 'packages/core/amoeba_core/graph.al'


class GraphAnalysis(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.example = capture(EXAMPLE, root=ROOT)

    def run_analysis(self, info, entry, *args):
        self.assertEqual(info.diagnostics, ())
        run = simulate(info, entry, args, ())
        self.assertIsNone(run.error)
        self.assertEqual(run.events, ())
        return run.result

    def library(self, body):
        program, errors = parse(LIBRARY.read_text() + '\n测试(){' + body + '}', 'graph.al')
        self.assertEqual(errors, ())
        return self.run_analysis(analyze(program, Environment('test', frozenset())), '测试')

    def test_demo(self):
        result = self.run_analysis(self.example.analysis('演示'), '演示')
        self.check_paths(result)
        merged = result['两版'][0]['图']['顶点'][2]
        self.assertEqual(merged, {'编号': 3, '来源': [0, 1], '属性': {'输入甲': 1, '输入乙': 2}})

    def check_paths(self, result):
        for name, last in [('原查', 12), ('复查', 13)]:
            self.assertTrue(result[name]['有效'])
            paths = [(item['入口'], [edge['编号'] for edge in item['路径']])
                     for item in result[name]['见证']]
            self.assertEqual(paths, [(1, [10, last]), (2, [11, last])])
        left, right = result['两版']
        self.assertEqual((left['版号'], right['版号']), (0, 1))
        edges = left['图']['边']
        self.assertEqual(result['按号取并'], edges)
        self.assertEqual(right['图']['边'], [edge for edge in edges if edge['编号'] != 12])
        self.assertEqual(edges[3], {'编号': 13, '起点': 3, '终点': 4, '条件': 2,
                                    '来源': [2], '属性': {'成功': False}})

    def test_sdk_graph_cycle_and_separate_scopes(self):
        text = '甲(){return 分析()} 乙(){return 分析()} 分析(){return 发出()}'
        program, errors = parse(text, 'subject.al')
        self.assertEqual(errors, ())
        subject = analyze(program, Environment('subject', frozenset({'发出'})))
        self.assertEqual(subject.diagnostics, ())
        self.assertEqual(subject.direct_effects('分析'), {'发出'})
        info = self.example.analysis('分析')
        self.assertNotEqual(info.definition('分析').span, subject.definition('分析').span)
        self.assertTrue(any(site.target and site.target.name == '逆查' for site in info.calls))
        sources = tuple(fn.span for fn in program.functions)
        graph = Graph((Vertex(1, (0,)), Vertex(2, (1,)), Vertex(3, (0, 1)), Vertex(4, (2,))),
                      (Edge(10, 1, 3, 0, (0,)), Edge(11, 2, 3, 0, (1,)),
                       Edge(12, 3, 4, 1, (2,), (('成功', True),)),
                       Edge(13, 3, 4, 2, (2,), (('成功', False),)),
                       Edge(14, 4, 3, 0, (2,)), Edge(15, 3, 3, 0, (1,))), sources)
        before = EXAMPLE.read_bytes()
        result = self.run_analysis(info, '分析', graph, 4, 12)
        self.check_paths(result)
        self.assertEqual([edge.id for edge in graph.edges], [10, 11, 12, 13, 14, 15])
        self.assertEqual(parse(text, 'subject.al')[0], subject.program)
        self.assertEqual(EXAMPLE.read_bytes(), before)

    def test_align_sources_before_composition(self):
        a, b = Span('a.al', 1, 3), Span('b.al', 8, 12)
        vertices = (Vertex(1, (0,)),)
        edges = (Edge(3, 1, 1, 2, (0,)),)
        left, right = Graph(vertices, edges, (a,)), Graph(vertices, edges, (b,))
        first, second = align_sources(left, right)
        self.assertIs(first.sources, second.sources)
        program, errors = parse(LIBRARY.read_text() + '''
            测试(左,右){
                两版=并列(左=左,右=右)
                来源=[]
                for 版 in 两版 {
                    for 点 in 版.图.顶点 { 来源=并集(左=来源,右=点.来源,相同=同数) }
                }
                return {两版,合成={编号=2,来源=来源}}
            }
        ''', 'graph.al')
        self.assertEqual(errors, ())
        result = self.run_analysis(analyze(program, Environment('test', frozenset())), '测试', first, second)
        self.assertEqual([first.sources[i] for i in result['合成']['来源']], [a, b])
        self.assertEqual([v['图']['边'][0]['来源'] for v in result['两版']], [[0], [1]])
        self.assertEqual((left, right), (Graph(vertices, edges, (a,)), Graph(vertices, edges, (b,))))

    def test_align_sources_uses_table_and_graph_identity(self):
        span = Span('a.al', 1, 3)
        graph = Graph((Vertex(1, (0,)),), (), (span,))
        shared = Graph(graph.vertices, (), graph.sources)
        independent = Graph(graph.vertices, (), (span,))
        self.assertIs(align_sources(graph, shared)[0], graph)
        a, b, c, repeated = align_sources(graph, shared, independent, independent)
        self.assertIsNot(a, b)
        self.assertIs(c, repeated)
        self.assertEqual(a.sources, (span, span))
        self.assertEqual([g.vertices[0].origins for g in (a, b, c)], [(0,), (0,), (1,)])

    def test_only_reachable_entries_survive_a_cut(self):
        info = self.example.analysis('分析')
        graph = Graph((Vertex(1, (0,)), Vertex(2, (0,)), Vertex(4, (0,))),
                      (Edge(1, 1, 4, 0, (0,)), Edge(2, 4, 2, 0, (0,))),
                      (info.definition('分析').span,))
        result = self.run_analysis(info, '分析', graph, 4, 1)
        self.assertEqual([item['入口'] for item in result['原查']['见证']], [1])
        self.assertEqual(result['复查'], {'有效': True, '见证': []})

    def test_sets_use_the_supplied_equivalence(self):
        result = self.library('''
            同条件(甲,乙){return 同数(甲=甲.条件,乙=乙.条件)}
            甲={编号=1,条件=0}
            乙={编号=2,条件=0}
            左=[甲,甲] 右=[乙,乙]
            return {并=并集(左=左,右=右,相同=同条件),交=交集(左=左,右=右,相同=同条件),
                    差=差集(左=左,右=右,相同=同条件),按号=并集(左=左,右=右,相同=同号)}
        ''')
        a, b = {'编号': 1, '条件': 0}, {'编号': 2, '条件': 0}
        self.assertEqual(result, {'并': [a], '交': [a], '差': [], '按号': [a, b]})

    def test_clone_alone_breaks_sharing(self):
        result = self.library('''
            图=构图(顶点=[{编号=1,属性={值=0}}],边=[])
            clone 副本=图
            观察=并列(左=图,右=副本)
            并=并集(左=图.顶点,右=副本.顶点,相同=同号)
            for 点 in 并 { 点.属性.值=9 }
            return 观察
        ''')
        self.assertEqual([view['图']['顶点'][0]['属性']['值'] for view in result], [9, 0])

    def test_invalid_structure_or_missing_vertex_is_not_an_empty_answer(self):
        answers = self.library('''
            点={编号=1} 边={编号=2,起点=1,终点=1}
            入口={编号=2} 悬空={编号=3,起点=3,终点=1}
            结果=[]
            for 图 in [{顶点=[点,点,入口],边=[]}, {顶点=[点,入口],边=[边,边]},
                       {顶点=[点,入口],边=[悬空]}, {顶点=[入口],边=[]}, {顶点=[点],边=[]},
                       {顶点=[点,入口],边=[]}] {
                结果=结果.接上(元素=逆查(图=图,目标=1,入口号=[2]))
            }
            return 结果
        ''')
        self.assertEqual(answers, [{'有效': False, '见证': []}] * 5 + [{'有效': True, '见证': []}])
