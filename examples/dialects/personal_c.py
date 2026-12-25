import re

from amoeba_sdk import (
    Call,
    Field,
    Function,
    If,
    LayoutToken,
    Name,
    Program,
    Return,
    Span,
    Unsupported,
)
from amoeba_sdk.translation import Comment, Document

_RESERVED = {
    'Result', 'convert', 'auto', 'break', 'case', 'char', 'const', 'continue',
    'default', 'do', 'double', 'else', 'enum', 'extern', 'float', 'for', 'goto',
    'if', 'inline', 'int', 'long', 'register', 'restrict', 'return', 'short',
    'signed', 'sizeof', 'static', 'struct', 'switch', 'typedef', 'union',
    'unsigned', 'void', 'volatile', 'while', 'alignas', 'alignof', 'bool',
    'constexpr', 'false', 'nullptr', 'static_assert', 'thread_local', 'true',
    'typeof', 'typeof_unqual',
    # Object-like macros in the example's C17 <stdio.h> environment.
    'NULL', 'BUFSIZ', 'EOF', 'FILENAME_MAX', 'FOPEN_MAX', 'L_tmpnam', 'TMP_MAX',
    'SEEK_CUR', 'SEEK_END', 'SEEK_SET', 'stdin', 'stdout', 'stderr',
}
_HOST_GLOBALS = {
    'main', 'Kind', 'ok', 'raw', 'mapped', 'calls',
    'FILE', 'fpos_t', 'size_t', 'remove', 'rename', 'tmpfile', 'tmpnam', 'fclose', 'fflush',
    'fopen', 'freopen', 'setbuf', 'setvbuf', 'fprintf', 'fscanf', 'printf', 'scanf', 'snprintf',
    'sprintf', 'sscanf', 'vfprintf', 'vfscanf', 'vprintf', 'vscanf', 'vsnprintf', 'vsprintf',
    'vsscanf', 'fgetc', 'fgets', 'fputc', 'fputs', 'getc', 'getchar', 'putc', 'putchar', 'puts',
    'ungetc', 'fread', 'fwrite', 'fgetpos', 'fseek', 'fsetpos', 'ftell', 'rewind', 'clearerr',
    'feof', 'ferror', 'perror',
}
_ID = r'[A-Za-z_\u4e00-\u9fff][A-Za-z_0-9\u4e00-\u9fff]*'
_SPACE = r'(?:[ \t]|\r\n|\n)'
_PARAM = rf'Result{_SPACE}+({_ID})'
_HEADER = re.compile(rf'{_PARAM}{_SPACE}*\({_SPACE}*({_PARAM}(?:{_SPACE}*,{_SPACE}*{_PARAM})*){_SPACE}*\){_SPACE}*\{{')
_TEST = re.compile(rf'if{_SPACE}*\({_SPACE}*({_ID}){_SPACE}*\.{_SPACE}*failed{_SPACE}*\){_SPACE}*\{{')
_RETURN = re.compile(rf'return{_SPACE}+(?:({_ID})|(convert){_SPACE}*\({_SPACE}*({_ID}){_SPACE}*\)){_SPACE}*;')
_SHORT = re.compile(rf'({_ID}){_SPACE}*\?{_SPACE}*;')
_TRIVIA = re.compile(rf'{_SPACE}+|//([^\r\n]*)')
_VISIBLE = re.compile(r'\S+')


def _mode(mode, span):
    if mode not in ('plain', 'same', 'convert'):
        raise Unsupported(span, '未知 C 方言')


def _identifier(name, span, *, global_name=False):
    if (not isinstance(name, str) or not re.fullmatch(_ID, name) or name in _RESERVED
            or re.match(r'_(?:_|[A-Z])', name) or global_name and (name.startswith('_') or name in _HOST_GLOBALS)):
        raise Unsupported(span, '非法标识符或与 C 宿主的保留名冲突')


def _comment(span, body):
    if (not isinstance(body, str) or re.search(r'[\r\n\0]', body)
            or body.rstrip().endswith(('\\', '??/'))):
        raise Unsupported(span, '注释含非法字符或续行')


def read_personal(text: str, source: str, *, factory) -> Document:
    return read(text, source, mode='same', factory=factory)


def read(text: str, source: str, *, mode='plain', factory=None) -> Document:
    if factory is None:
        raise TypeError('必须传入 factory=amoeba_frontend.parse')
    whole = Span(source, 0, len(text))
    _mode(mode, whole)
    layout = []
    parts, pending, comments = [], [], []
    starts, ends, semicolons = {}, {}, {}
    offset = 0

    # Only adapt local spellings. The factory owns all block and statement grouping.
    def put(token, start, end):
        nonlocal offset
        starts[offset] = start
        parts.append(token)
        offset += len(token)
        ends[offset] = end
        offset += 1

    pos = 0
    while pos < len(text):
        if m := _TRIVIA.match(text, pos):
            if m[1] is not None:
                span = Span(source, *m.span())
                if text[text.rfind('\n', 0, pos) + 1:pos].strip(' \t'):
                    raise Unsupported(span, '不支持行尾注释')
                _comment(span, m[1])
                layout.append(LayoutToken(span, 'protected'))
                pending.append((span, m[1]))
            pos = m.end()
            continue
        comments.extend((span, body, pos) for span, body in pending)
        pending.clear()
        if m := _HEADER.match(text, pos):
            put('v' + m[1], pos, m.end(1))
            put('(', pos, m.start(2))
            for i, p in enumerate(re.finditer(_PARAM, m[2])):
                start = m.start(2) + p.start(1)
                if i:
                    put(',', start, start)
                put('v' + p[1], start, start + len(p[1]))
            put(')', m.end(2), m.end() - 1)
            put('{', m.end() - 1, m.end())
        elif m := _TEST.match(text, pos):
            put('if', pos, pos + 2)
            put('v' + m[1], *m.span(1))
            put('.failed', m.end(1), text.index('failed', m.end(1)) + 6)
            put('{', m.end() - 1, m.end())
        elif m := _RETURN.match(text, pos):
            put('return', pos, pos + 6)
            if m[2]:
                put('convert', *m.span(2))
                put('(', m.end(2), m.start(3))
                put('x=', m.start(3), m.start(3))
                put('v' + m[3], *m.span(3))
                put(')', m.end(3), text.index(')', m.end(3)) + 1)
            else:
                put('v' + m[1], *m.span(1))
            semicolons[pos] = m.end()
        elif mode != 'plain' and (m := _SHORT.match(text, pos)):
            put('if', *m.span())
            put('v' + m[1], *m.span(1))
            put('.failed', *m.span())
            put('{', *m.span())
            put('return', *m.span())
            if mode == 'convert':
                put('convert', *m.span())
                put('(', *m.span())
                put('x=', *m.span())
            put('v' + m[1], *m.span(1))
            if mode == 'convert':
                put(')', *m.span())
            put('}', *m.span())
            semicolons[pos] = m.end()
        elif text[pos] == '}':
            layout.append(LayoutToken(Span(source, pos, pos + 1), 'close'))
            put('}', pos, pos + 1)
            pos += 1
            continue
        else:
            raise Unsupported(Span(source, pos, pos + 1), '不支持的 C 声明或语句')
        opens = m.re in (_HEADER, _TEST)
        end = m.end() - 1 if opens else m.end()
        for run in _VISIBLE.finditer(text, pos, end):
            layout.append(LayoutToken(Span(source, *run.span()), 'protected'))
        if opens:
            layout.append(LayoutToken(Span(source, end, m.end()), 'open'))
        pos = m.end()
    if pending:
        raise Unsupported(pending[0][0], '注释缺少后续节点')

    parsed, errors = factory(' '.join(parts), source)
    if errors:
        at = starts.get(errors[0].span.start, len(text))
        raise Unsupported(Span(source, at, min(at + 1, len(text))), '无法解析 C 语句分组')

    def restore(node):
        start = starts[node.span.start]
        span = Span(source, start, ends[node.span.end])
        match node:
            case Function(_, name, params, body):
                return Function(span, name[1:], tuple(map(restore, params)), tuple(map(restore, body)))
            case If(_, condition, (Return() as early,)):
                return If(span, restore(condition), (restore(early),))
            case Field(_, owner, 'failed'):
                return Field(span, restore(owner), 'failed')
            case Return(_, value):
                return Return(Span(source, start, semicolons[start]), restore(value))
            case Call(_, 'convert', (arg,)):
                return Call(span, 'convert', (restore(arg),))
            case Name(_, name):
                return Name(span, name[1:])
        raise Unsupported(span, '无法还原 C 节点')

    program = Program(tuple(map(restore, parsed.functions)))
    anchors = {n.span.start: n.span for f in program.functions for n in (f, *f.body)}
    notes = []
    for span, body, at in comments:
        if at not in anchors:
            raise Unsupported(span, '注释不在函数或顶层语句前')
        notes.append(Comment(span, body, anchors[at]))
    doc = Document(source, text, 'c', '1:' + mode, program, tuple(notes), layout=tuple(layout), indent='    ')
    emit(doc)  # Share exact subset validation with documents from other readers.
    return doc


def emit(document: Document, *, mode='plain') -> str:
    whole = Span(document.source, 0, len(document.text))
    _mode(mode, whole)
    program = document.program
    if not program.functions or program != Program(program.functions):
        raise Unsupported(whole, '只支持非空的 C 函数集合')
    lines, names = [], set()
    notes = iter(document.comments)
    note = next(notes, None)

    def before(node, indent):
        nonlocal note
        while note and note.before == node.span:
            _comment(note.span, note.body)
            lines.append(indent + '//' + note.body)
            note = next(notes, None)

    for f in program.functions:
        if (not isinstance(f, Function) or f != Function(f.span, f.name, f.params, f.body)
                or not f.params or not f.body):
            raise Unsupported(whole, '需要普通函数、形参和返回值')
        _identifier(f.name, f.span, global_name=True)
        if f.name in names:
            raise Unsupported(f.span, '重复函数名')
        names.add(f.name)
        params = set()
        for p in f.params:
            if not isinstance(p, Name):
                raise Unsupported(f.span, '需要普通形参')
            _identifier(p.name, p.span)
            if p.name in params:
                raise Unsupported(p.span, '重复形参')
            params.add(p.name)
        if lines:
            lines.append('')
        before(f, '')
        signature = ', '.join('Result ' + p.name for p in f.params)
        lines.append(f'Result {f.name}({signature}) {{')
        for stmt in f.body[:-1]:
            before(stmt, '    ')
            match stmt:
                case If(_, Field(_, Name(site, name), 'failed'), (Return(_, value),)):
                    if name not in params:
                        raise Unsupported(site, '未知形参')
                case _:
                    raise Unsupported(stmt.span, '只支持形参失败早退')
            match value:
                case Name(site, returned):
                    kind, expr = 'same', name
                case Call(_, 'convert', (Name(site, returned),), (), None):
                    kind, expr = 'convert', f'convert({name})'
                case _:
                    raise Unsupported(stmt.span, '必须返回受检形参或其转换值')
            if returned != name:
                raise Unsupported(site, '必须返回受检形参或其转换值')
            if mode == 'plain':
                lines.append(f'    if ({name}.failed) {{ return {expr}; }}')
            elif mode == kind:
                lines.append(f'    {name}?;')
            else:
                raise Unsupported(stmt.span, '失败返回语义与目标方言不符')
        last = f.body[-1]
        before(last, '    ')
        match last:
            case Return(_, Name(site, name)):
                if name not in params:
                    raise Unsupported(site, '未知形参')
                lines.append(f'    return {name};')
            case _:
                raise Unsupported(last.span, '末尾必须返回形参')
        lines.append('}')
    if note:
        raise Unsupported(note.span, '无法保留注释位置')
    newline = '\r\n' if '\r\n' in document.text else '\n'
    return newline.join(lines) + newline
