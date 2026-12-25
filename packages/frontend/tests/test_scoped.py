import unittest
from dataclasses import replace

from amoeba_frontend.scoped import Layout, language
from amoeba_sdk import (
    Binary,
    Diagnostic,
    Literal,
    Name,
    Not,
    Program,
    Span,
    format_source,
)
from amoeba_sdk.reading import Enter, Leave, Selection, Syntax, read_scoped


class ScopedTests(unittest.TestCase):
    def setUp(self):
        self.factory = language()

    def test_header_stops_at_open_brace_and_preserves_input_position(self):
        text = ('先前§ // }\r\n syntax// {\n 数学(符="{", 引号="""", 次数=0,\n'
                '开启=true, 关闭=false, 取值=// }\n 外部) // {\n {§"')
        result = self.factory.reader(text, '原.al', 3)
        pos = text.index('外部')
        self.assertEqual(result, Syntax(
            Span('原.al', text.index('syntax'), text.rindex('{') + 1),
            Enter('数学', (('符', '{'), ('引号', '"'), ('次数', 0), ('开启', True),
                         ('关闭', False), ('取值', Name(Span('原.al', pos, pos + 2), '外部'))))))
        self.assertIs(result.value.arguments[3][1], True)

    def test_composed_and_environment_headers(self):
        text = '§ syntax 库.甲(符号="⊕"), 乙(符号="⊕",值=外部) {§'
        pos = text.index('外部')
        second = Enter('乙', (('符号', '⊕'), ('值', Name(Span('m', pos, pos + 2), '外部'))))
        self.assertEqual(self.factory.reader(text, 'm', 1), Syntax(
            Span('m', 2, len(text) - 1), Enter('库.甲', (('符号', '⊕'),), (second,))))
        for name in ('甲', '库.甲'):
            text = f'§ language {name}() {{§'
            self.assertEqual(self.factory.reader(text, 'm', 1), Syntax(
                Span('m', 2, len(text) - 1), Enter(name, environment=True)))
        for head, bad, code in [('language 甲(),乙()', ',', 'syntax_error'),
                                ('syntax 甲.乙.丙()', '.', 'syntax_error'),
                                ('syntax 甲(),乙(x=1,x=2)', 'x', 'duplicate_argument')]:
            text = '§ ' + head + ' {§'
            pos = text.rindex(bad)
            error = self.factory.reader(text, 'm', 1)
            self.assertEqual((error.span, error.code), (Span('m', pos, pos + 1), code))

    def test_empty_header_leave_and_eof(self):
        read = self.factory.reader
        text = 'syntax 数学() { // }\n }§'
        self.assertEqual(read(text, 'm', 0), Syntax(Span('m', 0, text.index('{') + 1), Enter('数学')))
        end = text.rindex('}')
        self.assertEqual(read(text, 'm', text.index('{') + 1), Syntax(Span('m', end, end + 1), Leave()))
        self.assertIsNone(read(' \n// }', 'm', 0))

    def test_bad_arguments_and_incomplete_headers(self):
        for tail, bad in [('1) {', '1'), ('x=-1) {', '-'), ('x="ab") {', '"ab'),
                          ('x="") {', '""'), ('x=调用()) {', '()'), ('x=0,x=1) {§', 'x=1'),
                          (') §', '§'), (') // {', '')]:
            with self.subTest(tail=tail):
                text = '前§ syntax 数学(' + tail
                error = self.factory.reader(text, 'm', 2)
                self.assertIsInstance(error, Diagnostic)
                pos = text.rindex(bad)
                self.assertEqual(error.span, Span('m', pos, min(pos + 1, len(text))))

    def test_contextual_keyword_and_single_declaration_expansion(self):
        for spelling, field, group in [
            ('syntax() {return "}"}', 'function', 'functions'),
            ('language() {}', 'function', 'functions'),
            ('language = 1', 'variable', 'variables'),
            ('language := 类型', 'type_alias', 'type_aliases'),
            ('syntax = 1', 'variable', 'variables'),
            ('syntax := 类型', 'type_alias', 'type_aliases'),
            ('syntax数学() {}', 'function', 'functions'),
            ('import "./库.al" as 库', 'import_', 'imports'),
            ('private effect 发出(x)', 'effect', 'effects'),
        ]:
            with self.subTest(spelling=spelling):
                text = '§ // {\n ' + spelling
                result = self.factory.reader(text, 'm', 1)
                self.assertEqual(result.span, Span('m', text.index(spelling), len(text)))
                self.assertIs(result.value.text, text)
                item = getattr(result.value, field)
                self.assertEqual(item.span, result.span)
                if field == 'effect':
                    self.assertTrue(item.private)
                expected = replace(Program(()), **{group: (item,)})
                self.assertEqual(self.factory.expand(result), expected)

    def test_language_validates_rules_at_construction(self):
        with self.assertRaises(ValueError):
            language(aliases=(('⊕', '='),))
        with self.assertRaises(TypeError):
            language(indent=1)
        for invalid in ((0, True), (False, 1), (True,), [False, True]):
            with self.assertRaises(TypeError):
                language(condition=invalid)

    def test_condition_expansion(self):
        text = 'f(){if test(){g(){while x {for y in z {if y {return y}}}}}}'
        syntax = self.factory.reader(text, 'm', 0)
        branch, = syntax.value.function.body
        expr = branch.condition
        span = expr.span
        versions = set()
        for table, expected in [((False, True), expr), ((True, False), Not(span, expr)),
                                ((False, False), Binary(span, expr, 'and', Literal(span, False))),
                                ((True, True), Binary(span, expr, 'or', Literal(span, True)))]:
            lang = language(condition=table)
            versions.add(lang.version)
            result = lang.expand(syntax).functions[0].body[0]
            self.assertEqual(result.condition, expected)
            if table == (True, False):
                loop = result.body[0].body[0]
                self.assertEqual(loop.condition, branch.body[0].body[0].condition)
                nested = loop.body[0].body[0].condition
                self.assertEqual(nested, Not(nested.span, Name(nested.span, 'y')))
        self.assertEqual(len(versions), 4)
        self.assertEqual(self.factory.expand(syntax).functions[0], syntax.value.function)
        self.assertIs(syntax.value.function.body[0].condition, expr)

    def test_read_scoped_version_tracks_rules_and_reverts(self):
        def read(operator, indent=False):
            lang = language(aliases=(('⊕', operator),), indent=indent)
            result = read_scoped('f(){return 3 ⊕ 1}', 'demo', lang, None)
            self.assertEqual(result.diagnostics, ())
            self.assertEqual(result.program.functions[0].body[0].value.operator, operator)
            return result.version

        original = read('+')
        self.assertNotEqual(original, read('-'))
        self.assertNotEqual(original, read('+', True))
        self.assertEqual(original, read('+'))

    def test_read_scoped_restores_outer_rules_with_same_base_version(self):
        outer = language(version='2', aliases=(('⊕', '+'),))
        inner = language(version='2', aliases=(('⊕', '-'),))
        self.assertNotEqual(outer.version, inner.version)
        text = 'syntax 数学(){f(){return 3 ⊕ 1}} g(){return 3 ⊕ 1}'
        result = read_scoped(text, 'demo', outer, lambda *_: Selection(inner, ()))
        self.assertEqual(result.diagnostics, ())
        self.assertEqual([f.body[0].value.operator for f in result.program.functions], ['-', '+'])
        self.assertEqual(result.steps[-1].version, outer.version)

    def test_scoped_preference_must_select_one_alias_per_operation(self):
        aliases = (('⊕', '+'), ('⊗', '+'))
        for preferred in (('⊕', '⊗'), ('⊕', '⊕'), ('⊖',)):
            with self.subTest(preferred=preferred), self.assertRaises(ValueError):
                language(aliases=aliases, preferred=preferred)

    def test_scoped_preferred_spellings_and_layout(self):
        aliases = (('⊕', '+'), ('⊖', '-'), ('⊻', '∨'), ('⊙', '¬'))
        preferred = tuple(symbol for symbol, _ in aliases)
        outer = language(aliases=aliases, preferred=preferred)
        self.assertNotEqual(outer.version, language(aliases=aliases).version)
        self.assertEqual(outer.formatter, tuple((op, symbol) for symbol, op in aliases))
        fn = self.factory.reader('加(a,b){return a+b}', 'm', 0).value.function
        spellings = {}

        def read(text, source):
            layout = Layout()
            languages = {
                '甲': language(layout=layout, aliases=aliases, preferred=preferred,
                               infix=(('⊗', '+', fn),)),
                '乙': language(layout=layout, aliases=(('⊞', '+'),), preferred=('⊞',), indent=True),
            }
            result = read_scoped(text, source, language(layout=layout),
                                 lambda item, *_: Selection(languages[item.value.name], ()))
            spellings.update(layout.spellings)
            return result.program, layout.tokens(text, source), result.diagnostics

        text = ('syntax 甲(符="+"){\nimport ./a+b as 库\nT:=A||B\n'
                'f(){return !x||y && a>=b} // + ||\nlanguage 乙(符="⊕"){\n'
                'g():\n  return 1+2\n}\nh(){return [-1-2+3⊗4,"+ ||",1⊕2]}\n}\nx=1+2')
        expected = ('syntax 甲(符="+"){\n\timport ./a+b as 库\n\tT:=A∪B\n'
                    '\tf(){return ⊙x⊻y ∧ a≥b} // + ||\n\tlanguage 乙(符="⊕"){\n'
                    '\t\tg():\n\t\t\treturn 1⊞2\n\t}\n\th(){return [-1⊖2⊕3⊗4,"+ ||",1⊕2]}\n}\nx=1+2')
        for raw in (text, expected):
            self.assertEqual(format_source(raw, 'm', read, spellings), expected)

    def test_derived_reader_is_local_and_keeps_operator_coordinates(self):
        math = language(name='数学', version='2', aliases=(('⊕', '+'),), indent=True)
        self.assertEqual((math.name, math.formatter), ('数学', None))
        other = language(name='数学', version='3', aliases=(('⊕', '+'),), indent=True)
        self.assertNotEqual(math.version, other.version)
        text = '§\n\t合计(a,b):\n\t\treturn a ⊕ b\n}§'
        syntax = math.reader(text, 'm', 1)
        function, = math.expand(syntax).functions
        expression = function.body[0].value
        self.assertEqual(expression.operator, '+')
        self.assertEqual(expression.span, Span('m', text.index('a ⊕'), text.index('\n}')))
        ordinary = '合计(a,b){return a ⊕ b}'
        error = self.factory.reader(ordinary, 'm', 0)
        self.assertIsInstance(error, Diagnostic)
        self.assertEqual(error.span.start, ordinary.index('⊕'))
