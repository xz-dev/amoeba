"""Read one definition at a time, with absolute Unicode source offsets."""

import re
import sys
from dataclasses import dataclass, replace
from itertools import pairwise

from amoeba_sdk import (
    Assign,
    Binary,
    Call,
    Clone,
    Diagnostic,
    Effect,
    Expression,
    Field,
    For,
    Function,
    Hole,
    If,
    Import,
    LayoutToken,
    Literal,
    Name,
    Not,
    Program,
    Readonly,
    Record,
    RecordType,
    Return,
    Sequence,
    Span,
    Statement,
    StringLiteral,
    TypeAlias,
    TypeBinary,
    TypeRef,
    Variable,
    While,
)
from lark import Lark, Transformer_NonRecursive, UnexpectedInput, v_args
from lark.utils import TextSlice

from .layout_reader import Derived, LayoutError

_PARSER = Lark(r"""
    ?definition: private_definition | function | class_def | effect_def | type_alias | variable
    private_definition: PRIVATE (function | class_def | effect_def | type_alias | variable)
    %declare PRIVATE EFFECT _TRAILING
    variable: name "=" expr
    type_alias: name ":=" type_expr
    effect_def: EFFECT name "(" params ")"
    class_def: "class" name "(" params ")" "{" member* "}"
    ?member: PRIVATE member_def -> private_member
           | member_def
    ?member_def: name "=" expr -> assign
               | function
    function: NAME "(" params ")" result_annotation? block
    result_annotation: ":" type_expr
    params: (param ("," param)*)?
    param: name (":" type_expr)?
    name: NAME
    ?type_expr: type_union
    ?type_union: type_union (TYPE_OR | ASCII_OR) type_intersection -> type_binary
               | type_intersection
    ?type_intersection: type_intersection (TYPE_AND | ASCII_AND) type_atom -> type_binary
                      | type_atom
    ?type_atom: type_ref | record_type | "(" type_expr ")"
    type_ref: NAME ("." NAME)*
    record_type: "{" (type_field ("," type_field)*)? "}"
    type_field: name ":" type_expr
    block: "{" statement* "}"
    ?step: reference "=" expr -> assign
         | "readonly" name ("=" expr)? -> readonly
         | "clone" name "=" name -> clone
    trailing: _TRAILING step* expr "}"
    ?statement: step
              | reference "=" call trailing -> assign
              | "return" call trailing -> ret
              | function
              | "while" expr block -> loop
              | "for" name "in" expr block -> for_loop
              | "if" expr block -> if_statement
              | NAME -> hole
              | "return" expr -> ret

    ?expr: expr (OR | ASCII_OR) conjunction -> binary
         | conjunction
    ?conjunction: conjunction (AND | ASCII_AND) comparison -> binary
                | comparison
    ?comparison: sum (GT | GE) sum -> binary
               | sum
    ?sum: sum (PLUS | MINUS) atom -> binary
        | atom
    ?atom: ("¬" | "!") atom -> negate
         | MINUS? INT -> integer
         | BOOL -> boolean
         | STRING -> string
         | sequence
         | reference
         | postfix
    sequence: "[" (expr ("," expr)*)? "]"
    reference: NAME ("." NAME)*
    call: NAME ("." NAME)* "(" args ")"
    ?postfix: call
            | record
            | "(" expr ")"
            | postfix "." NAME -> field
    record: "{" (entry (","? entry)*)? "}"
    entry: name ("=" expr)?
    args: (_argument ("," _argument)*)?
    _argument: name "=" expr | positional
    positional: expr

    TYPE_OR: "∪"
    TYPE_AND: "∩"
    ASCII_OR: "||"
    ASCII_AND: "&&"
    OR: "∨"
    AND: "∧"
    GT: ">"
    GE: "≥" | ">="
    PLUS: "+"
    MINUS: "-"
    BOOL.2: /(?:true|false)(?!\w)/
    NAME: /[^\W\d]\w*/
    STRING: /"(?:[^"]|"")*"(?!")/
    INT: /[0-9]+/
    %ignore /\s+/
    %ignore /\/\/[^\r\n]*/
""", start='definition', parser='lalr', lexer='basic', propagate_positions=True)


def _unquote(spelling):
    return spelling[1:-1].replace('""', '"')


@v_args(meta=True)
class _Build(Transformer_NonRecursive):
    def __init__(self, source, text='', derived=None):
        super().__init__()
        self.source = source
        self.text = text
        self.infix = derived.infix if derived else {}
        self.blocks = []

    def _span(self, meta):
        return Span(self.source, meta.start_pos, meta.end_pos)

    def function(self, meta, items):
        name, params, *tail = items
        result_type = tail[0] if len(tail) == 2 else None
        body = tail[-1]
        return Function(self._span(meta), str(name), tuple(p[0] for p in params), body,
                        self._annotations(params), result_type)

    @staticmethod
    def _annotations(params):
        return tuple(t for _, t in params) if any(t is not None for _, t in params) else ()

    def result_annotation(self, meta, items):
        return items[0]

    def param(self, meta, items):
        return items[0], items[1] if len(items) == 2 else None

    def variable(self, meta, items):
        name, value = items
        return Variable(self._span(meta), name.name, value)

    def type_alias(self, meta, items):
        return TypeAlias(self._span(meta), items[0], items[1])

    def type_ref(self, meta, items):
        return TypeRef(self._span(meta), '.'.join(map(str, items)))

    def type_field(self, meta, items):
        return items[0], items[1]

    def record_type(self, meta, items):
        return RecordType(self._span(meta), tuple(items))

    def type_binary(self, meta, items):
        left, operator, right = items
        return TypeBinary(self._span(meta), left, '∩' if operator in ('∩', '&&') else '∪', right)

    def effect_def(self, meta, items):
        _, name, params = items
        return Effect(name.name, tuple(param[0] for param in params), self._span(meta))

    def class_def(self, meta, items):
        # Allocate the record before its methods capture this particular instance.
        name, params, *members = items
        annotations = self._annotations(params)
        params = tuple(param[0] for param in params)
        receiver = Name(name.span, 'this')
        fields = []
        methods = []
        private_members = set()
        for member in members:
            if isinstance(member, _PrivateMember):
                private_members.add(member.value.target.name if isinstance(member.value, Assign)
                                    else member.value.name)
                member = member.value
            if isinstance(member, Function):
                start = member.span.start
                key = Name(Span(self.source, start, start + len(member.name)), member.name)
                fields.append((key, key))
                methods.append(member)
            else:
                fields.append((member.target, member.value))
        span = self._span(meta)
        create = Assign(span, receiver, Record(span, tuple(fields), frozenset(private_members)))
        return Function(span, name.name, params, (create, *methods, Return(span, receiver)), annotations)

    def private_member(self, meta, items):
        return _PrivateMember(items[-1])

    def private_definition(self, meta, items):
        value = items[-1]
        return replace(value, span=Span(self.source, meta.start_pos, value.span.end), private=True)

    def params(self, meta, items):
        return tuple(items)

    args = block = params

    def name(self, meta, items):
        return Name(self._span(meta), str(items[0]))

    def sequence(self, meta, items):
        return Sequence(self._span(meta), tuple(items))

    def record(self, meta, items):
        return Record(self._span(meta), tuple(items))

    def entry(self, meta, items):
        return items[0], items[-1]

    def trailing(self, meta, items):
        return self._span(meta), tuple(items[:-1]), items[-1]

    def assign(self, meta, items):
        statement = Assign(self._span(meta), *items[:2])
        if len(items) == 3:
            self.blocks.append(BlockUse(statement, *items[-1]))
        return statement

    def readonly(self, meta, items):
        return Readonly(self._span(meta), *items)

    def clone(self, meta, items):
        return Clone(self._span(meta), *items)

    def loop(self, meta, items):
        return While(self._span(meta), *items)

    def for_loop(self, meta, items):
        return For(self._span(meta), *items)

    def if_statement(self, meta, items):
        return If(self._span(meta), *items)

    def hole(self, meta, items):
        return Hole(self._span(meta))

    def ret(self, meta, items):
        statement = Return(self._span(meta), items[0])
        if len(items) == 2:
            self.blocks.append(BlockUse(statement, *items[-1]))
        return statement

    def binary(self, meta, items):
        left, op, right = items
        if self.infix and (fn := self.infix.get(self.text[op.start_pos])):
            keys = tuple(Name(self._span(op), p.name) for p in fn.params)
            return Call(self._span(meta), fn.name, (left, right), keys, definition=fn.span)
        operator = {'AND': 'and', 'OR': 'or', 'GE': '>='}.get(op.type.removeprefix('ASCII_'), str(op))
        return Binary(self._span(meta), left, operator, right)

    def negate(self, meta, items):
        return Not(self._span(meta), *items)

    def integer(self, meta, items):
        return Literal(self._span(meta), int(''.join(items)))

    def string(self, meta, items):
        return StringLiteral(self._span(meta), _unquote(items[0]))

    def boolean(self, meta, items):
        return Literal(self._span(meta), items[0] == 'true')

    def reference(self, meta, items):
        first, *fields = items
        value = Name(self._span(first), str(first))
        for field in fields:
            span = Span(self.source, first.start_pos, field.end_pos)
            value = Field(span, value, str(field))
        return value

    def call(self, meta, items):
        *names, args = items
        return Call(self._span(meta), '.'.join(names), args[1::2], args[::2])

    def field(self, meta, items):
        owner, name = items
        return Field(self._span(meta), owner, str(name))


@dataclass(frozen=True)
class _PrivateMember:
    value: Assign | Function


@dataclass(frozen=True)
class BlockUse:
    statement: Assign | Return
    span: Span
    body: tuple[Statement, ...]
    result: Expression


@dataclass(frozen=True)
class Fragment:
    text: str
    function: Function | None
    next_pos: int
    diagnostics: tuple[Diagnostic, ...]
    import_: Import | None = None
    effect: Effect | None = None
    type_alias: TypeAlias | None = None
    variable: Variable | None = None
    blocks: tuple[BlockUse, ...] = ()


_TRIVIA = r'\s*(?://[^\r\n]*[\r\n]\s*)*'
_PARAMS = re.compile(_TRIVIA + r'(?:\(|:=|=)')
_TYPE_CONTINUATION = re.compile(_TRIVIA + r'(?:∪|∩|&&|\|\||\.)')
_EXPR_CONTINUATION = re.compile(_TRIVIA + r'(?:∨|∧|&&|\|\||>=|≥|>|\+|-|\.|\()')
_LINE_END = re.compile(r'[\r\n]|\Z')
_FIELD_SEPARATOR = re.compile(r'[,\r\n]')
_QUOTED = _PARSER.get_terminal('STRING').pattern.to_regexp()
_IMPORT_PATH = re.compile(rf'\s+({_QUOTED}|[^\s"]*)')
_BOUNDARIES = re.compile(r'//[^\r\n]*|' + _QUOTED + r'|[{}"]')


def _read_import(text, source, keyword, end):
    def fail(start, stop, message):
        error = Diagnostic(Span(source, start, stop), 'syntax_error', message)
        return Fragment(text, None, end, (error,))

    match = _IMPORT_PATH.match(text, keyword.end_pos, end)
    if not match or not match[1]:
        pos = match.end() if match else keyword.end_pos
        return fail(pos, min(pos + 1, end), 'Expected a file path')
    path = _unquote(match[1]) if match[1].startswith('"') else match[1]
    if (not path.startswith(('./', '../')) or path.rsplit('/', 1)[-1] in ('', '.', '..')
            or '\x00' in path):
        return fail(*match.span(1), 'Expected a relative file path starting with ./ or ../')

    qualified = keyword == 'import'
    separator = 'as' if qualified else 'import'
    tokens = _PARSER.lex(TextSlice(text, match.end(), end))
    for expected in (separator, 'name'):
        token = next(tokens, None)
        if token is None:
            return fail(end, end, f'Expected {expected}')
        if token.type != 'NAME' or (expected == separator and token != separator):
            return fail(token.start_pos, token.end_pos, f'Expected {expected}')
    name = Name(Span(source, token.start_pos, token.end_pos), str(token))
    extra = next(tokens, None)
    if extra is not None:
        return fail(extra.start_pos, extra.end_pos, 'Unexpected input after import name')
    span = Span(source, keyword.start_pos, token.end_pos)
    return Fragment(text, None, span.end, (), Import(span, path, name, qualified))


def _block_end(text, start):
    depth = 0
    for match in _BOUNDARIES.finditer(text, start):
        if match[0] == '"':
            return None  # An unterminated literal makes subsequent braces unreliable.
        if match[0] == '{':
            depth += 1
        elif match[0] == '}':
            depth -= 1
            if depth <= 0:
                return match.end()
    return None


def _class_bindings(node):
    if node.data == 'params':
        for param in node.children:
            yield param.children[0].children[0]
    elif node.data == 'function':
        yield node.children[0]
    elif node.data in ('class_def', 'assign', 'for_loop', 'clone') or (
            node.data == 'readonly' and len(node.children) == 2):
        target = node.children[0]
        if len(target.children) == 1:
            yield target.children[0]


def _syntax_diagnostic(tree, text, source):
    if tree.data == 'private_definition':
        tree = tree.children[-1]
    if tree.data == 'effect_def':
        seen = set()
        for param in tree.children[-1].children:
            name = param.children[0].children[0]
            if len(param.children) > 1:
                return Diagnostic(Span(source, name.start_pos, name.end_pos), 'syntax_error', 'Expected effect key')
            if name in seen:
                return Diagnostic(Span(source, name.start_pos, name.end_pos), 'duplicate_parameter', str(name))
            seen.add(name)
    for node in tree.iter_subtrees_topdown():
        if tree.data == 'class_def':
            for token in _class_bindings(node):
                if token == 'this':
                    span = Span(source, token.start_pos, token.end_pos)
                    return Diagnostic(span, 'reserved_receiver', 'this')
        # Only a standalone name can mark an omission, never a parameter or key.
        if node.data == 'hole' and node.children[0] not in ('omit', 'sorry'):
            span = Span(source, node.meta.start_pos, node.meta.end_pos)
            return Diagnostic(span, 'syntax_error', 'Unexpected standalone name')
        if node.data == 'positional':
            span = Span(source, node.meta.start_pos, node.meta.end_pos)
            return Diagnostic(span, 'named_argument_required', 'Use key=value for each call argument')
        if node.data == 'record_type':
            seen = set()
            for field in node.children:
                key = field.children[0].children[0]
                if key in seen:
                    return Diagnostic(Span(source, key.start_pos, key.end_pos),
                                      'duplicate_field', str(key))
                seen.add(key)
        if node.data == 'record':
            # The lexer skips newlines, so check the gap between adjacent fields.
            for left, right in pairwise(node.children):
                if not _FIELD_SEPARATOR.search(text, left.meta.end_pos, right.meta.start_pos):
                    key = right.children[0].meta
                    span = Span(source, key.start_pos, key.end_pos)
                    return Diagnostic(span, 'syntax_error', 'Expected comma or newline')
    return None


def read_fragment(text: str, source: str, start: int = 0) -> Fragment:
    """Stop at the closing brace, effect header or import name, before trailing trivia."""
    return _read_fragment(text, source, start, None)


SPELLINGS = {'intersection': '∩', 'union': '∪', 'and': '∧', 'or': '∨', 'not': '¬', 'ge': '≥'}
_COMMENTS = re.compile(r'//[^\r\n]*')


def _layout_token(reader, token, source, text, derived, local_keys):
    span = Span(source, token.start_pos, token.end_pos)
    if token in ('{', '(', '['):
        return LayoutToken(span, 'open')
    if token in ('}', ')', ']'):
        return LayoutToken(span, 'pop' if span.start == span.end else 'close')
    raw = text[span.start:span.end]
    if derived and raw in derived.infix:
        return LayoutToken(span, 'protected')
    if token in ('&&', '||', '∩', '∪', '∧', '∨'):
        # Ask the parser before feeding the operator, not the line or the filename.
        is_type = 'TYPE_AND' in reader.accepts()
        if token in ('&&', '∩', '∧'):
            key = 'intersection' if is_type else 'and'
        else:
            key = 'union' if is_type else 'or'
    elif token in ('!', '¬'):
        key = 'not'
    elif token in ('>=', '≥'):
        key = 'ge'
    elif local_keys and (token in ('+', '>') or (token == '-' and 'PLUS' in reader.accepts())):
        key = str(token)
    else:
        return LayoutToken(span, 'protected')
    if local_keys and (local := local_keys.get(SPELLINGS.get(key, key))):
        return LayoutToken(span, 'operator', local)
    if key not in SPELLINGS or raw != token:
        return LayoutToken(span, 'protected')
    return LayoutToken(span, 'operator', key)


def read_derived(text: str, source: str, start: int = 0, *,
                 aliases: tuple[tuple[str, str], ...] = (), indent: bool = False,
                 blocks: bool = False, infix: tuple[tuple[str, str, Function], ...] = (),
                 layout: list[LayoutToken] | None = None, local_keys: dict[str, str] | None = None) -> Fragment:
    """Read one definition, retaining opted-in call blocks separately for expansion."""
    if not isinstance(blocks, bool):
        raise TypeError('Expected a boolean blocks')
    derived = Derived(_PARSER, aliases, indent, infix)
    return _read_fragment(text, source, start, None, derived=derived if derived.operators or indent else None,
                          blocks=blocks, layout=layout, local_keys=local_keys)


def _read_fragment(text, source, start, declarations, headers=False, layout=None, derived=None, blocks=False,
                   local_keys=None):
    end = len(text)
    if not 0 <= start <= end:
        raise ValueError('start outside source')
    reader = _PARSER.parse_interactive(TextSlice(text, start, end))
    token = None
    import_end = None
    effect_header = alias = variable = False
    body_start = None
    prefix = 0
    try:
        tokens = derived.tokens(reader, text) if derived else reader.lexer_thread.lex(reader.parser_state)
        for index, token in enumerate(tokens):
            if (index == 0 and token in ('from', 'import')
                    and not _PARAMS.match(text, token.end_pos)):
                import_end = _LINE_END.search(text, token.end_pos).start()
                fragment = _read_import(text, source, token, import_end)
                if layout is not None and fragment.import_ is not None:
                    layout.append(LayoutToken(fragment.import_.span, 'protected'))
                return fragment
            if layout is not None:
                layout.append(_layout_token(reader, token, source, text, derived, local_keys))
            if index == 0:
                declaration_start = token.start_pos
            if token == 'private' and 'PRIVATE' in reader.accepts() and not _PARAMS.match(text, token.end_pos):
                token = token.update(type='PRIVATE')
                if index == 0:
                    prefix = 1
            if index == prefix:
                first = name = token
                if token == 'effect' and not _PARAMS.match(text, token.end_pos):
                    effect_header = True
                    token = token.update(type='EFFECT')
            elif index == prefix + 1:
                alias = token == ':='
                variable = token == '=' and first.type == 'NAME'
                if first == 'class':
                    name = token
            # A record type also opens with '{', but a type name would be legal there.
            if token == '{' and not alias and body_start is None and 'NAME' not in reader.accepts():
                body_start = token.start_pos
            if token.type == 'INT' and 0 < sys.get_int_max_str_digits() < len(token):
                span = Span(source, token.start_pos, token.end_pos)
                error = Diagnostic(span, 'integer_too_long', 'Integer exceeds host digit limit')
                return Fragment(text, None, token.end_pos if derived else _block_end(text, start) or end, (error,))
            if blocks and token == '{' and '_TRAILING' in reader.accepts():
                token = token.update(type='_TRAILING')
            reader.feed_token(token)
            if (variable and '$END' in reader.accepts() and not _EXPR_CONTINUATION.match(text, token.end_pos)
                    and not (derived and derived.continues(text, token.end_pos, '∨∧≥>+-'))):
                tree = reader.feed_eof()
                error = _syntax_diagnostic(tree, text, source)
                if error:
                    return Fragment(text, None, token.end_pos, (error,))
                value = _Build(source, text, derived).transform(tree)
                if declarations is not None:
                    declarations.setdefault(value.name, []).append(value.span.start)
                return Fragment(text, None, token.end_pos, (), variable=value)
            if alias:
                if ('$END' not in reader.accepts() or _TYPE_CONTINUATION.match(text, token.end_pos)
                        or (derived and derived.continues(text, token.end_pos, '∪∩'))):
                    continue
                tree = reader.feed_eof()
                error = _syntax_diagnostic(tree, text, source)
                if error:
                    return Fragment(text, None, token.end_pos, (error,))
                value = _Build(source).transform(tree)
                if declarations is not None:
                    declarations.setdefault(value.name.name, []).append(value.span.start)
                return Fragment(text, None, token.end_pos, (), type_alias=value)
            if effect_header and token == ')' and '$END' in reader.accepts():
                tree = reader.feed_eof()
                error = _syntax_diagnostic(tree, text, source)
                if error:
                    return Fragment(text, None, token.end_pos, (error,))
                effect = _Build(source).transform(tree)
                if declarations is not None:
                    declarations.setdefault(effect.name, []).append(effect.span.start)
                return Fragment(text, None, token.end_pos, (), effect=effect)
            if declarations is not None:
                if body_start is None:
                    continue
                declarations.setdefault(str(name), []).append(declaration_start)
                if headers:
                    reader.feed_token(token.update(type='RBRACE', value='}'))
                    tree = reader.feed_eof()
                    error = _syntax_diagnostic(tree, text, source)
                    if error:
                        return Fragment(text, None, token.end_pos, (error,))
                    fn = _Build(source).transform(tree)
                    fn = replace(fn, span=Span(source, declaration_start, body_start), body=())
                    return Fragment(text, fn, token.end_pos, ())
                stop = _block_end(text, body_start)
                if stop is None:
                    break
                return Fragment(text, None, stop, ())
            if token == '}' and '$END' in reader.accepts():
                tree = reader.feed_eof()
                error = _syntax_diagnostic(tree, text, source)
                if error is not None:
                    return Fragment(text, None, token.end_pos, (error,))
                build = _Build(source, text, derived)
                function = build.transform(tree)
                return Fragment(text, function, token.end_pos, (), blocks=tuple(build.blocks))
        if token is None:
            return Fragment(text, None, end, ())
        error = Diagnostic(Span(source, end, end), 'syntax_error', 'Incomplete definition')
        return Fragment(text, None, end, (error,))
    except LayoutError as exc:
        error = Diagnostic(Span(source, exc.start, exc.end), 'syntax_error', str(exc))
        return Fragment(text, None, exc.end, (error,))
    except UnexpectedInput as exc:
        pos = exc.pos_in_stream
        stop = exc.token.end_pos if hasattr(exc, 'token') else pos + 1
        error = Diagnostic(Span(source, pos, stop), 'syntax_error', 'Unexpected input')
        if derived and import_end is None:
            return Fragment(text, None, stop, (error,))
        next_pos = import_end if import_end is not None else _block_end(text, body_start or start) or end
        return Fragment(text, None, next_pos, (error,))


def read_header(text: str, source: str, start: int = 0) -> Fragment:
    """Read a declaration header without lexing any function-body token."""
    return _read_fragment(text, source, start, {}, headers=True)


def _read_source(text, source, declarations, layout=None):
    functions = []
    imports = []
    effects = []
    aliases = []
    variables = []
    diagnostics = []
    pos = 0
    while pos < len(text):
        fragment = _read_fragment(text, source, pos, declarations, layout=layout)
        if fragment.function is not None:
            functions.append(fragment.function)
        if fragment.import_ is not None:
            imports.append(fragment.import_)
        if fragment.effect is not None:
            effects.append(fragment.effect)
        if fragment.type_alias is not None:
            aliases.append(fragment.type_alias)
        if fragment.variable is not None:
            variables.append(fragment.variable)
        diagnostics.extend(fragment.diagnostics)
        pos = fragment.next_pos
    return tuple(functions), tuple(imports), tuple(effects), tuple(aliases), tuple(variables), tuple(diagnostics)


def index_source(text: str, source: str, *, variables: list[Variable] | None = None) -> tuple[
    dict[str, list[int]], tuple[Import, ...], tuple[Diagnostic, ...]
]:
    """Index top-level declarations for read_fragment without parsing their bodies."""
    declarations = {}
    _, imports, _, _, found_variables, diagnostics = _read_source(text, source, declarations)
    if variables is not None:
        variables.extend(found_variables)
    return declarations, imports, diagnostics


def read_layout(text: str, source: str):
    """Provide token roles from the same read that establishes syntax and boundaries."""
    code = []
    functions, imports, effects, aliases, variables, errors = _read_source(text, source, None, layout=code)
    program = Program(functions, imports, effects=effects, type_aliases=aliases, variables=variables)
    return program, _with_comments(text, source, code), errors


def _with_comments(text, source, code):
    tokens = []
    start = 0
    for token in code:
        for comment in _COMMENTS.finditer(text, start, token.span.start):
            tokens.append(LayoutToken(Span(source, *comment.span()), 'protected'))
        tokens.append(token)
        start = token.span.end
    for comment in _COMMENTS.finditer(text, start):
        tokens.append(LayoutToken(Span(source, *comment.span()), 'protected'))
    return tuple(tokens)


def read_document(text: str, source: str):
    """Read a single factory buffer without following imports or running initializers."""
    from amoeba_sdk.translation import Document

    program, tokens, errors = read_layout(text, source)
    if errors:
        return errors[0]
    return Document(source, text, 'factory', '1', program, layout=tokens, spellings=tuple(SPELLINGS.items()))


def steps(text: str, source: str) -> tuple[tuple[Span, Span], ...]:
    """Pair original heading comments with statement groups in their own block.

    Empty groups are omitted: only the last consecutive heading gets statements.
    """
    program, tokens, errors = read_layout(text, source)
    if errors:
        raise ValueError(errors)

    headings = {}
    pending = None
    for token in tokens:
        span = token.span
        if token.role == 'protected' and text.startswith('//', span.start):
            if re.match(r'//[ \t]*step[ \t]+[0-9]+(?:\s|$)', text[span.start:span.end]):
                line = max(text.rfind('\n', 0, span.start), text.rfind('\r', 0, span.start)) + 1
                if not text[line:span.start].strip():
                    pending = span
        elif pending is not None:
            headings[span.start] = pending
            pending = None

    groups = []
    blocks = list(program.functions)
    while blocks:
        block = blocks.pop()
        blocks.extend(stmt for stmt in block.body if isinstance(stmt, (Function, If, While, For)))
        # A lowered class has synthetic statements spanning the constructor itself.
        if not block.body or block.body[-1].span.end == block.span.end:
            continue
        end = None
        for statement in reversed(block.body):
            if end is None:
                end = statement.span.end
            heading = headings.get(statement.span.start)
            if heading is not None:
                groups.append((heading, Span(source, statement.span.start, end)))
                end = None
    return tuple(sorted(groups, key=lambda group: group[0].start))


def parse(text: str, source: str) -> tuple[Program, tuple[Diagnostic, ...]]:
    functions, imports, effects, aliases, variables, diagnostics = _read_source(text, source, None)
    return Program(functions, imports, effects=effects, type_aliases=aliases, variables=variables), diagnostics
