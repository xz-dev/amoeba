import unittest
from dataclasses import replace
from pathlib import Path

from amoeba_core import analyze
from amoeba_core.flow import program_flow
from amoeba_frontend import parse
from amoeba_sdk import Environment, Graph

EXAMPLES = Path(__file__).resolve().parents[2] / 'examples'


def bound(text):
    program, errors = parse(text, 'reports.al')
    assert not errors, errors
    return analyze(program, Environment('v1', frozenset({'客户端.查询'}), frozenset({'超时'})))


def reachable(graph, root):
    seen = {root}
    todo = [root]
    for source in todo:
        for edge in graph.edges:
            if edge.source == source and edge.target not in seen:
                seen.add(edge.target)
                todo.append(edge.target)
    return seen


class FlowTests(unittest.TestCase):
    def test_report_budgets(self):
        orders = (EXAMPLES / 'retry/cases/orders.al').read_text(encoding='utf-8')
        call = '(当前月份) { return 查询订单(月份=当前月份, 超时最多重试=3) }\n'
        source = '日报' + call + '月报' + call + orders[orders.index('查询订单(月份, 超时最多重试) {'):]
        analysis = bound(source)
        self.assertFalse(analysis.diagnostics)
        flow = program_flow(analysis, ['日报', '月报'])
        self.assertIsInstance(flow.calls, Graph)
        self.assertIsInstance(flow.control, Graph)
        self.assertEqual(flow.version, 'v1')
        query = analysis.definition('查询订单')
        budget = query.params[1]
        actuals = [flow.call_points[e.source] for e in flow.calls.edges
                   if flow.call_edges[e.id] == 'binds' and flow.call_points[e.target].key is budget]
        self.assertEqual([p.site.owner.name for p in actuals], ['日报', '月报'])
        self.assertEqual(len({p.span for p in actuals}), 2)
        self.assertEqual([source[p.span.start:p.span.end] for p in actuals], ['3', '3'])
        self.assertEqual(len(flow.users('return', definition=query)), 2)
        for p in actuals:
            events = flow.users('event', site=p.site)
            self.assertEqual(len(events), 2)
            self.assertTrue(all(e.entry is p.site.owner and e.context == (p.site,) for e in events))
        for i, p in enumerate(flow.control_points):
            self.assertEqual(flow.control.sources[flow.control.vertices[i].origins[0]], p.span)
            if p.kind == 'entry':
                reached = reachable(flow.control, i)
                self.assertEqual(reached, {j for j, q in enumerate(flow.control_points) if q.entry is p.entry})
        self.assertIn('back', flow.control_edges)

    def test_two_calls_in_one_expression_match_their_own_returns(self):
        analysis = bound('f() { return g(b=1,a=2) + g(a=2,b=1) } g(a,b) { return a }')
        flow = program_flow(analysis, ['f'])
        pairs = [(flow.call_points[e.source].key.name, flow.call_points[e.target].key.name)
                 for e in flow.calls.edges if flow.call_edges[e.id] == 'binds']
        self.assertEqual(pairs, [('b', 'b'), ('a', 'a'), ('a', 'a'), ('b', 'b')])
        exits = [(e.source, e.target) for e in flow.control.edges if flow.control_edges[e.id] == 'return']
        self.assertEqual(len(exits), 2)
        for v, w in exits:
            self.assertIs(flow.control_points[v].context[-1], flow.control_points[w].site)
            self.assertEqual([e.target for e in flow.control.edges if e.source == v], [w])
        self.assertNotIn(exits[0][1], reachable(flow.control, exits[1][0]))

    def test_recursive_reference_event_and_hole(self):
        analysis = bound((EXAMPLES / 'reports/recursive.al').read_text(encoding='utf-8'))
        flow = program_flow(analysis, ['日报'])
        ref, = flow.users('reference', definition=analysis.definition('查询'))
        self.assertEqual(ref.reason, 'unknown_recursive_summary')
        self.assertEqual([s.caller for s in ref.context], ['日报', '查询'])
        effect, = analysis.program.effects
        event, = flow.users('event', definition=effect)
        self.assertEqual(event.reason, 'black_box')
        failure, = flow.users('failure', site=event.site)
        self.assertEqual(failure.reason, 'external_failure')
        self.assertIs(failure.entry, analysis.definition('日报'))
        hole, = flow.users('unknown', site=ref.context[-1])
        self.assertEqual(hole.reason, 'explicit_hole')
        self.assertEqual(hole.context, ref.context)
        self.assertEqual([p.reason for p in flow.users('resume', site=event.site)], ['unknown_return'])
        self.assertEqual([p.reason for p in flow.users('resume', site=ref.site)], ['unknown_return'])
        for e in flow.control.edges:
            p, q = flow.control_points[e.source], flow.control_points[e.target]
            self.assertNotIn(p.kind, ('failure', 'unknown'))
            if p is ref:
                self.assertIn(q.kind, ('resume', 'failure'))
                self.assertIs(q.site, ref.site)

    def test_short_circuit_nested_order_and_dead_code(self):
        analysis = bound('effect a() effect b() effect c(x) effect d() '
                         'f(x){ if x ∧ c(x=b()) { return a() } return 0 y=d() }')
        flow = program_flow(analysis, ['f'])
        self.assertEqual([p.definition.name for p in flow.users('event')], ['b', 'c', 'a'])
        branch = next(i for i, p in enumerate(flow.control_points) if p.kind == 'branch')
        skip, = [e.target for e in flow.control.edges if e.source == branch and flow.control_edges[e.id] == 'false']
        self.assertEqual(flow.control_points[skip].kind, 'return')
        self.assertEqual(reachable(flow.control, skip), {skip})

    def test_initialization_and_for_sequence_are_outside_loop(self):
        analysis = bound('effect init() effect seq() effect work(x) v=init() '
                         'f(){ for x in seq(){ y=work(x=x) } return v }')
        self.assertFalse(analysis.diagnostics)
        flow = program_flow(analysis, [analysis.definition('f')])
        self.assertEqual([p.definition.name for p in flow.users('event')], ['init', 'seq', 'work'])
        loop, = [i for i, p in enumerate(flow.control_points) if p.kind == 'loop']
        inside = [flow.control_points[i] for i in reachable(flow.control, loop)]
        self.assertEqual([p.definition.name for p in inside if p.kind == 'event'], ['work'])
        self.assertIn('initializes', flow.call_edges)

    def test_initializer_stops_at_uninitialized_binding(self):
        for value, helper in [('b', ''), ('read()', 'read(){return b}'),
                              ('read()', 'read(){b=2 return 0}'), ('b.run()', ''),
                              ('read()', 'read(){readonly b return 0}'),
                              ('read()', 'read(){readonly b=1 return 0}')]:
            with self.subTest(value=value, helper=helper):
                analysis = bound(f'a={value}\nb=1\n{helper}\nf(){{return a}}')
                self.assertFalse(analysis.diagnostics)
                use, = [u for u in analysis.variable_uses if u.target.name == 'b']
                flow = program_flow(analysis, 'f')
                failure, = flow.users('failure')
                self.assertEqual((failure.reason, failure.span), ('uninitialized_variable', use.reference.span))
                self.assertFalse(flow.users('initialize') or flow.users('return') or flow.users('resume'))

    def test_readonly_evaluates_initializer_once_before_target_check(self):
        for bindings, ready in [('a=read()\nb=1', False), ('b=1\na=read()', True)]:
            with self.subTest(ready=ready):
                analysis = bound(f'effect init()\n{bindings}\nread(){{readonly b=init() return 0}}\nf(){{return a}}')
                self.assertFalse(analysis.diagnostics)
                flow = program_flow(analysis, 'f')
                event, = flow.users('event')
                self.assertEqual(event.definition.name, 'init')
                self.assertEqual(bool(flow.users('readonly')), ready)
                self.assertEqual(bool(flow.users('return')), ready)
                failures = [p.span for p in flow.users('failure') if p.reason == 'uninitialized_variable']
                use, = [u for u in analysis.variable_uses if u.target.name == 'b']
                self.assertEqual(failures, [] if ready else [use.reference.span])

    def test_initializer_branch_keeps_both_possible_exits(self):
        analysis = bound('a=read(x=0)\nb=1\nread(x){if x {return b} return 0}\nf(){return a}')
        flow = program_flow(analysis, 'f')
        failure, = flow.users('failure')
        self.assertEqual(failure.reason, 'uninitialized_variable')
        self.assertEqual([p.definition.name for p in flow.users('initialize')], ['a', 'b'])
        self.assertTrue(flow.users('return', definition=analysis.definition('f')))

    def test_initializer_order_is_local_to_entry(self):
        main, errors = parse('a=lib.b\nimport ./lib.al as lib\nf(){return a}', 'main.al')
        self.assertFalse(errors)
        lib, errors = parse('b=1\nc=b\ng(){return c}', 'lib.al')
        self.assertFalse(errors)
        program = replace(main, functions=main.functions + lib.functions, variables=main.variables + lib.variables,
                          imports=(replace(main.imports[0], target='lib.al'),))
        analysis = analyze(program, Environment('v1'))
        self.assertFalse(analysis.diagnostics)
        flow = program_flow(analysis, ['g', 'f'])
        self.assertEqual([p.entry.name for p in flow.users('return')], ['g'])
        failure, = flow.users('failure')
        self.assertEqual((failure.entry.name, failure.reason), ('f', 'uninitialized_variable'))

    def test_invalid_calls_do_not_evaluate_arguments(self):
        main, errors = parse('import ./lib.al as 库\neffect 读() effect 写(值) '
                             '入口(){return 缺(值=读())} 私(){return 库.写入(值=读())} '
                             '错(){return 写(值=读(),错键=读())} 动(k){return k(值=读())}', 'main.al')
        self.assertFalse(errors)
        lib, errors = parse('private 写入(值){return 值}', 'lib.al')
        self.assertFalse(errors)
        program = replace(main, functions=main.functions + lib.functions,
                          imports=(replace(main.imports[0], target='lib.al'),))
        analysis = analyze(program, Environment('v1'))
        for entry, reason in [('入口', 'unresolved_call'), ('私', 'private_name'), ('错', 'unknown_argument')]:
            with self.subTest(entry=entry):
                flow = program_flow(analysis, [entry])
                call, = flow.users('call')
                failure, = flow.users('failure', site=call.site)
                self.assertEqual((failure.reason, failure.span), (reason, call.site.call.span))
                self.assertFalse(flow.users('event'))
                self.assertFalse(flow.users('return'))
                self.assertEqual([p.site for p in flow.call_points if p.kind == 'call'], [call.site])
        dynamic = program_flow(analysis, ['动'])
        self.assertEqual([p.definition.name for p in dynamic.users('event')], ['读'])
        self.assertTrue(dynamic.users('return'))

    def test_omit_is_an_unknown_terminal_not_a_return_or_failure(self):
        analysis = bound('入口(){return 汇总()} 汇总(){omit}')
        flow = program_flow(analysis, ['入口'])
        site, = analysis.calls
        hole, = flow.users('unknown', definition=site.target, site=site)
        self.assertEqual(hole.span, site.target.body[0].span)
        self.assertFalse(flow.users('failure') or flow.users('resume') or flow.users('return'))

    def test_invalid_bindings_stop_before_return(self):
        analysis = bound('f(){ return g(other=1) } g(x){ return x } h(){ return unknown }')
        flow = program_flow(analysis, ['f', 'h'])
        self.assertFalse(flow.users('return'))
        self.assertEqual({p.reason for p in flow.users('failure')}, {'missing_argument', 'unresolved_name'})

    def test_unknowns_and_no_fallthrough_from_failed_callee(self):
        analysis = bound('f(k){ return k() } g(){ return bad() } bad(){ a=1 } h(){ return missing() }')
        flow = program_flow(analysis, ['f', 'g', 'h'])
        self.assertEqual([p.entry.name for p in flow.users('return')], ['f'])
        self.assertEqual({p.reason for p in flow.users('call')}, {'', 'dynamic_call', 'unresolved_call'})
        missing, = flow.users('failure', definition=analysis.definition('bad'))
        self.assertEqual(missing.reason, 'missing_return')
        self.assertEqual(missing.context[0].caller, 'g')
        with self.assertRaises(LookupError):
            program_flow(analysis, ['missing'])
        with self.assertRaises(ValueError):
            program_flow(analysis, [])
