"""Check a single-file translation by reading it back, without running the program."""

from collections.abc import Callable
from dataclasses import dataclass, fields, is_dataclass
from hashlib import sha256
from json import dumps

from amoeba_sdk import Call, Import, LayoutToken, Program, Span, Unsupported


@dataclass(frozen=True)
class Comment:
    span: Span
    body: str  # exact content after the language's comment marker, excluding the newline
    before: Span  # the function or direct body statement it introduces


@dataclass(frozen=True)
class Document:
    source: str
    text: str
    language: str
    revision: str
    program: Program
    comments: tuple[Comment, ...] = ()
    layout: tuple[LayoutToken, ...] | None = None
    spellings: tuple[tuple[str, str], ...] = ()
    indent: str = '\t'

    @property
    def version(self) -> str:
        key = self.source, self.text, self.language, self.revision, self.spellings, self.indent
        return sha256(dumps(key).encode()).hexdigest()

    def check(self, span: Span):
        if (span.source != self.source or type(span.start) is not int or type(span.end) is not int
                or not 0 <= span.start < span.end <= len(self.text)):
            raise Unsupported(span, '位置不在本版原文内')


@dataclass(frozen=True)
class Translation:
    original: Document
    rendered: Document
    origins: tuple[tuple[Span, Span], ...]
    versions: tuple[str, str]  # pin both texts and rule sets at the time of translation

    def targets(self, span: Span) -> tuple[Span, ...]:
        return tuple(right for left, right in self.origins if left == span)

    def sources(self, span: Span) -> tuple[Span, ...]:
        return tuple(left for left, right in self.origins if right == span)


def _attachments(doc: Document):
    # Expansion can give a whole statement and its subexpressions the same span.
    # Only the ordered outer statements and declarations can introduce a comment slot.
    slots = {}
    for i, fn in enumerate(doc.program.functions):
        for j, node in enumerate((fn, *fn.body)):
            slots[node.span] = None if node.span in slots else (i, j)
    end = 0
    for comment in doc.comments:
        doc.check(comment.span)
        doc.check(comment.before)
        slot = slots.get(comment.before)
        if slot is None or comment.span.start < end or comment.span.end > comment.before.start:
            raise Unsupported(comment.span, '注释没有唯一的后续声明或语句')
        end = comment.span.end
        yield comment, slot


def _definition_lookup(doc: Document):
    # Check explicit file anchors only. The host still has to bind the program.
    definitions = {}
    for fn in doc.program.functions:
        definitions[fn.name] = None if fn.name in definitions else fn.span
    aliases = {imp.name.name for imp in doc.program.imports if imp.qualified and imp.target == doc.source}

    def lookup(name):
        head, dot, member = name.partition('.')
        if dot:
            return definitions.get(member) if head in aliases else None
        return definitions.get(name)

    return lookup


def _align(original: Document, rendered: Document):
    """Require the same ordered SDK operations. Spelling and locations may differ."""
    origin = Span(original.source, 0, len(original.text))
    links = {}
    before_def, after_def = _definition_lookup(original), _definition_lookup(rendered)
    pending = [(original.program, rendered.program, origin)]
    while pending:
        left, right, site = pending.pop()
        if type(left) is type(right):
            if isinstance(left, Span):
                original.check(left)
                rendered.check(right)
                links[left, right] = None
                continue
            if isinstance(left, tuple) and len(left) == len(right):
                pending.extend((a, b, site) for a, b in zip(reversed(left), reversed(right), strict=True))
                continue
            if (isinstance(left, Call) and left.definition is not None
                    and (before_def(left.name) != left.definition or right.definition is None
                         or after_def(right.name) != right.definition)):
                raise Unsupported(left.span, '调用没有指向两稿中对应的唯一函数定义')
            if is_dataclass(left):
                site = getattr(left, 'span', None) or site
                for field in reversed(fields(left)):
                    a, b = getattr(left, field.name), getattr(right, field.name)
                    # A relocated file may still refer to itself. Never normalize
                    # an import path, an external target, or a user string.
                    if ((isinstance(left, Program) and field.name == 'root')
                            or (isinstance(left, Import) and field.name == 'target')):
                        if (a == original.source) != (b == rendered.source):
                            raise Unsupported(site, '翻译改变了文件自引用')
                        if a == original.source:
                            continue
                    pending.append((a, b, site))
                continue
            if not isinstance(left, tuple) and left == right:
                continue
        raise Unsupported(site, '译回的操作、参数、顺序或返回值不同')
    if len(original.comments) != len(rendered.comments):
        raise Unsupported(origin, '注释数量改变，无法确定原文')
    for (before, left_slot), (after, right_slot) in zip(_attachments(original), _attachments(rendered), strict=True):
        if before.body != after.body or left_slot != right_slot:
            raise Unsupported(before.span, '注释内容或所指位置改变')
        links[before.span, after.span] = None
    return tuple(links)


def translate(original: Document, source: str, *, emit: Callable[[Document], str],
              read: Callable[[str, str], Document]) -> Translation:
    """Use only explicitly supplied components. The caller selects the target spelling."""
    text = emit(original)
    rendered = read(text, source)
    if rendered.text != text or rendered.source != source:
        raise Unsupported(Span(source, 0, len(text)), '重读结果不属于目标原文')
    return Translation(original, rendered, _align(original, rendered), (original.version, rendered.version))


def restore(current: Document, translation: Translation | None) -> str:
    """Exact recovery needs the retained source. A new translation is not the old text."""
    if (translation is None or translation.versions != (translation.original.version, current.version)
            or current != translation.rendered or translation.origins != _align(translation.original, current)):
        raise Unsupported(Span(current.source, 0, len(current.text)), '缺少同版来源，请选择原文或重新翻译')
    return translation.original.text
