import unittest

from amoeba_core import analyze
from amoeba_core.dataflow import EDGE_KINDS, POINT_KINDS, data_flow
from amoeba_frontend import parse
from amoeba_sdk import Environment, Graph


def flow(text, entries='查'):
    program, errors = parse(text, 'reports.al')
    assert not errors, errors
    analysis = analyze(program, Environment('v1'))
    assert not analysis.diagnostics, analysis.diagnostics
    return data_flow(analysis, entries)


def pairs(result, kind):
    return [(result.points[e.source], result.points[e.target]) for e in result.graph.edges
            if result.edge_kinds[e.id] == kind]


class DataFlowTests(unittest.TestCase):
    def test_whole_object_consumers_observe_only_reaching_writes(self):
        for prefix in ('', 'clone '):
            with self.subTest(prefix=prefix):
                result = flow('effect 发送(原件) 改(副){副.金额=7 return 0} '
                              '查(){单={金额=3} ' + prefix + '旧=单 甲=发送(原件=单) '
                              'i=改(副=旧) 乙=发送(原件=单) return 单}')
                reached = {i for i, p in enumerate(result.points)
                           if p.kind == 'field_write' and p.owner.name == '改'}
                while True:
                    more = {e.target for e in result.graph.edges if e.source in reached} - reached
                    if not more:
                        break
                    reached.update(more)
                self.assertEqual([i in reached for i, p in enumerate(result.points)
                                  if p.name == '原件' and p.kind == 'actual'
                                  or p.kind == 'return' and p.owner.name == '查'],
                                 [False, not prefix, not prefix])
                self.assertEqual([(p.name, q.kind) for p, q in pairs(result, 'may_write')
                                  if q.kind in ('actual', 'return')],
                                 [('发送', 'actual'), ('发送', 'return'), ('发送', 'return')])

    def test_external_observation_after_all_arguments_through_cycle(self):
        result = flow('effect 发(包,号) 改(x){x.价=7 return 0} '
                      '查(){单={价=1,环=0} 包={内=[单]} 单.环=包 a=发(包=包,号=改(x=单)) return 包}')
        self.assertEqual([q.kind for p, q in pairs(result, 'reads')
                          if p.kind == 'field_write' and p.owner.name == '改'], ['actual', 'return'])
        self.assertFalse(any(p.kind == 'field_write' and q.kind in ('actual', 'return')
                             for p, q in pairs(result, 'alias')))

    def test_dynamic_call_reaches_declaration_time_capture(self):
        for call in ('走=写()', '别=写 走=别()', '走=传(k=写)'):
            with self.subTest(call=call):
                result = flow('传(k){return k()} 查(){单={价=1} 旧=单 写(){单.价=7 return 0} '
                              '单={价=2} ' + call + ' return 旧.价+单.价}')
                reads = [p for p in result.points if p.kind == 'field_read']
                self.assertEqual([(p.reason, q) for p, q in pairs(result, 'may_write') if q.kind == 'field_read'],
                                 [('dynamic_call', reads[0])])

    def test_predeclared_closure_keeps_identity_after_rebinding(self):
        for before, call in [('saved=g g=0', 'saved()'), ('h(){return g()}', 'h()')]:
            with self.subTest(before=before):
                result = flow('查(){a={x=1} ' + before + ' g(){a.x=7 return 1} t=' + call + ' return a.x}')
                self.assertEqual([q.name for _, q in pairs(result, 'may_write') if q.kind == 'field_read'], ['x'])
        result = flow('查(){a={x=1} g=7 g(){return a} return g}')
        self.assertEqual([p.kind for p, q in pairs(result, 'reads') if q.name == 'g'], ['write'])

    def test_readonly_tracks_definite_objects_after_rhs(self):
        for root in ('a', '{内=a}', '[a]'):
            with self.subTest(root=root):
                result = flow('effect 读() 查(){a={v=1} b=a 包=' + root + ' readonly 包 b.v=读() return a.v}')
                self.assertEqual(result.points[-1].reason, 'readonly')
                self.assertEqual([p.name for p in result.points if p.kind == 'result'], ['读'])
                self.assertEqual([p.name for p in result.points if p.kind == 'field_write' and p.name == 'v'], ['v'])
                self.assertFalse(any(p.kind == 'return' for p in result.points))
        for setup in ('readonly a clone a=a', 'readonly a a={v=2}', 'if x{readonly a}',
                      'while x{readonly a}', 'b=a if x{b={v=2}} readonly b',
                      'b=a if x{b=1} readonly b', 'readonly b=a if x{a={v=2}}'):
            with self.subTest(setup=setup):
                result = flow('查(x){a={v=1} ' + setup + ' a.v=3 return a.v}')
                self.assertEqual(result.points[-1].kind, 'return')

    def test_branch_local_record_has_no_unwritten_input_field(self):
        result = flow('查(c){r={v=1} a={x=r} if c{a={x=0} a.x=r} t=a.x readonly t r.v=7 return r.v}')
        self.assertEqual(result.points[-1].reason, 'readonly')
        self.assertEqual([p.name for p in result.points if p.kind == 'field_write' and p.name == 'v'], ['v'])

    def test_weak_field_is_not_a_definite_readonly_path(self):
        for setup in ('k=a if true{k={顶点=0}} k.顶点=r', 'if false{a.顶点=r}'):
            with self.subTest(setup=setup):
                result = flow('查(a){r={v=1} ' + setup + ' readonly a r.v=2 t=a.顶点 return r.v}')
                self.assertEqual(result.points[-1].kind, 'return')
                self.assertEqual({p.kind for p, q in pairs(result, 'reads') if q.name == '顶点'},
                                 {'field_write', 'unknown_alias'})
        result = flow('查(a){r={v=1} a.顶点=r readonly a r.v=2 return r.v}')
        self.assertEqual(result.points[-1].reason, 'readonly')

    def test_joined_capture_readiness_precedes_arguments(self):
        for body, expected in [('a', []), ('k', ['读', 'g'])]:
            with self.subTest(body=body):
                result = flow('effect 读() 查(x){a=1 g=f if x{g=h} t=g(k=读()) '
                              'f(k){return a} h(k){return ' + body + '} return t}')
                self.assertEqual([p.name for p in result.points if p.kind == 'result'], expected)
                if not expected:
                    self.assertEqual(result.points[-1].reason, 'uninitialized_capture')

    def test_clone_receiver_kind_joins_loop_sources(self):
        for next_value, body, arg, expected in [('{接上=f}', '元素.v=2', 'a', ['v']), ('[]', '元素.v=2', 'a', []),
                                                ('{接上=f}', 'a.v=2', '0', [])]:
            with self.subTest(next_value=next_value, body=body):
                result = flow('查(){a={v=1} f(元素){' + body + ' return 0} s=[] for i in [1,2]{'
                              'clone b=s x=b.接上(元素=' + arg + ') s=' + next_value + '} return a.v}')
                self.assertEqual([q.name for _, q in pairs(result, 'may_write') if q.kind == 'field_read'
                                  and q.name == 'v'], expected)

    def test_dynamic_capture_readiness_precedes_arguments(self):
        for setup, call in [('', 'f'), ('g=f f=0', 'g'), ('盒={做=f}', '盒.做')]:
            with self.subTest(call=call):
                result = flow('effect 读() 查(){a={v=1} ' + setup + ' t=' + call + '(x=读()) f(x){return a} return a.v}')
                self.assertEqual(result.points[-1].reason, 'uninitialized_capture')
                self.assertFalse(any(p.kind in ('unknown_write', 'result', 'return') for p in result.points))
        for setup, body in [('', 'x'), ('f=g g(x){return x}', 'a')]:
            with self.subTest(setup=setup):
                result = flow('effect 读() 查(){a=1 ' + setup + ' t=f(x=读()) f(x){return ' + body + '} return t}')
                self.assertEqual([p.name for p in result.points if p.kind == 'result'], ['读', 'f'])

    def test_member_reference_selected_before_arguments(self):
        for call, expected in [('t=盒.做(k=换(盒=盒,新=空))', ['盒.做']),
                               ('t=包.盒.做(k=换(盒=盒,新=空))', ['包.盒.做']),
                               ('u=换(盒=盒,新=空) t=包.盒.做(k=0)', [])]:
            with self.subTest(call=call):
                result = flow('换(盒,新){盒.做=新 return 0} 查(){单={价=1} 写(k){单.价=7 return k} '
                              '空(k){return k} 盒={做=写} 包={盒} ' + call + ' return 单.价}')
                self.assertEqual([p.name for p, q in pairs(result, 'may_write') if q.name == '价'], expected)
                self.assertEqual([p.name for p in result.points if p.kind == 'result'].count('换'), 1)

    def test_loop_opaque_return_keeps_previous_sequence_possible(self):
        result = flow('effect 取() effect 读() 拿(){return 取()} 查(){q=1 a={接上=f} '
                      'for i in [1,2]{旧=a a=拿() if i>1{a.接上=f t=旧.接上(元素=读())}} '
                      'f(元素){return q} return 0}')
        self.assertIn('读', [p.name for p in result.points if p.kind == 'result'])

    def test_written_append_field_checks_capture_before_arguments(self):
        result = flow('effect 读() 查(a){q=1 a.接上=f t=a.接上(元素=读()) f(元素){return q} return 1}')
        self.assertEqual(result.points[-1].reason, 'uninitialized_capture')
        self.assertFalse(any(p.kind in ('unknown_write', 'result', 'return') for p in result.points))

    def test_sequence_append_and_record_method_share_spelling_not_receiver(self):
        result = flow('查(){a={v=1} 原=[a] 新=原.接上(元素=2) a.v=3 return 新}')
        self.assertFalse(any(p.kind == 'unknown_write' for p in result.points))
        self.assertEqual([p.name for p, q in pairs(result, 'reads') if q.kind == 'return' and p.name == 'v'], ['v'])
        result = flow('查(x){a={v=1} 原=[a] if x{原=[2]} 新=原.接上(元素=2) readonly 新 a.v=3 return a.v}')
        self.assertEqual(result.points[-1].kind, 'return')
        result = flow('查(){a={v=1} b={v=2} 写(元素){a.v=7 return 元素} '
                      '盒={接上=写,旁=b} t=盒.接上(元素=0) return a.v+b.v}')
        reads = [p for p in result.points if p.kind == 'field_read' and p.name == 'v']
        self.assertEqual([q for _, q in pairs(result, 'may_write')], [reads[0]])
        result = flow('查(盒){t=盒.接上(元素=0) return 盒.v}')
        self.assertEqual([q.name for _, q in pairs(result, 'may_write')], ['v'])

    def test_failed_target_stops_after_rhs(self):
        for stmt in ('clone b=x', 'readonly b=1'):
            with self.subTest(stmt=stmt):
                result = flow('a=f() b=1 f(){x=1 ' + stmt + ' return 0} 查(){return a}')
                self.assertEqual([p.name for p in result.points if p.kind == 'write'], ['x'])
                self.assertEqual(result.points[-1].reason, 'uninitialized_variable')
                self.assertEqual(result.points[-2].kind, 'clone' if stmt.startswith('clone') else 'value')

    def test_opaque_write_through_returned_alias(self):
        result = flow('effect 写(对象) 传(值){return 值} '
                      '查(项){项.金额=1 a=传(值=项) b=写(对象=a) return 项.金额}')
        self.assertIsInstance(result.graph, Graph)
        self.assertEqual(result.version, 'v1')
        for v in result.graph.vertices:
            self.assertEqual(POINT_KINDS[dict(v.attributes)['类别']], result.points[v.id].kind)
            self.assertEqual(result.graph.sources[v.id], result.points[v.id].span)
        for e in result.graph.edges:
            self.assertEqual(EDGE_KINDS[dict(e.attributes)['类别']], result.edge_kinds[e.id])
        write, read = pairs(result, 'may_write')[0]
        self.assertEqual((write.reason, read.name), ('black_box', '金额'))
        self.assertIn(('field_write', read), [(p.kind, q) for p, q in pairs(result, 'reads')])
        self.assertTrue(pairs(result, 'alias'))

    def test_contexts_and_named_arguments(self):
        result = flow('选(x,y){if x{return x} return y} '
                      '甲(){return 选(y=1,x=2)+选(x=3,y=4)} 乙(){return 选(y=5,x=6)}', ['甲', '乙'])
        self.assertEqual([p.name for p in result.points if p.kind == 'actual'], list('yxxyyx'))
        self.assertEqual([(p.name, q.name) for p, q in pairs(result, 'binds')], [(k, k) for k in 'yxxyyx'])
        self.assertEqual(len(pairs(result, 'returns')), 6)
        for p, q in pairs(result, 'returns'):
            self.assertIs(p.context[-1], q.site)
        for e in result.graph.edges:
            self.assertIs(result.points[e.source].entry, result.points[e.target].entry)

    def test_shared_fields_rebinding_and_clone_snapshot(self):
        result = flow('改(x){x.金额=2 return x} 查(){项={金额=1} a=项 clone b=项 '
                      '项={金额=3} c=改(x=a) return a.金额+b.金额+项.金额}')
        reads = [(p.kind, p.owner.name) for p, q in pairs(result, 'reads') if q.kind == 'field_read']
        self.assertEqual(reads, [('field_write', '改'), ('clone', '查'), ('field_write', '查')])
        self.assertFalse(any(q.kind == 'clone' for _, q in pairs(result, 'alias')))
        self.assertTrue(pairs(result, 'clone'))

    def test_if_and_loop_keep_zero_iterations_and_back_edge(self):
        result = flow('查(x){a=0 if x{a=1} while x{a=a+1} return a}')
        reads = [(p, q) for p, q in pairs(result, 'reads') if q.name == 'a']
        self.assertEqual(len(reads), 6)
        self.assertEqual(len({p.span for p, _ in reads}), 3)
        self.assertEqual(len({q.span for _, q in reads}), 2)

    def test_opaque_boundaries_and_no_return_from_hole(self):
        for expr, reason in [('k(x=a)', 'dynamic_call'), ('查(k=k,x=a)', 'unknown_recursive_summary')]:
            with self.subTest(expr=expr):
                result = flow('查(k,x){a={金额=1} b=' + expr + ' return a.金额}')
                self.assertEqual([(p.reason, q.name) for p, q in pairs(result, 'may_write')], [(reason, '金额')])
                self.assertTrue(any(p.kind == 'field_write' for p, _ in pairs(result, 'reads')))
        result = flow('缺(){omit} 查(){a=缺() return a}')
        self.assertIn('explicit_hole', [p.reason for p in result.points])
        self.assertFalse(any(p.kind in ('result', 'return', 'write') for p in result.points))

    def test_bound_global_and_argument_evaluation_order(self):
        result = flow('v=1 改(x){v=x return x} 选(x,y){return y} 查(){a=选(y=改(x=2),x=v) return v}')
        reads = [(p.owner.name, q.owner.name) for p, q in pairs(result, 'reads') if q.name == 'v']
        self.assertEqual(reads, [('改', '查'), ('改', '查')])
        self.assertEqual([p.name for p in result.points if p.kind == 'actual'], ['x', 'y', 'x'])

    def test_nested_snapshot_and_unknown_input_sharing(self):
        result = flow('查(){子={金额=1} 项={内=子} clone b=项 子.金额=2 return b.内.金额}')
        self.assertEqual([p.kind for p, q in pairs(result, 'reads') if q.name == '金额'], ['clone'])
        result = flow('effect 写(对象) 查(x,y){b=写(对象=x) return y.金额}')
        self.assertTrue(pairs(result, 'may_alias'))
        self.assertEqual([q.name for _, q in pairs(result, 'may_write')], ['金额'])

    def test_nested_clone_preserves_call_identity_and_sharing(self):
        for y, expected in [('造(v=2)', 'clone'), ('子', 'field_write')]:
            with self.subTest(y=y):
                result = flow('造(v){return {v}} 查(){子=造(v=1) a={x=子,y=' + y + '} '
                              'clone b=a b.x.v=7 return b.y.v}')
                self.assertEqual([p.kind for p, q in pairs(result, 'reads')
                                  if q.kind == 'field_read' and q.name == 'v'], [expected])

    def test_nested_clone_loop_converges(self):
        for loop in ('for x in [1,2]', 'while 条件'):
            with self.subTest(loop=loop):
                result = flow('查(条件){a={b={v=1}} ' + loop + '{clone a=a} return a.b.v}')
                self.assertEqual([p.kind for p, q in pairs(result, 'reads') if q.name == 'v'],
                                 ['field_write', 'clone'])

    def test_loop_allocation_keeps_previous_instance_writes(self):
        for allocation in ('{v=1}', '造()'):
            with self.subTest(allocation=allocation):
                result = flow('造(){return {v=1}} 查(){a={v=0} b=a for x in [1,2]{b=a a=' + allocation +
                              ' if x>1{a.v=2 return b.v}} return 0}')
                writes = [p for p in result.points if p.kind == 'field_write' and p.name == 'v']
                self.assertEqual(len(writes), 3)
                self.assertEqual([p for p, q in pairs(result, 'reads') if q.name == 'v'], writes)
        result = flow('造(){return {v=1}} 查(){for x in [1,2]{a=造()} b=造() b.v=2 return b.v}')
        self.assertEqual([p.owner.name for p, q in pairs(result, 'reads') if q.name == 'v'], ['查'])

    def test_conditional_alias_writes_and_distinct_clone(self):
        result = flow('effect 写(对象) 查(x){a={金额=1} b={金额=2} clone c=a '
                      'd=a if x{d=b} e=写(对象=d) return a.金额+b.金额+c.金额}')
        self.assertEqual(len(pairs(result, 'may_write')), 2)
        self.assertEqual([p.kind for p, q in pairs(result, 'reads') if q.name == '金额'],
                         ['field_write', 'field_write', 'clone'])
