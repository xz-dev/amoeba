"""Recover ordinary source from a trusted, block-only reading."""

import re
from dataclasses import replace

from amoeba_sdk import same_structure
from amoeba_sdk.reading import Enter, Leave, Reading

from . import _QUOTED, Fragment, parse
from .scoped import _TRIVIA, _pairs

_HEADER_PART = re.compile(_QUOTED + r'|//[^\r\n]*|[\r\n]+')


def as_functions(reading: Reading) -> str:
    """Remove scope delimiters and move each block to a local function at its use."""
    if reading.diagnostics or reading.pending is not None:
        raise ValueError('读法不完整')
    text = reading.text
    edits = []
    found = False
    for step in reading.steps:
        syntax = step.syntax
        span = syntax.span
        if isinstance(syntax.value, (Enter, Leave)):
            if syntax.expansions:
                raise ValueError('启用头或闭合处不能展开块')
            comments = ''.join(m[0] for m in _HEADER_PART.finditer(text, span.start, span.end)
                               if not m[0].startswith('"'))
            edits.append((span.start, span.end, ' ' + comments))
            continue
        item = syntax.value
        if not isinstance(item, Fragment) or item.text != text:
            raise ValueError('展开原文不一致')
        for use, entry in _pairs(syntax):
            found = True
            start = entry.statement.start
            line = max(text.rfind('\n', 0, start), text.rfind('\r', 0, start)) + 1
            indent = re.match(r'[ \t]*', text[line:start])[0]
            block = entry.block
            # Expression spans may omit surrounding parentheses.
            after = use.body[-1].span.end if use.body else block.start + 1
            result = _TRIVIA.match(text, after, block.end).end()
            prefix = ' ' if use.body and result == after else ''
            body = text[block.start:result] + prefix + 'return ' + text[result:block.end]
            edits.append((start, start, f'{entry.operation}() {body}\n{indent}'))
            call = use.statement.value
            for key, target in zip(call.keys, entry.keys[:-1], strict=True):
                edits.append((key.span.start, key.span.end, target))
            last = (', ' if call.keys else '') + f'{entry.keys[-1]}={entry.operation}'
            edits.append((entry.call.end - 1, entry.call.end - 1, last))
            edits.append((block.start, block.end, ''))
    if not found:
        raise ValueError('没有块展开映射')
    parts = []
    pos = 0
    for start, end, replacement in sorted(edits):
        if not pos <= start <= end <= len(text):
            raise ValueError('展开位置冲突或越界')
        parts.extend((text[pos:start], replacement))
        pos = end
    output = ''.join((*parts, text[pos:]))
    # parse() sees only the entry text, not the host's resolved import closure.
    bound = reading.program
    program, errors = parse(output, bound.root)

    def local(items):
        return tuple(item for item in items if item.span.source == bound.root)

    expected = replace(bound, root=None, functions=local(bound.functions), effects=local(bound.effects),
                       variables=local(bound.variables), type_aliases=local(bound.type_aliases),
                       imports=tuple(replace(i, target=None) for i in local(bound.imports)))
    if errors or not same_structure(program, expected):
        raise ValueError('出厂读法与展开结构不一致')
    return output
