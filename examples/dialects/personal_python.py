import ast
import io
import keyword
import re
import tokenize
import unicodedata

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


def _check_mode(mode, span):
    if mode not in ('plain', 'same', 'convert'):
        raise Unsupported(span, '未知的 Python 方言模式')


def _check_comment(body, row, span):
    if '\n' in body or '\r' in body or '\0' in body:
        raise Unsupported(span, '注释必须是单行文本')
    # The byte reader interprets encoding cookies before the Python parser runs.
    if row <= 2 and re.search(r'coding[:=][ \t]*[-\w.]+', body, re.ASCII):
        raise Unsupported(span, '不能把编码声明当作普通注释')


def _declare(name, seen, span):
    if (not isinstance(name, str) or not name.isidentifier() or keyword.iskeyword(name)
            or not unicodedata.is_normalized('NFKC', name)
            or name in ('convert', '__debug__') or name in seen):
        raise Unsupported(span, '名称无效、保留或重复')
    seen.add(name)


def read(text: str, source: str, *, mode='plain') -> Document:
    whole = Span(source, 0, len(text))
    _check_mode(mode, whole)
    if '\r' in text.replace('\r\n', ''):
        raise Unsupported(whole, '只支持 LF 或 CRLF 换行')
    lines = text.split('\n')
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line) + 1)

    # AST 列是 UTF-8 字节数，tokenize 和 SDK 使用码点。
    def offset(row, column):
        return starts[row - 1] + len(lines[row - 1].encode()[:column].decode())

    def span(node):
        return Span(source, offset(node.lineno, node.col_offset),
                    offset(node.end_lineno, node.end_col_offset))

    def syntax_error(error):
        row = max(1, min(error.lineno or 1, len(starts)))
        start = min(len(text), starts[row - 1] + max(0, (error.offset or 1) - 1))
        return Unsupported(Span(source, start, min(start + 1, len(text))), '无效的 Python 语法')

    visible = []
    pending = []
    comments = []
    suffixes = {}
    chars = list(text)
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type in (tokenize.INDENT, tokenize.DEDENT, tokenize.NL,
                              tokenize.NEWLINE, tokenize.ENDMARKER):
                continue
            row, col = token.start
            start = starts[row - 1] + col
            site = Span(source, start, start + len(token.string))
            visible.append(site)
            if token.type == tokenize.COMMENT:
                if token.line[:col].strip():
                    raise Unsupported(site, '不支持行尾注释')
                _check_comment(token.string[1:], row, site)
                pending.append((site, token.string[1:], col))
                continue
            for location, body, indent in pending:
                if indent != col:
                    raise Unsupported(location, '注释须与后续语句对齐')
                comments.append((location, body, start))
            pending.clear()
            if token.string == '?':
                prefix = token.line[:col].lstrip(' \t')
                if mode == 'plain' or not prefix.isidentifier() or token.line[col + 1:].strip():
                    raise Unsupported(site, '问号仅用于个人模式的独立形参语句')
                chars[start] = ' '
                suffixes[start] = site
        tree = ast.parse(''.join(chars))
    except Unsupported:
        raise  # Keep the dialect's precise diagnostic; Unsupported is a ValueError.
    except SyntaxError as exc:
        raise syntax_error(exc) from exc
    except tokenize.TokenError as exc:
        # Tokenization can report EOF with column 0. The parser knows the
        # opening quote or bracket. Earlier suffixes already occupy one space.
        try:
            ast.parse(''.join(chars))
        except SyntaxError as error:
            raise syntax_error(error) from exc
        except (ValueError, RecursionError):
            pass
        raise Unsupported(whole, '无法完成 Python 分词') from exc
    except (ValueError, RecursionError) as exc:
        raise Unsupported(whole, '无效的 Python 语法') from exc
    if pending:
        raise Unsupported(pending[0][0], '注释没有后续语句')

    def guard(node, params):
        location = span(node)
        match node:
            case ast.Expr(value=ast.Name(id=p)) if location.end in suffixes:
                suffixes.pop(location.end)
                owner = value = Name(location, p)
                location = Span(source, location.start, location.end + 1)
                field_span = return_span = location
                if mode == 'convert':
                    value = Call(location, 'convert', (owner,))
            case ast.If(test=ast.Attribute(value=ast.Name(id=p) as base, attr='failed') as test,
                        body=[ast.Return(value=expr) as ret], orelse=[]):
                owner = Name(span(base), p)
                field_span, return_span = span(test), span(ret)
                match expr:
                    case ast.Name(id=q) if q == p:
                        value = Name(span(expr), p)
                    case ast.Call(func=ast.Name(id='convert'), args=[ast.Name(id=q) as arg],
                                  keywords=[]) if q == p:
                        value = Call(span(expr), 'convert', (Name(span(arg), p),))
                    case _:
                        raise Unsupported(return_span, '失败时只能返回该形参或其转换结果')
            case _:
                raise Unsupported(location, '仅支持形参失败检查')
        if p not in params:
            raise Unsupported(owner.span, '只能检查形参')
        return If(location, Field(field_span, owner, 'failed'), (Return(return_span, value),))

    functions = []
    names = set()
    anchors = {}
    for node in tree.body:
        site = span(node)
        if (not isinstance(node, ast.FunctionDef) or node.decorator_list or node.returns
                or getattr(node, 'type_params', ())):
            raise Unsupported(site, '只支持无修饰、无标注的普通函数')
        _declare(node.name, names, site)
        args = node.args
        if (not args.args or args.posonlyargs or args.kwonlyargs or args.vararg
                or args.kwarg or args.defaults or any(a.annotation for a in args.args)):
            raise Unsupported(site, '需要一个或多个无默认值、无标注的普通形参')
        params = tuple(Name(span(a), a.arg) for a in args.args)
        declared = set()
        for param in params:
            _declare(param.name, declared, param.span)
        body = [guard(item, declared) for item in node.body[:-1]]
        last = node.body[-1]
        if (not isinstance(last, ast.Return) or not isinstance(last.value, ast.Name)
                or last.value.id not in declared):
            raise Unsupported(span(last), '末句必须返回一个形参')
        body.append(Return(span(last), Name(span(last.value), last.value.id)))
        functions.append(Function(site, node.name, params, tuple(body)))
        anchors[site.start] = site
        anchors.update((item.span.start, item.span) for item in body)
    if not functions:
        raise Unsupported(whole, '至少需要一个函数')
    if suffixes:
        raise Unsupported(next(iter(suffixes.values())), '问号必须独立成句')
    attached = []
    for location, body, start in comments:
        if start not in anchors:
            raise Unsupported(location, '注释只能置于函数、检查或末句之前')
        attached.append(Comment(location, body, anchors[start]))
    return Document(source, text, 'python', 'python-2-' + mode, Program(tuple(functions)), tuple(attached),
                    _layout(visible, functions, attached), indent='    ')


def _layout(visible, functions, comments):
    # Indent a leading comment with its statement, even when tokenize places
    # the INDENT or DEDENT *after* the comment. The SDK makes all edits.
    levels = {}
    for fn in functions:
        levels[fn.span.start] = 0
        for stmt in fn.body:
            levels[stmt.span.start] = 1
            if isinstance(stmt, If) and stmt.body[0].span != stmt.span:
                levels[stmt.body[0].span.start] = 2
    for comment in comments:
        levels[comment.span.start] = levels[comment.before.start]
    marks = []
    depth = end = 0
    for site in visible:
        level = levels.get(site.start, depth)
        for _ in range(abs(level - depth)):
            marks.append(LayoutToken(Span(site.source, end, end), 'push' if level > depth else 'pop'))
        marks.append(LayoutToken(site, 'protected'))
        depth, end = level, site.end
    for _ in range(depth):
        marks.append(LayoutToken(Span(visible[-1].source, end, end), 'pop'))
    return tuple(marks)


def read_personal(text: str, source: str) -> Document:
    return read(text, source, mode='same')


def _emit_guard(item, params, mode):
    match item:
        case If(condition=Field(owner=Name(name=p), name='failed'), body=(Return(value=value),)) if p in params:
            match value:
                case Name(name=q) if q == p:
                    converted = False
                case Call(name='convert', args=(Name(name=q),), keys=(), definition=None) if q == p:
                    converted = True
                case _:
                    raise Unsupported(item.span, '检查返回值不匹配')
        case _:
            raise Unsupported(item.span, '只能输出形参失败检查')
    if mode == 'plain':
        result = f'convert({p})' if converted else p
        return [f'    if {p}.failed:', f'        return {result}']
    if converted != (mode == 'convert'):
        raise Unsupported(item.span, '个人模式与失败转换语义不一致')
    return [f'    {p}?']


def emit(document: Document, *, mode='plain') -> str:
    whole = Span(document.source, 0, len(document.text))
    _check_mode(mode, whole)
    program = document.program
    if not program.functions or program != Program(program.functions):
        raise Unsupported(whole, '只支持非空的纯函数声明列表')
    lines = []
    targets = {c.before for c in document.comments}
    seen_targets = set()
    comments = iter(document.comments)
    comment = next(comments, None)

    def before(site, indent):
        nonlocal comment
        if site in targets:
            if site in seen_targets:
                raise Unsupported(site, '注释目标不唯一')
            seen_targets.add(site)
        while comment and comment.before == site:
            _check_comment(comment.body, len(lines) + 1, comment.span)
            lines.append(indent + '#' + comment.body)
            comment = next(comments, None)

    names = set()
    for fn in program.functions:
        if (not isinstance(fn, Function) or not fn.params or not fn.body or fn.private
                or fn.param_types or fn.result_type is not None):
            raise Unsupported(whole, '函数声明无法保真输出')
        _declare(fn.name, names, fn.span)
        params = set()
        for param in fn.params:
            if not isinstance(param, Name):
                raise Unsupported(fn.span, '需要具名形参')
            _declare(param.name, params, param.span)
        if lines:
            lines.append('')
        before(fn.span, '')
        lines.append(f"def {fn.name}({', '.join(p.name for p in fn.params)}):")
        for item in fn.body[:-1]:
            before(item.span, '    ')
            lines.extend(_emit_guard(item, params, mode))
        last = fn.body[-1]
        before(last.span, '    ')
        match last:
            case Return(value=Name(name=p)) if p in params:
                lines.append(f'    return {p}')
            case _:
                raise Unsupported(last.span, '末句必须返回一个形参')
    if comment:
        raise Unsupported(comment.span, '无法按原顺序定位注释')
    newline = '\r\n' if '\r\n' in document.text else '\n'
    return newline.join(lines) + newline
