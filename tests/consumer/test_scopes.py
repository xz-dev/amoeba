import unittest
from dataclasses import replace

from amoeba_core import analyze
from amoeba_sdk import (
    Assign,
    Environment,
    For,
    Function,
    If,
    Import,
    Literal,
    Name,
    Program,
    Return,
    Span,
)


def at(start, end=None):
    return Span('main', start, start + 1 if end is None else end)


class Scopes(unittest.TestCase):
    def test_forward_names_shadowing_and_declaration_order(self):
        inner = Function(at(10, 18), 'inner', (Name(at(11), 'p'), Name(at(12), 'q')), (
            Return(at(13), Name(at(15), 'x')),
        ))
        main = Function(at(0), 'main', (Name(at(1), 'p'),), (
            Assign(at(2, 6), Name(at(2), 'x'), Name(at(4), 'p')),
            inner,
            Assign(at(18), Name(at(18), 'y'), Name(at(19), 'x')),
            Return(at(20), Name(at(22, 24), 'y')),
        ))
        later = Function(at(25), 'later', (), (Return(at(26), Literal(at(27), 1)),))
        program = Program((main, later))
        env = Environment('A')
        default = analyze(program, env)
        info = analyze(program, env, collect_scopes=True)
        self.assertEqual(default.completions_at('main', 22), ())
        self.assertEqual(replace(info, file_names=(), scope_spans=(), scope_names=()), default)
        self.assertEqual(info.diagnostics, ())
        self.assertEqual(info.completions_at('main', 4), ('inner', 'later', 'main', 'p'))
        self.assertEqual(info.completions_at('main', 15), ('inner', 'later', 'main', 'p', 'q', 'x'))
        self.assertEqual(info.completions_at('main', 19), ('inner', 'later', 'main', 'p', 'x'))
        for offset in (20, 22, 23):
            self.assertEqual(info.completions_at('main', offset), ('inner', 'later', 'main', 'p', 'x', 'y'))
        self.assertEqual(info.completions_at('main', 24), ())
        self.assertEqual(info.completions_at('main', 27), ('later', 'main'))

    def test_block_names_stop_at_exit_even_on_unresolved_use(self):
        main = Function(at(0), 'main', (Name(at(1), 'items'),), (
            For(at(2, 16), Name(at(3), 'item'), Name(at(4), 'items'), (
                If(at(5, 12), Literal(at(6), True), (
                    Assign(at(7), Name(at(7), 'temp'), Name(at(8), 'item')),
                    Return(at(9), Name(at(10), 'temp')),
                )),
                Return(at(12), Name(at(13), 'item')),
            )),
            Return(at(16), Name(at(17), 'temp')),
        ))
        info = analyze(Program((main,)), Environment('A'), collect_scopes=True)
        self.assertEqual([d.code for d in info.diagnostics], ['unresolved_name'])
        self.assertEqual(info.completions_at('main', 4), ('items', 'main'))
        self.assertEqual(info.completions_at('main', 10), ('item', 'items', 'main', 'temp'))
        self.assertEqual(info.completions_at('main', 13), ('item', 'items', 'main'))
        self.assertEqual(info.completions_at('main', 17), ('items', 'main'))

    def test_file_visibility_uses_bound_imports_only(self):
        main = Function(at(0), 'main', (), (Return(at(5), Name(at(6), 'public')),))
        public = Function(Span('lib', 0, 1), 'public', (), ())
        hidden = Function(Span('lib', 2, 3), 'hidden', (), (Return(Span('lib', 5, 7), Literal(Span('lib', 6, 7), 1)),))
        imports = (Import(at(1), 'lib', Name(at(2), 'public'), target='lib'),
                   Import(at(3), 'lib', Name(at(4), 'alias'), qualified=True, target='lib'))
        info = analyze(Program((main, public, hidden), imports), Environment('A', frozenset({'external'})),
                       collect_scopes=True)
        self.assertEqual(info.diagnostics, ())
        self.assertEqual(info.completions_at('main', 6), ('alias', 'main', 'public'))
        self.assertEqual(info.completions_at('lib', 6), ('hidden', 'public'))
        self.assertEqual(info.completions_at('missing', 6), ())
