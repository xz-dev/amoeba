"""A single-file scoped reader exposes the same meanings to the shared tools."""

import unittest
from dataclasses import replace
from itertools import pairwise, product
from pathlib import Path

from amoeba_core import analyze, simulate
from amoeba_language import read_document, read_module
from amoeba_recheck import Rechecks
from amoeba_sdk import Span, Unsupported, same_structure
from amoeba_tools.document import Service

EXAMPLE = (Path(__file__).resolve().parents[2] / 'examples/language/spelling.al').read_text(encoding='utf-8')
SERVICE = Service('scoped', read_document, analyze)


class ScopedDocument(unittest.TestCase):
    def test_only_the_selected_operation_changes(self):
        original = EXAMPLE.replace('\t判断', '  判断')
        expected = EXAMPLE.replace('布尔 || 自然数, 乙) { return 甲 || 乙', '布尔 ∪ 自然数, 乙) { return 甲 ⋎ 乙')
        expected = expected.replace('{ return 甲 || 乙 }', '{ return 甲 ∨ 乙 }')
        for newline in ('\n', '\r\n'):
            text = original.replace('\n', newline)
            view = SERVICE.inspect(text, '稿')
            self.assertFalse(view.diagnostics)
            self.assertEqual(view.analysis.program, read_module(text, '稿').program)
            formatted = SERVICE.format(view)
            self.assertEqual(formatted, expected.replace('\n', newline))
            after = SERVICE.inspect(formatted, '稿')
            self.assertNotEqual(after.version, view.version)
            self.assertEqual(SERVICE.format(after), formatted)
            self.assertTrue(same_structure(view.analysis.program, after.analysis.program))
            for v in (view, after):
                start = v.text.index('判断(') + len('判断(')
                offset = v.text.index('return 甲', start) + len('return ')
                self.assertEqual(v.definition_at(offset), Span('稿', start, start + 1))
                self.assertIn('乙', v.completions_at(offset))
                for name in ('外面', '判断', '再判', '恢复'):
                    for a, b in product((False, True), repeat=2):
                        run = simulate(v.analysis, name, (a, b), 'SD')
                        self.assertIs(run.result, a or b)
                        self.assertFalse(run.events)
                        self.assertEqual(tuple(run.remaining), ('S', 'D'))

    def test_same_declaration_after_boundary_change_failure_and_undo(self):
        rule = '取(符号){return {别名=[{符号,原写法=43,首选=true}]}}\n'
        head = 'syntax 取(符号="⊕"){'
        body = '算(数){return 数 + 1}'
        enabled = rule + head + body + '}'
        outside = rule + head + '}' + body
        wrong = outside.replace('数 + 1', '数 ⊕ 1')
        cache = Rechecks(verify=True)
        versions = {}
        for text, expected in [(enabled, '⊕'), (outside, '+'), (wrong, None),
                               (enabled.replace('"⊕"', '"⊞"'), '⊞'), (enabled, '⊕')]:
            view = SERVICE.inspect(text, '稿')
            self.assertEqual(versions.setdefault(text, view.version), view.version)
            if not expected:
                self.assertEqual(view.diagnostics[0].span.start, text.rindex('⊕'))
                self.assertIsNone(view.definition_at(text.rindex('数')))
                with self.assertRaises(Unsupported):
                    SERVICE.format(view)
                continue
            printed = cache.compute('format', (view.version, view.document), lambda view=view: SERVICE.format(view))
            self.assertEqual(printed, text.replace('数 + 1', f'数 {expected} 1'))
            self.assertEqual(view.definition_at(text.rindex('数')).start, text.index('数'))
        self.assertEqual(len(set(versions.values())), 4)
        self.assertEqual((cache.recomputed, cache.hits, cache.verified), (3, 1, 1))

    def test_indent_block_starts_below_the_last_line_of_its_header(self):
        rule = 'r(){return{缩进=true,别名=[{符号=94,原写法=43,首选=true}]}}\nsyntax r(){'
        for body in ('syntax r(){syntax r(){f():\n return 1\n}}}',
                     'f():\n return 1}syntax r(){g():\n  return 2}',
                     'f(x):\n  return x+1\ng():\n return 2\n}',
                     'f(\n x):\n  return x+1\n}',
                     'f(\n x):\n  return x+1\n g():\n  return 3\n}',
                     'f(x:{\n a:布尔}):\n  return x.a\n}',
                     'f(x):\n  if (\n  x>0):\n   return x+1\n  return 0\n}'):
            with self.subTest(body=body):
                view = SERVICE.inspect(rule + body, '稿')
                self.assertFalse(view.diagnostics)
                printed = SERVICE.format(view)
                self.assertEqual(SERVICE.format(SERVICE.inspect(printed, '稿')), printed)
                self.assertNotIn('x+1', printed)
                for head, following in pairwise(printed.splitlines()):
                    if head.endswith(':'):
                        self.assertGreater(following.count('\t'), head.count('\t'))

    def test_multiline_activation_uses_its_last_physical_line(self):
        for keyword in ('syntax', 'language'):
            text = 'r(){return{缩进=true}}\n' + keyword + ' r( // }\n ){f():\n  return 1\n}'
            view = SERVICE.inspect(text, '稿')
            self.assertFalse(view.diagnostics)
            self.assertEqual(SERVICE.format(view), text.replace('\n )', '\n)').replace('\n  return', '\n\treturn'))

    def test_newline_inside_a_symbol_does_not_indent_the_next_sibling(self):
        text = 'r(x:自然数){return{缩进=true}}\nsyntax r(\nx="\n"){f():\n return 1\ng=1}'
        view = SERVICE.inspect(text, '稿')
        self.assertFalse(view.diagnostics)
        expected = text.replace('\nx=', '\n\tx=').replace('\n return', '\n\treturn')
        self.assertEqual(SERVICE.format(view), expected)
        self.assertEqual(SERVICE.format(SERVICE.inspect(expected, '稿')), expected)

    def test_preference_follows_the_resolved_rule(self):
        rules = ('加(符号){return {别名=[{符号,原写法=43,首选=true,开放=true}]}}\n'
                 '减(符号){return {别名=[{符号,原写法=45,首选=true,覆盖=true}]}}\n')
        for calls in ('加(符号="⊕"),减(符号="⊕")', '减(符号="⊕"),加(符号="⊕")'):
            text = rules + 'syntax ' + calls + '{算(){return 3 + 1 - 2}}'
            view = SERVICE.inspect(text, '稿')
            self.assertFalse(view.diagnostics)
            self.assertEqual(SERVICE.format(view), text.replace(' - ', ' ⊕ '))

    def test_conflicting_or_invalid_preferences(self):
        for body, code in [('{符号=8853,原写法=43,首选=1}', 'invalid_syntax_rule'),
                           ('{符号=8853,原写法=43,首选=true,运算=算}', 'invalid_syntax_rule'),
                           ('{符号=8853,原写法=43,首选=true},{符号=8854,原写法=43,首选=true}', 'ambiguous_syntax')]:
            text = '算(x,y){return x + y}\n规则(){return {别名=[' + body + ']}}\nsyntax 规则(){例(){return 3 + 1}}'
            view = SERVICE.inspect(text, '稿')
            self.assertEqual([d.code for d in view.diagnostics], [code])
            with self.assertRaises(Unsupported):
                SERVICE.format(view)

    def test_duplicate_printing_rules_do_not_pick_a_winner_by_order(self):
        def read(text, source):
            doc = read_document(text, source)
            return replace(doc, spellings=(*doc.spellings, ('or', '||')))

        service = Service('duplicate', read, analyze)
        view = service.inspect(EXAMPLE, '稿')
        with self.assertRaisesRegex(Unsupported, '排印规则重复'):
            service.format(view)
        self.assertIn('乙', view.completions_at(EXAMPLE.rindex('乙')))

    def test_missing_or_invalid_layout_does_not_hide_independent_answers(self):
        tokens = read_document(EXAMPLE, '稿').layout
        offset = EXAMPLE.rindex('return 甲') + len('return ')
        for bad in (None, tokens[1:], (tokens[0], *tokens),
                    (*tokens[:-1], replace(tokens[-1], span=Span('稿', len(EXAMPLE), len(EXAMPLE) + 1)))):
            def read(text, source, marks=bad):
                return replace(read_document(text, source), layout=marks)

            service = Service('incomplete', read, analyze)
            view = service.inspect(EXAMPLE, '稿')
            with self.assertRaises(Unsupported):
                service.format(view)
            self.assertEqual(view.definition_at(offset).start, EXAMPLE.index('恢复(') + len('恢复('))
            self.assertIn('乙', view.completions_at(offset))
