"""Local token adaptations for one interactive factory read."""

import re

from amoeba_sdk import Function, Name
from lark import Token, UnexpectedCharacters

_GAP = re.compile(r'(?:\s+|//[^\r\n]*)*')
_PREFIX = re.compile(r'[ \t]*')


class LayoutError(Exception):
    def __init__(self, start, end, message):
        super().__init__(message)
        self.start = start
        self.end = end


def _prefix(text, pos):
    start = text.rfind('\n', 0, pos) + 1
    return start, _PREFIX.match(text, start)[0]


class Derived:
    def __init__(self, parser, aliases, indent, infix=()):
        if not isinstance(aliases, tuple) or not isinstance(indent, bool):
            raise TypeError('Expected a tuple of aliases and a boolean indent')
        if not isinstance(infix, tuple):
            raise TypeError('Expected a tuple of infix operators')
        for entry in infix:
            if not isinstance(entry, tuple) or len(entry) != 3:
                raise ValueError('Expected a symbol, grouping operator and function')
            _, group, fn = entry
            if group != '+':
                raise ValueError('Expected + grouping')
            if not (isinstance(fn, Function) and fn.name and len(fn.params) == 2
                    and all(isinstance(p, Name) and p.name for p in fn.params)
                    and fn.params[0].name != fn.params[1].name):
                raise ValueError('Expected a named binary function with distinct parameter names')
        self.indent = indent
        self.operators = {}
        for pair in aliases + tuple(entry[:2] for entry in infix):
            if not (isinstance(pair, tuple) and len(pair) == 2
                    and all(isinstance(s, str) and len(s) == 1 for s in pair)):
                raise ValueError('Expected a pair of single characters')
            symbol, target = pair
            if (not symbol.isprintable() or re.match(r'[\w\s]', symbol)
                    or symbol in '"/{}()[],:.=|&∪∩∨∧>≥+-¬!' or symbol in self.operators):
                raise ValueError(f'Invalid or conflicting alias: {symbol!r}')
            if target not in '∪∩∨∧>≥+-¬!':
                raise ValueError(f'Expected a single factory operator: {target!r}')
            self.operators[symbol] = next(parser.lex(target))
        self.infix = {symbol: fn for symbol, _, fn in infix}

    def continues(self, text, pos, targets):
        pos = _GAP.match(text, pos).end()
        operator = self.operators.get(text[pos:pos + 1])
        return operator is not None and operator in targets

    def _tokens(self, reader):
        thread = reader.lexer_thread
        while True:
            try:
                yield from thread.lex(reader.parser_state)
                return
            except UnexpectedCharacters as exc:
                # Only intervene where the factory lexer found no token at all.
                operator = self.operators.get(exc.char)
                if operator is None:
                    raise
                pos = exc.pos_in_stream
                thread.state.line_ctr.feed(exc.char)
                token = Token(operator.type, str(operator), pos, end_pos=pos + 1)
            yield token

    def tokens(self, reader, text):
        tokens = self._tokens(reader)
        if not self.indent:
            yield from tokens
            return
        blocks = []
        depth = 0
        for token in tokens:
            end = token.end_pos
            if token in ('{', '[', '('):
                depth += 1
            elif token in ('}', ']', ')'):
                depth -= 1
            if token != ':' and not blocks:
                yield token
                continue

            # Inspect trivia, not the next token: it can belong to a different reader.
            pos = _GAP.match(text, end).end()
            eof = pos == len(text)
            newline = '\n' in text[end:pos]
            if token == ':' and (newline or eof):
                accepted = reader.accepts()
                # A record can start with a name instead; a class header only admits '{'.
                if 'LBRACE' in accepted and 'NAME' not in accepted and accepted != {'LBRACE'}:
                    header, parent = _prefix(text, token.start_pos)
                    line, prefix = _prefix(text, pos)
                    if eof or text[pos] == '}' or prefix == parent or not prefix.startswith(parent):
                        raise LayoutError(line if not eof else pos, pos,
                                          f'Expected indentation under prefix [{header}, {header + len(parent)})')
                    blocks.append((depth, line, prefix, parent))
                    yield token.update(type='LBRACE', value='{')
                    continue
            yield token
            closing = not eof and text[pos] == '}'
            if not newline and not eof and not closing:
                continue
            line, prefix = _prefix(text, pos)
            while blocks and blocks[-1][0] == depth:
                _, previous, level, parent = blocks[-1]
                if newline and not eof:
                    if prefix == level:
                        if not closing:
                            break
                    elif not level.startswith(prefix) or len(prefix) > len(parent):
                        raise LayoutError(line, pos,
                                          f'Invalid indentation relative to [{previous}, {previous + len(level)})')
                blocks.pop()
                if not eof and not closing and not blocks and prefix != parent:
                    raise LayoutError(line, pos, f'Expected previous indentation {parent!r}')
                yield Token('RBRACE', '}', end, end_pos=end)
