import unittest
from dataclasses import replace

from amoeba_sdk import (
    Diagnostic,
    Effect,
    Function,
    Import,
    Literal,
    Name,
    Program,
    Requirement,
    Span,
    TypeAlias,
    TypeRef,
    Variable,
)
from amoeba_sdk.reading import Enter, Language, Leave, Selection, Syntax, read_scoped


def letters(text, source, start):
    while start < len(text) and text[start].isspace():
        start += 1
    if start == len(text):
        return None
    span = Span(source, start, start + 1)
    char = text[start]
    if char == '[':
        return Syntax(span, Enter('行'))
    if char == ']':
        return Syntax(span, Leave())
    if not char.isalpha():
        return Diagnostic(span, 'letter', '需要字母')
    return Syntax(span, char)


def lines(text, source, start):
    while start < len(text):
        line, newline, _ = text[start:].partition('\n')
        span = Span(source, start, start + len(line + newline))
        if line.startswith('#'):
            start = span.end
        elif line == 'end':
            return Syntax(span, Leave())
        elif line == 'letters:':
            return Syntax(span, Enter('字'))
        elif line.startswith('\t⊕'):
            return Syntax(span, line[2:])
        else:
            return Diagnostic(span, 'indent', '需要制表符和 ⊕')


def expand(item):
    return Program((Function(item.span, item.value, (), ()),))


class TestReading(unittest.TestCase):
    def setUp(self):
        self.base = Language('字', '1', letters, expand)
        self.other = Language('行', '2', lines, self.base.expand)

    def select(self, opening, active, prior):
        language = self.other if opening.value.name == '行' else self.base
        return Selection(language, (prior[-1].functions[0].span,))

    def test_handoff_and_restoration(self):
        text = 'a[# ]\n\t⊕甲\nletters:\nb]\t⊕乙\nend\nc ⊕d'
        calls = []

        def select(opening, active, prior):
            calls.append((active.name, [p.functions[0].name for p in prior]))
            return self.select(opening, active, prior)

        result = read_scoped(text, '文件', self.base, select)
        self.assertEqual(result.text, text)
        self.assertEqual(calls, [('字', ['a']), ('行', ['a', '甲'])])
        self.assertEqual([f.name for f in result.program.functions], list('a甲b乙c'))
        self.assertEqual(result.program.root, '文件')
        self.assertEqual(result.diagnostics, (Diagnostic(Span('文件', len(text) - 2, len(text) - 1), 'letter', '需要字母'),))
        steps = result.steps
        outer = Span('文件', 1, 2)
        inner = Span('文件', text.index('letters:'), text.index('b'))
        self.assertEqual([s.language for s in steps], list('字字行行字字行行字'))
        self.assertEqual([s.version for s in steps], list('112211221'))
        self.assertEqual([s.scopes for s in steps], [(), (), (outer,), (outer,), (outer, inner),
                                                   (outer, inner), (outer,), (outer,), ()])
        a, first = (f.span for f in result.program.functions[:2])
        self.assertEqual([s.definitions for s in steps], [(), (a,), (a,), (first,), (first,),
                                                        (first,), (a,), (a,), ()])
        self.assertEqual(text[first.start:first.end], '\t⊕甲\n')

    def test_selection_stops_before_any_more_reading(self):
        text = 'a[\t⊕甲\nend\n'
        complete = read_scoped(text, 's', self.base, self.select)
        for code in ('missing_syntax_input', 'ambiguous_syntax', 'unknown'):
            def read(raw, source, start):
                self.assertLess(start, 2)
                return letters(raw, source, start)

            error = Diagnostic(Span('s', 1, 2), code, '甲、乙')
            result = read_scoped(text, 's', replace(self.base, reader=read), lambda *_, error=error: error)
            self.assertEqual(result.diagnostics, (error,))
            self.assertEqual(result.pending, None if code == 'unknown' else Span('s', 2, len(text)))
            self.assertEqual(result.program.functions, complete.program.functions[:1])
        self.assertEqual(complete, read_scoped(text, 's', self.base, self.select))
        self.assertFalse(complete.diagnostics)

    def test_unavailable_input_during_a_fragment_preserves_the_whole_fragment(self):
        text = 'a  b'

        def read(raw, source, start):
            if start:
                return Diagnostic(Span(source, 3, 4), 'missing_syntax_input', 'b')
            return letters(raw, source, start)

        result = read_scoped(text, 's', replace(self.base, reader=read), self.select)
        self.assertEqual(result.pending, Span('s', 1, len(text)))
        self.assertEqual([f.name for f in result.program.functions], ['a'])

    def test_version_includes_even_empty_scope_selection(self):
        def version(text='a[end', source='s', base='1', selected='2', origin='rules'):
            def select(*_):
                return Selection(replace(self.other, version=selected), (Span(origin, 0, 1),))
            return read_scoped(text, source, replace(self.base, version=base), select).version

        self.assertEqual(version(), version())
        self.assertEqual(len({version(), version(text='b[end'), version(source='t'), version(base='3'),
                              version(selected='4'), version(origin='other')}), 6)

    def test_unmatched_boundaries_and_indent(self):
        for text, span, code in [('a]b', Span('s', 1, 2), 'unexpected_leave'),
                                 ('a[# ]', Span('s', 1, 2), 'missing_leave'),
                                 ('a[    ⊕', Span('s', 2, 7), 'indent')]:
            result = read_scoped(text, 's', self.base, self.select)
            self.assertEqual([(d.span, d.code) for d in result.diagnostics], [(span, code)])

    def test_bad_ranges_and_callback_errors(self):
        for item in (Syntax(Span('s', 1, 1), 'a'), Syntax(Span('s', 0, 2), 'a'),
                     Diagnostic(Span('other', 0, 1), 'bad', 'bad')):
            with self.assertRaises(ValueError):
                read_scoped('a', 's', replace(self.base, reader=lambda *_, item=item: item), self.select)

        def fail(*_):
            raise RuntimeError('from provider')

        with self.assertRaisesRegex(RuntimeError, 'from provider'):
            read_scoped('a', 's', replace(self.base, expand=fail), self.select)

    def test_merge_keeps_all_declarations(self):
        span = Span('s', 0, 1)
        name = Name(span, 'a')
        dep = Import(span, 'dep', name)
        part = Program((), (dep,), 'ignored', (Effect('e', (), span),), (Requirement(span, 'k', 'v'),),
                       (TypeAlias(span, name, TypeRef(span, 't')),), (Variable(span, 'a', Literal(span, 1)),), (dep,))
        result = read_scoped('a', 's', replace(self.base, expand=lambda _: part), self.select)
        self.assertEqual(result.program, replace(part, root='s'))
