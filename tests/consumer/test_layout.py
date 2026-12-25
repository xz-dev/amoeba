"""An external reader supplies positions and roles, not a formatter or a filesystem."""

import unittest

from amoeba_sdk import LayoutToken, Program, Span, Unsupported, format_source


class LayoutRules(unittest.TestCase):
    def test_independent_spelling_and_reserved_text(self):
        def read(text, source):
            symbols = [i for i, c in enumerate(text) if not c.isspace()]
            roles = ('open', 'operator', 'protected', 'close')
            marks = tuple(LayoutToken(Span(source, i, i + 1), role, 'x' if role == 'operator' else '')
                          for i, role in zip(symbols, roles, strict=True))
            return Program(()), marks, ()

        self.assertEqual(format_source('[\nx x\n]', 'mine', read, {'x': '或'}), '[\n\t或 x\n]')

    def test_implicit_blocks_do_not_own_whitespace_or_text(self):
        def read(text, source):
            start = text.index('b')
            marks = (LayoutToken(Span(source, 0, 1), 'protected'), LayoutToken(Span(source, 1, 1), 'push'),
                     LayoutToken(Span(source, start, start + 1), 'protected'),
                     LayoutToken(Span(source, start + 1, start + 1), 'pop'))
            return Program(()), marks, ()

        self.assertEqual(format_source('a\n b', 'm', read, {}, indent='  '), 'a\n  b')
        for role, start, end in [('pop', 0, 0), ('push', 0, 1), ('push', 1, 1)]:
            bad = (LayoutToken(Span('m', start, end), role),)
            with self.assertRaises(Unsupported):
                format_source(' ', 'm', lambda *_, bad=bad: (Program(()), bad, ()), {})

    def test_missing_coverage_invalid_ranges_and_changed_structure_stop_before_write(self):
        for marks in ([], [(0, 1)], [(0, 3)], [(0, 2), (1, 2)], [(0, 0), (0, 2)]):
            def read(text, source, marks=marks):
                return Program(()), tuple(LayoutToken(Span(source, a, b), 'protected') for a, b in marks), ()
            with self.assertRaises(Unsupported):
                format_source('ab', 'mine', read, {})

        def changed(text, source):
            return Program((), root=text), (LayoutToken(Span(source, 0, 1), 'operator', 'x'),), ()

        with self.assertRaises(Unsupported):
            format_source('x', 'mine', changed, {'x': '或'})
