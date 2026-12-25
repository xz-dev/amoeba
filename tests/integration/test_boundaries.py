import json
import unittest
from dataclasses import replace

from amoeba_core import analyze
from amoeba_core.boundaries import boundaries
from amoeba_frontend import parse
from amoeba_sdk import Environment


def draft(text, source='draft.al'):
    program, errors = parse(text, source)
    assert not errors, errors
    return analyze(program, Environment('v1'))


class BoundariesTests(unittest.TestCase):
    def test_named_shell_and_reverse_users(self):
        text = '末(a,b){return a+b} 转(x,y){return 末(b=x,a=y)} 首(k){return 转(x=k,y=1)}'
        result = boundaries(draft(text))
        json.dumps(result)
        shell, = result['forward']
        self.assertEqual(shell['mapping'], {'b': 'x', 'a': 'y'})
        arg = shell['arguments'][0]
        self.assertEqual(text[arg['span']['start']:arg['span']['end']], 'x')
        self.assertEqual(result['regions'], [{'entry': '首', 'members': sorted(['转', '末'])}])
        self.assertEqual(result['definitions'][0]['callers'], sorted(['首', '转']))
        more = boundaries(draft(text + ' 另(){return 末(a=0,b=1)}'))
        self.assertEqual(more['regions'], [{'entry': '首', 'members': ['转']}])

    def test_unknown_escape_and_cycles_are_not_exclusive(self):
        for text in ['甲(){return 乙()} 乙(){return 甲()}',
                     '甲(){return 乙()} 乙(){return 1} 丙(){return 乙}',
                     '甲(){return 乙()} 乙(){sorry}',
                     '甲(k){return 乙(k=k)} 乙(k){return k()}']:
            with self.subTest(text=text):
                card = boundaries(draft(text))
                self.assertFalse(card['regions'])
                self.assertTrue(card['gaps'])
        shadow = boundaries(draft('乙(){return 1} 甲(乙){return 乙()}'))
        self.assertFalse(shadow['calls'])
        self.assertFalse(shadow['definitions'][0]['users'])

    def test_class_shared_write_not_shared_read(self):
        text = ('class 箱(c){配置=c 左=0 右=0 '
                '甲(){this.左=1 return this.配置} 乙(){this.左=2 return this.配置} '
                '丙(){this.右=1 return this.配置} 丁(){return this.右}}')
        card, = boundaries(draft(text))['classes']
        self.assertEqual([link['fields'] for link in card['links']], [['左'], ['右']])
        self.assertEqual(len(card['groups']), 2)
        self.assertTrue(card['candidate'])
        joined, = boundaries(draft(text.replace('this.右=1', 'this.左=3 this.右=1')))['classes']
        self.assertFalse(joined['candidate'])
        alias = boundaries(draft('class 箱(){值=0 甲(){a=this a.值=2 return a.值}}'))
        self.assertFalse(alias['classes'][0]['methods'][0]['writes'])
        self.assertIn('receiver_alias', {g['reason'] for g in alias['gaps']})

    def test_class_gaps_are_local_and_preserve_direct_links(self):
        for body, reason in [('a=this a.x=2 return 1', 'indirect_field'), ('omit', 'explicit_hole'),
                             ('return this.H', 'method_binding_not_expanded'),
                             ('this.H=1 return 0', 'method_binding_not_expanded'),
                             ('return H', 'method_binding_not_expanded'),
                             ('return k()', 'unknown_call'), ('L(){return this.x} return 1', 'nested_closure')]:
            with self.subTest(body=body):
                text = ('class G(){x=0 y=0 F(k){' + body + '} H(){return this.x} I(){this.x=1 return 0}} '
                        'private class A(){x=0 y=0 F(){this.x=3 return this.x} G(){this.y=4 return this.y}}')
                unresolved, clean = boundaries(draft(text))['classes']
                self.assertIn(reason, {g['reason'] for g in unresolved['gaps']})
                self.assertFalse(unresolved['candidate'])
                self.assertFalse(unresolved['methods'][0]['sites'])
                self.assertEqual(unresolved['groups'], [['F'], ['H', 'I']])
                self.assertEqual(unresolved['links'], [{'methods': ['H', 'I'], 'fields': ['x']}])
                self.assertFalse(clean['gaps'])
                self.assertTrue(clean['candidate'])

    def test_returned_method_captures_receiver(self):
        for body, binding in [('return this.G', 'this.G'), ('h=G return h', 'G'),
                              ('return [G]', 'G'), ('return {g=G}', 'G')]:
            with self.subTest(body=body):
                text = ('class A(){x=0 F(){' + body + '} G(){this.x=1 return 0}} '
                        'R(){a=A() b=a.F() readonly b return a.G()} '
                        'class B(){F(G){return G} G(){return 0}}')
                captured, shadowed = boundaries(draft(text))['classes']
                gap, = captured['gaps']
                self.assertEqual(gap['reason'], 'method_binding_not_expanded')
                self.assertEqual(text[gap['span']['start']:gap['span']['end']], binding)
                self.assertFalse(captured['methods'][0]['reads'])
                self.assertFalse(captured['candidate'])
                self.assertTrue(shadowed['candidate'])

    def test_class_field_captures_method(self):
        for value in ('G', '[G]', '{h=G}'):
            with self.subTest(value=value):
                text = ('class A(){x=0 a=' + value + ' F(){return this.a} G(){this.x=1 return 0}} '
                        'R(){a=A() b=a.F() readonly b return a.G()}')
                card, = boundaries(draft(text))['classes']
                gap, = card['gaps']
                self.assertEqual(gap['reason'], 'method_binding_not_expanded')
                self.assertEqual(gap['span']['start'], text.index('G'))
                self.assertFalse(card['candidate'])

    def test_record_shorthand_reports_each_method_reference_once(self):
        for value, spans in [('{G}', [(17, 18)]), ('{G,h=G}', [(17, 18), (21, 22)]), ('{G=1}', [])]:
            with self.subTest(value=value):
                report = boundaries(draft('class A(){x=0 a=' + value + ' F(){return this.a} G(){this.x=1 return 0}}'))
                for scope in (report['classes'][0], report):
                    self.assertEqual([(g['span']['start'], g['span']['end']) for g in scope['gaps']
                                      if g['reason'] == 'method_binding_not_expanded'], spans)

    def test_readonly_freeze_blocks_only_its_class(self):
        text = ('class A(){x=0 F(){a=this.x readonly a return a} G(){return this.x}} '
                'class B(){x=0 F(){return this.x} G(){return this.x}}')
        frozen, clean = boundaries(draft(text))['classes']
        gap, = frozen['gaps']
        self.assertEqual(gap['reason'], 'readonly_freeze_not_expanded')
        self.assertEqual(text[gap['span']['start']:gap['span']['end']], 'readonly a')
        self.assertEqual(frozen['methods'][0]['reads'], ['x'])
        self.assertFalse(frozen['candidate'])
        self.assertFalse(clean['gaps'])
        self.assertTrue(clean['candidate'])

    def test_method_and_nested_parameter_shadow_top_definition(self):
        result = boundaries(draft('F(){return 1} class A(){F(){return 2} G(){return F()}} '
                                  'B(){L(F){return F()} return 0}'))
        self.assertFalse(result['definitions'][0]['users'])
        self.assertFalse(result['calls'])

    def test_control_and_data_sources_cross_call(self):
        result = boundaries(draft('effect 发(值) 送(x){return 发(值=x)} '
                                  '查(ok,y,z){if ok {a=送(x=y) return a} return z}'))
        points = result['points']
        event, = [e for e in result['exits'] if e['kind'] == 'event' and points[e['point']]['entry'] == '查']
        self.assertEqual({points[i]['name'] for i in event['inputs']}, {'ok', 'y'})
        self.assertTrue(points[event['point']]['context'])
        self.assertTrue({'event', 'write', 'failure', 'return', 'unknown'} <= {e['kind'] for e in result['exits']})
        self.assertEqual([c['target'] for c in result['calls']], ['送'])

    def test_reject_mixed_source_record_key(self):
        program, errors = parse('F(x){return {label=x}}', 'draft.al')
        self.assertFalse(errors)
        fn, = program.functions
        stmt, = fn.body
        (key, value), = stmt.value.fields
        key = replace(key, span=replace(key.span, source='else.al'))
        record = replace(stmt.value, fields=((key, value),))
        fn = replace(fn, body=(replace(stmt, value=record),))
        info = analyze(replace(program, functions=(fn,)), Environment('v1'))
        with self.assertRaisesRegex(ValueError, 'mixed sources'):
            boundaries(info)

    def test_reject_incomplete_scope(self):
        info = draft('甲(){return 0}')
        other = draft('乙(){return 1}', 'other.al')
        mixed = replace(info.program, functions=info.program.functions + other.program.functions)
        incomplete = replace(draft('甲(){return 乙()} 乙(){return 1}'), calls=())
        for bad in [replace(info, program=mixed), incomplete, draft('值=0 甲(){return 值}'), draft('甲(){return 未知}')]:
            with self.assertRaises(ValueError):
                boundaries(bad)
