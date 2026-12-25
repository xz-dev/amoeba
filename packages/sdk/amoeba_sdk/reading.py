"""Static fragment reading with explicitly supplied, trusted language components."""

from collections.abc import Callable
from dataclasses import asdict, dataclass, fields
from hashlib import sha256
from json import dumps

from amoeba_sdk import Diagnostic, Program, Span


@dataclass(frozen=True)
class Expansion:
    """One use of a call block, its source rule and the generated operation."""
    statement: Span
    call: Span
    block: Span
    result: Span
    rule: Span
    operation: str
    keys: tuple[str, ...]


@dataclass(frozen=True)
class Syntax:
    span: Span
    value: object
    expansions: tuple[Expansion, ...] = ()


@dataclass(frozen=True)
class Enter:
    name: str
    arguments: tuple[tuple[str, object], ...] = ()
    components: tuple['Enter', ...] = ()
    environment: bool = False


@dataclass(frozen=True)
class Leave:
    pass


@dataclass(frozen=True)
class Language:
    """Version includes the inputs used to construct this language."""
    name: str
    version: str
    reader: Callable[[str, str, int], Syntax | Diagnostic | None]
    expand: Callable[[Syntax], Program]
    formatter: object = None


@dataclass(frozen=True)
class Selection:
    language: Language
    definitions: tuple[Span, ...]


@dataclass(frozen=True)
class Step:
    """The reading context before this item; an opening cites the incoming rules."""
    syntax: Syntax
    language: str
    version: str
    scopes: tuple[Span, ...]
    definitions: tuple[Span, ...]


@dataclass(frozen=True)
class Reading:
    text: str
    program: Program
    diagnostics: tuple[Diagnostic, ...]
    pending: Span | None
    steps: tuple[Step, ...]
    version: str


def read_scoped(text: str, source: str, initial: Language,
                select: Callable[[Syntax, Language, tuple[Program, ...]], Selection | Diagnostic]) -> Reading:
    """Read one item at a time. Only the active reader interprets gaps and trailing trivia."""
    current = Selection(initial, ())
    stack: list[tuple[Span, Selection]] = []
    parts: list[Program] = []
    steps: list[Step] = []
    diagnostics: list[Diagnostic] = []
    pending = None
    history = []
    start = 0
    while start < len(text):
        active = current.language
        item = active.reader(text, source, start)
        if item is None:
            break
        span = item.span
        if (span.source != source or not start <= span.start <= span.end <= len(text)
                or (isinstance(item, Syntax) and span.start == span.end)):
            raise ValueError('invalid reader range or no progress')
        if isinstance(item, Diagnostic):
            diagnostics.append(item)
            if item.code in ('missing_syntax_input', 'ambiguous_syntax'):
                pending = Span(source, start, len(text))
            break

        start = span.end
        scopes = tuple(head for head, _ in stack)
        definitions = current.definitions
        if isinstance(item.value, Enter):
            choice = select(item, active, tuple(parts))
            if isinstance(choice, Diagnostic):
                if choice.span.source != source or choice.span.end > start:
                    raise ValueError('invalid selection diagnostic range')
                diagnostics.append(choice)
                if choice.code in ('missing_syntax_input', 'ambiguous_syntax'):
                    pending = Span(source, start, len(text))
            else:
                stack.append((span, current))
                current = choice
                definitions = choice.definitions
        elif isinstance(item.value, Leave):
            if stack:
                _, current = stack.pop()
            else:
                diagnostics.append(Diagnostic(span, 'unexpected_leave', '没有对应的语法启用头'))
        else:
            parts.append(active.expand(item))

        steps.append(Step(item, active.name, active.version, scopes, definitions))
        history.append((span.start, span.end, len(stack), current.language.name, current.language.version,
                        [(s.source, s.start, s.end) for s in definitions]))
        if item.expansions:
            history.append([asdict(expansion) for expansion in item.expansions])
        if diagnostics:
            break

    if not diagnostics:
        diagnostics.extend(Diagnostic(head, 'missing_leave', '语法作用域未结束') for head, _ in stack)
    program = Program(root=source, **{
        field.name: tuple(value for part in parts for value in getattr(part, field.name))
        for field in fields(Program) if field.name != 'root'
    })
    errors = [(d.span.start, d.span.end, d.code, d.message) for d in diagnostics]
    inputs = (source, text, initial.name, initial.version, history, errors)
    version = sha256(dumps(inputs).encode()).hexdigest()
    return Reading(text, program, tuple(diagnostics), pending, tuple(steps), version)
