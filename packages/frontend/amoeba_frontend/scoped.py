"""Factory declarations and explicit handoffs between trusted readers."""

import re
from collections.abc import Callable
from dataclasses import fields, replace
from hashlib import sha256
from json import dumps

from amoeba_sdk import (
    Binary,
    Call,
    Diagnostic,
    For,
    Function,
    If,
    LayoutToken,
    Literal,
    Name,
    Not,
    Program,
    Return,
    Span,
    Statement,
    While,
)
from amoeba_sdk.reading import Enter, Expansion, Language, Leave, Syntax
from lark import Lark, UnexpectedInput
from lark.utils import TextSlice

from . import (
    _PARSER,
    SPELLINGS,
    BlockUse,
    Fragment,
    _layout_token,
    _with_comments,
    read_derived,
)

_BlockRule = Callable[[Call], tuple[Span, tuple[str, ...]] | Diagnostic]

_TRIVIA = re.compile(r'(?:\s+|//[^\r\n]*)*')
_NAME = re.compile(r'[^\W\d]\w*')
_HEADER = Lark(r'''
    syntax: call ("," call)* "{"
    language: call "{"
    call: path "(" (argument ("," argument)*)? ")"
    path: NAME ("." NAME)?
    argument: NAME "=" (NAME | INT | SYMBOL)
    SYMBOL: /"(?:[^"]|"")"(?!")/
    INT: /[0-9]+/
    %ignore /\s+/
    %ignore /\/\/[^\r\n]*/
''' + f'NAME: /{_NAME.pattern}/', parser='lalr', lexer='basic', start=['syntax', 'language'])


def _enter(text: str, source: str, start: int, offset: int, keyword: str, code) -> Syntax | Diagnostic:
    reader = _HEADER.parse_interactive('', start=keyword)
    if code is not None:
        code.append(LayoutToken(Span(source, start, start + len(keyword)), 'protected'))
    try:
        for token in _HEADER.lex(TextSlice(text, offset, len(text))):
            if code is not None:
                code.append(_layout_token(reader, token, source, text, None, None))
            reader.feed_token(token)
            if token.type == 'LBRACE':
                tree = reader.feed_eof()
                break
        else:
            return Diagnostic(Span(source, len(text), len(text)), 'syntax_error', '读法声明头不完整')
    except UnexpectedInput as error:
        pos = error.pos_in_stream
        return Diagnostic(Span(source, pos, pos + 1), 'syntax_error', '读法声明头有误')

    calls = []
    for node in tree.children:
        call = _call(node, source)
        if isinstance(call, Diagnostic):
            return call
        calls.append(call)
    head = replace(calls[0], components=tuple(calls[1:]), environment=keyword == 'language')
    return Syntax(Span(source, start, token.end_pos), head)


def _call(node, source: str) -> Enter | Diagnostic:
    def span(token):
        return Span(source, token.start_pos, token.end_pos)

    path, *arguments = node.children
    values = {}
    for argument in arguments:
        key, raw = argument.children
        if key in values:
            return Diagnostic(span(key), 'duplicate_argument', f'重复的读法参数：{key}')
        if raw.type == 'INT':
            try:
                value = int(raw)
            except ValueError:
                return Diagnostic(span(raw), 'syntax_error', '整数过长')
        elif raw.type == 'SYMBOL':
            value = raw[1:-1].replace('""', '"')
        elif raw in ('true', 'false'):
            value = raw == 'true'
        else:
            value = Name(span(raw), str(raw))
        values[str(key)] = value
    return Enter('.'.join(path.children), tuple(values.items()))


def _operations(item: Fragment):
    if not item.blocks:
        return
    span = item.function.span
    names = set(_NAME.findall(item.text, span.start, span.end))
    index = 0
    for use in sorted(item.blocks, key=lambda b: b.statement.span.start):
        index += 1
        while f'__块{index}' in names:
            index += 1
        yield use, f'__块{index}'


def _mapping(use: BlockUse, operation: str, choice) -> Expansion | Diagnostic:
    call = use.statement.value
    if isinstance(choice, Diagnostic):
        if (choice.span.source == call.span.source and call.span.start <= choice.span.start
                and choice.span.end <= call.span.end):
            return choice
        return replace(choice, span=call.span)
    if isinstance(choice, tuple) and len(choice) == 2:
        rule, keys = choice
        if (isinstance(rule, Span) and isinstance(keys, tuple) and len(keys) == len(call.args) + 1
                and all(isinstance(k, str) and _NAME.fullmatch(k) and next(_PARSER.lex(k)).type == 'NAME'
                        for k in keys) and len(set(keys)) == len(keys)):
            return Expansion(use.statement.span, call.span, use.span, use.result.span, rule, operation, keys)
    return Diagnostic(call.span, 'invalid_block_rule', '块规则须为每个实参和末尾块指定互异的合法参数名')


def _pairs(syntax: Syntax):
    for (use, operation), entry in zip(_operations(syntax.value), syntax.expansions, strict=True):
        if not isinstance(entry, Expansion) or _mapping(use, operation, (entry.rule, entry.keys)) != entry:
            raise ValueError('块展开映射与原文不一致')
        yield use, entry


def _lower(statement: Statement, condition: tuple[bool, bool],
           blocks: dict[int, tuple[BlockUse, Expansion]]) -> Statement:
    if not isinstance(statement, (Function, If, For, While)):
        return statement
    children = []
    for child in statement.body:
        pair = blocks.pop(id(child), None)
        if pair is None:
            children.append(_lower(child, condition, blocks))
            continue
        use, expansion = pair
        result = Return(use.result.span, use.result)
        children.append(Function(use.span, expansion.operation, (), (*use.body, result)))
        call = child.value
        args = (*call.args, Name(use.span, expansion.operation))
        keys = tuple(Name(span, key) for span, key in zip(
            (*[k.span for k in call.keys], use.span), expansion.keys, strict=True))
        children.append(replace(child, value=replace(call, keys=keys, args=args)))
    body = tuple(children)
    if not isinstance(statement, If) or condition == (False, True):
        return replace(statement, body=body)
    expr = statement.condition
    if condition == (True, False):
        test = Not(expr.span, expr)
    else:
        value = condition[0]
        test = Binary(expr.span, expr, 'or' if value else 'and', Literal(expr.span, value))
    return replace(statement, condition=test, body=body)


def _expand(syntax: Syntax, condition: tuple[bool, bool]) -> Program:
    item = syntax.value
    if not isinstance(item, Fragment):
        raise TypeError('只能展开普通声明')
    function = item.function
    blocks = {id(use.statement): (use, entry) for use, entry in _pairs(syntax)}
    if function and (blocks or condition != (False, True)):
        function = _lower(function, condition, blocks)
        if blocks:
            raise ValueError('找不到块对应的语句')
    return Program(
        (function,) if function else (),
        imports=(item.import_,) if item.import_ else (),
        effects=(item.effect,) if item.effect else (),
        type_aliases=(item.type_alias,) if item.type_alias else (),
        variables=(item.variable,) if item.variable else (),
    )


def _version_node(node):
    if isinstance(node, frozenset):
        return sorted(node)
    return type(node).__name__, {field.name: getattr(node, field.name) for field in fields(node)}


class Layout:
    """Collect roles across all active languages in one document read."""

    def __init__(self):
        self._code: list[LayoutToken] = []
        self.spellings: dict[str, str] = SPELLINGS.copy()

    def tokens(self, text: str, source: str) -> tuple[LayoutToken, ...]:
        # A colon uses the indentation of its physical line. This can differ
        # from bracket depth both after a continuation and after an inline '}'.
        # Explicit delimiters return to the depth at which they opened.
        tokens, parents = [], []
        depth = line = end = 0

        def align(target):
            nonlocal depth
            if depth != target:
                role = 'push' if target > depth else 'pop'
                tokens.extend([LayoutToken(Span(source, end, end), role)] * abs(target - depth))
                depth = target

        for token in _with_comments(text, source, self._code):
            restore = None
            if token.role in ('close', 'pop') and parents:
                parent, implicit = parents.pop()
                # A following statement inside another indentation block must
                # align with its siblings, not with a continuation of this header.
                if implicit and parents and parents[-1][1]:
                    parent = parents[-1][0] + 1
                # Several explicit scopes can open on one line before a colon.
                # Do not indent their closing brace past the implicit parent.
                if not implicit and parent > depth:
                    restore, parent = parent, depth
                align(parent + 1)
                depth -= 1
            if not end or '\n' in text[end:token.span.start]:
                line = depth
            tokens.append(token)
            end = token.span.end
            # A newline inside a protected literal starts another physical
            # line too. Its leading tabs belong to the literal, not to a gap.
            newline = text.rfind('\n', token.span.start, end)
            if newline >= 0:
                line = len(re.match(r'\t*', text[newline + 1:end])[0])
            if restore is not None:
                align(restore)
            if token.role == 'open':
                depth += 1
                implicit = text[token.span.start] == ':'
                if implicit:
                    align(line + 1)
                parents.append((depth - 1, implicit))
        return tuple(tokens)


def language(*, name: str = '出厂', version: str = '0.1.0',
             aliases: tuple[tuple[str, str], ...] = (), indent: bool = False,
             condition: tuple[bool, bool] = (False, True), blocks: _BlockRule | None = None,
             infix: tuple[tuple[str, str, Function], ...] = (),
             layout: Layout | None = None, preferred: tuple[str, ...] = ()) -> Language:
    if blocks is not None and not callable(blocks):
        raise TypeError('块规则必须可调用')
    if not isinstance(condition, tuple) or len(condition) != 2 or not all(type(v) is bool for v in condition):
        raise TypeError('条件表必须是两个布尔值组成的元组')
    read_derived('', name, aliases=aliases, indent=indent, infix=infix)
    inputs = (version, aliases, indent, condition, blocks is not None)
    if infix:
        inputs += (infix,)
    formatter = tuple(('¬' if target == '!' else target, symbol)
                      for symbol, target in aliases if symbol in preferred)
    if preferred:
        if len(formatter) != len(preferred) or len(dict(formatter)) != len(formatter):
            raise ValueError('每个运算只能选择一个已声明的别名作为首选写法')
        inputs += (preferred,)
    version = sha256(dumps(inputs, default=_version_node).encode()).hexdigest()
    code = layout._code if layout is not None else None
    local_keys = {target: f'{target}:{symbol}' for target, symbol in formatter}
    if layout is not None:
        layout.spellings.update((local_keys[target], symbol) for target, symbol in formatter)

    def reader(text: str, source: str, start: int) -> Syntax | Diagnostic | None:
        start = _TRIVIA.match(text, start).end()
        if start == len(text):
            return None
        if text[start] == '}':
            span = Span(source, start, start + 1)
            if code is not None:
                code.append(LayoutToken(span, 'close'))
            return Syntax(span, Leave())
        for keyword in ('syntax', 'language'):
            if not text.startswith(keyword, start):
                continue
            end = start + len(keyword)
            offset = _TRIVIA.match(text, end).end()
            if offset > end and _NAME.match(text, offset):
                return _enter(text, source, start, offset, keyword, code)
        item = read_derived(text, source, start, aliases=aliases, indent=indent,
                            blocks=blocks is not None, infix=infix, layout=code, local_keys=local_keys)
        if item.diagnostics:
            return item.diagnostics[0]
        expansions = []
        for use, operation in _operations(item):
            entry = _mapping(use, operation, blocks(use.statement.value))
            if isinstance(entry, Diagnostic):
                return entry
            expansions.append(entry)
        return Syntax(Span(source, start, item.next_pos), item, tuple(expansions))

    return Language(name, version, reader, lambda syntax: _expand(syntax, condition), formatter or None)
