import unittest
from dataclasses import replace
from pathlib import Path

from amoeba_core import analyze
from amoeba_core.assembly import assembly_graph
from amoeba_frontend import parse
from amoeba_sdk import Environment, Graph

EXAMPLE = Path(__file__).resolve().parents[2] / 'examples/reports/module_wiring.al'


class AssemblyGraph(unittest.TestCase):
    def bound(self, text):
        program, errors = parse(text, 'wiring.al')
        self.assertEqual(errors, ())
        analysis = analyze(program, Environment('A', frozenset({'查订单'})))
        self.assertEqual(analysis.diagnostics, ())
        return analysis

    def links(self, view, kind):
        self.assertIsInstance(view.graph, Graph)
        self.assertEqual(view.version, 'A')
        for table, items in ((view.vertices, view.graph.vertices), (view.edges, view.graph.edges)):
            for item in items:
                self.assertEqual(table[item.id].span, view.graph.sources[item.origins[0]])
        return {(view.vertices[e.source].name, view.vertices[e.target].name)
                for e in view.graph.edges if view.edges[e.id].kind == kind}

    def test_final_captures_and_rebinding(self):
        analysis = self.bound(EXAMPLE.read_text(encoding='utf-8'))
        shared = assembly_graph(analysis, '装配')
        self.assertEqual(self.links(shared, 'capture'), {('日报', '实时订单'), ('月报', '实时订单')})
        self.assertEqual(sum(v.name == '实时订单' for v in shared.vertices), 1)
        changed = assembly_graph(analysis, '月报换源')
        self.assertEqual(self.links(changed, 'capture'), {('日报', '实时订单'), ('月报', '历史订单')})
        self.assertEqual(self.links(changed, 'field'),
                         {('系统', '日报'), ('系统', '月报'), ('系统', '实时订单')})
        self.assertTrue(any(u.kind == 'call' for u in changed.unknown))
        self.assertEqual(sum(v.name == '订单客户端' for v in changed.vertices), 1)
        self.assertIn(('历史订单', '订单客户端'), self.links(changed, 'constructs'))
        self.assertIn(('实时订单', '订单客户端'), self.links(changed, 'constructs'))

    def test_scalar_rebinding_before_closure_declaration(self):
        view = assembly_graph(self.bound('f(){x=1 g=0 g(){return x} return g}'), 'f')
        self.assertEqual(view.vertices, ())
        self.assertEqual(view.unknown, ())

    def test_capture_stays_on_original_closure_after_rebinding(self):
        analysis = self.bound('''
            m(){return {x=0}}
            make(){x=m() saved=g g=m() g(){return x} return saved}
            f(){original=make() return original}
        ''')
        view = assembly_graph(analysis, 'f')
        self.assertEqual(self.links(view, 'capture'), {('original', 'x')})

    def test_field_write_requires_existing_public_field(self):
        for factory in ('m(){return {x=0}}', 'class m(){private y=0}'):
            with self.subTest(factory=factory):
                analysis = self.bound(factory + '\nf(){a=m() b=m() a.y=b return a}')
                view = assembly_graph(analysis, 'f')
                self.assertFalse(self.links(view, 'field'))
                self.assertTrue(any(u.kind == 'boundary' for u in view.unknown))
        analysis = self.bound('m(){return {y=0}} f(){a=m() b=m() a.y=b return a}')
        self.assertEqual(self.links(assembly_graph(analysis, 'f'), 'field'), {('a', 'b')})

    def test_equal_inputs_do_not_prove_identity_or_isolation(self):
        analysis = self.bound(EXAMPLE.read_text(encoding='utf-8'))
        view = assembly_graph(analysis, '同源独立')
        sites = {v.span for v in view.vertices if v.kind == 'result'}
        self.assertEqual(len(sites), 2)
        for kind in ('identity', 'resource'):
            self.assertEqual({u.span for u in view.unknown if u.kind == kind}, sites)
        self.assertFalse(self.links(view, 'resource'))
        explicit = assembly_graph(analysis, '同源独立', resources=dict.fromkeys(sites, '池'))
        self.assertEqual(self.links(explicit, 'resource'), {('甲', '池'), ('乙', '池')})
        self.assertEqual(sum(v.kind == 'resource' for v in explicit.vertices), 1)
        self.assertFalse(any(u.kind == 'resource' for u in explicit.unknown))
        self.assertTrue(any(u.kind == 'identity' for u in explicit.unknown))

    def test_reordered_named_and_positional_arguments(self):
        analysis = self.bound('''
            建(值) { return { 值 } }
            选(取, 舍) { return { 内容=取 } }
            入口() {
                左 = 建(值=0)
                右 = 建(值=0)
                包 = 选(舍=右, 取=左)
                return 包
            }
        ''')
        self.assertEqual(self.links(assembly_graph(analysis, '入口'), 'field'), {('包', '左')})
        entry = analysis.definition('入口')
        stmt = entry.body[2]
        positional = replace(stmt, value=replace(stmt.value, keys=()))
        fn = replace(entry, body=(*entry.body[:2], positional, entry.body[3]))
        program = replace(analysis.program, functions=(*analysis.program.functions[:2], fn))
        bound = analyze(program, analysis.environment)
        self.assertEqual(bound.diagnostics, ())
        self.assertEqual(self.links(assembly_graph(bound, '入口'), 'field'), {('包', '右')})

    def test_argument_writes_follow_source_order_once(self):
        text = '''
            新(号) { return { 号 } }
            换(包) {
                原 = 包.引用
                包.引用 = 包.备用
                包.备用 = 原
                return 1
            }
            选(甲, 乙) { return { 内容=甲 } }
            入口(未知) {
                左 = 新(号=1)
                右 = 新(号=2)
                包 = { 引用=左, 备用=右 }
                结果 = 选(实参)
                return 结果
            }
        '''
        for args, target in (
            ('乙=换(包=包), 甲=包.引用', '右'),
            ('甲=包.引用, 乙=换(包=包)', '左'),
            ('乙=未知(项=换(包=包) + 1), 甲=包.引用', '右'),
        ):
            with self.subTest(args=args):
                view = assembly_graph(self.bound(text.replace('实参', args)), '入口')
                self.assertEqual(self.links(view, 'field'), {('结果', target)})

    def test_forwarded_reference_and_unknown_replacement(self):
        text = '''
            建(值) { return { 值 } }
            转(项) { return 项 }
            入口(替代) {
                原 = 建(值=1)
                别名 = 转(项=原)
                包 = 建(值=别名)
                return 包
            }
        '''
        view = assembly_graph(self.bound(text), '入口')
        self.assertEqual(self.links(view, 'field'), {('包', '原')})
        changed = text.replace('return 包', '包.值 = 替代()\n return 包')
        view = assembly_graph(self.bound(changed), '入口')
        self.assertFalse(self.links(view, 'field'))
        self.assertTrue(any(u.kind == 'call' and u.name == '替代' for u in view.unknown))

    def test_uncertain_rebinding_drops_stale_links(self):
        for boundary in ('if 条件 { 包.值 = 右 }', '包.值 = 回路()',
                         '判断 = 条件 ∧ 改(包=包, 值=右)'):
            analysis = self.bound('''
                建(值) { return { 值 } }
                改(包, 值) { 包.值 = 值 return 1 > 0 }
                回路() { return 回路() }
                入口(条件) {
                    左 = 建(值=0)
                    右 = 建(值=1)
                    包 = 建(值=左)
                    ''' + boundary + '''
                    return 包
                }
            ''')
            view = assembly_graph(analysis, '入口')
            self.assertFalse(self.links(view, 'field'))
            self.assertTrue(any(u.kind == 'boundary' for u in view.unknown))
