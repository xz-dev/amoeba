"""File identities and lexical scope through the public SDK, without a frontend."""

from dataclasses import replace
import unittest

from amoeba_core import analyze, simulate
from amoeba_sdk import Call, Environment, Function, Import, Literal, Name, Program, Return, Sequence, Span


def at(file, start=0):
    return Span(file, start, start + 1)


def constant(file, value):
    return Function(at(file), 'query', (), (Return(at(file, 1), Literal(at(file, 2), value)),))


def entry(file, name, params=()):
    return Function(at(file, 1), 'run', params, (Return(at(file, 2), Call(at(file, 3), name, ())),))


class FileScope(unittest.TestCase):
    def setUp(self):
        self.a, self.b = constant('a', 1), constant('b', 2)
        self.env = Environment('v')
        self.named = Import(at('main'), './a', Name(at('main', 4), 'query'), target='a')
        self.alias = Import(at('main'), './b', Name(at('main', 5), 'b'), True, 'b')

    def test_private_file_helpers_require_an_internal_reference(self):
        private = replace(self.a, private=True)
        lib = Program((private, entry('a', 'query')), root='a')
        info = analyze(lib, self.env)
        self.assertEqual(simulate(info, 'run', [], []).result, 1)
        self.assertEqual(simulate(info, 'query', [], []).result, 1)
        for item, ref in ((self.named, 'query'), (replace(self.alias, target='a'), 'b.query')):
            hidden = Program((private, entry('main', ref)), imports=(item,), root='main')
            blocked = analyze(hidden, self.env)
            self.assertEqual(blocked.diagnostics[0].code, 'private_name')
            self.assertFalse(blocked.uses_of(private.span))

    def test_distinct_definitions_and_call_targets(self):
        for name, target, expected in [('query', self.a, 1), ('b.query', self.b, 2)]:
            p = Program((entry('main', name), self.a, self.b), (self.named, self.alias), 'main')
            info = analyze(p, self.env)
            self.assertFalse(info.diagnostics)
            self.assertIn(at('main', 3), info.uses_of(target.span))
            self.assertEqual(simulate(info, 'run', [], []).result, expected)
            self.assertEqual(info.definition('query', source='b'), self.b)

    def test_events_preserve_their_own_keys_even_with_shared_coordinates(self):
        span = at('generated')

        def request(key):
            return Call(span, 'query', (Literal(span, 6),), (Name(span, key),))

        calls = Sequence(span, (request('月份'), request('天数')))
        fn = Function(span, 'run', (), (Return(span, calls),))
        info = analyze(Program((fn,)), Environment('v', frozenset({'query'})))
        run = simulate(info, 'run', [], 'TS')
        self.assertEqual(run.result, ['T', 'S'])
        self.assertEqual([(e.keys[0].name, e.args) for e in run.events],
                         [('月份', (6,)), ('天数', (6,))])

    def test_nested_homonym_does_not_add_effects_to_a_top_level_function(self):
        span = at('generated')
        outer = Function(span, 'f', (), (Return(span, Literal(span, 0)),))
        nested = Function(span, 'f', (), (Return(span, Call(span, 'H', ())),))
        other = Function(span, 'g', (), (nested, Return(span, Literal(span, 1))))
        info = analyze(Program((outer, other)), Environment('v', frozenset({'H'})))
        self.assertFalse(info.diagnostics)
        self.assertFalse(info.direct_effects('f'))
        self.assertIs(info.calls[0].owner, nested)

    def test_function_reference_does_not_overwrite_an_argument_at_the_same_span(self):
        span = at('generated')
        month = Name(span, '月份')
        request = Call(span, 'query', (Name(span, '月份'),), (month,))
        values = Sequence(span, (request, Name(span, 'run')))
        fn = Function(span, 'run', (month,), (Return(span, values),))
        info = analyze(Program((fn,)), Environment('v', frozenset({'query'})))
        run = simulate(info, 'run', [6], 'S')
        self.assertEqual(run.events[0].args, (6,))
        self.assertEqual(run.result, ['S', {'operation': 'run'}])

    def test_same_span_closures_do_not_exchange_captured_arguments(self):
        span = at('generated')
        month = Name(span, '月份')
        query = Call(span, 'query', (month,), (month,))
        first = Function(span, 'a', (), (Return(span, query),))
        second = Function(span, 'b', (), (Return(span, Literal(span, 0)),))
        body = (first, second, Return(span, Call(span, 'a', ())))
        fn = Function(span, 'run', (month,), body)
        info = analyze(Program((fn,)), Environment('v', frozenset({'query'})))
        run = simulate(info, 'run', [6], 'S')
        self.assertIsNone(run.error)
        self.assertEqual(run.events[0].args, (6,))

    def test_unimported_definitions_are_not_visible(self):
        p = Program((entry('main', 'query'), self.a, self.b), (self.alias,), 'main')
        info = analyze(p, self.env)
        self.assertEqual([d.code for d in info.diagnostics], ['unresolved_call'])
        with self.assertRaises(LookupError):
            info.definition('query')

    def test_shadowed_name_never_falls_back_to_an_import(self):
        for imp, name in [(self.named, 'query'), (self.alias, 'b.query')]:
            param = Name(at('main', 6), imp.name.name)
            p = Program((entry('main', name, (param,)), self.a, self.b), (imp,), 'main')
            info = analyze(p, self.env)
            # The argument may now be callable. Resolve it at invocation, never via the import.
            self.assertFalse(info.diagnostics)
            self.assertTrue(info.calls[0].dynamic)
            run = simulate(info, 'run', [0], [])
            self.assertEqual(run.error.code, 'not_callable' if name == 'query' else 'unresolved_field')
            self.assertEqual(run.events, ())
            self.assertIn(at('main', 3), info.uses_of(param.span))

    def test_import_collision_and_missing_export(self):
        p = Program((constant('main', 3), self.a), (self.named,), 'main')
        self.assertEqual(analyze(p, self.env).diagnostics[0].code, 'duplicate_definition')
        p = Program((self.b,), (self.named,), 'main')
        self.assertEqual(analyze(p, self.env).diagnostics[0].code, 'unresolved_import')
