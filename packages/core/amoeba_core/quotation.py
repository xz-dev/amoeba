"""Read a bound SDK program as data. KINDS indexes SDK node names, not identities."""

from collections import Counter, defaultdict
from dataclasses import dataclass, fields
from hashlib import sha256
from json import dumps

from amoeba_sdk import (
    Analysis,
    Call,
    Edge,
    Effect,
    Field,
    Function,
    Graph,
    Literal,
    Name,
    Return,
    Span,
    TypeAlias,
    TypeRef,
    Variable,
    Vertex,
)

KINDS = (
    'Program', 'Function', 'Import', 'Effect', 'Requirement', 'TypeAlias', 'Variable',
    'TypeRef', 'RecordType', 'TypeBinary', 'Assign', 'Readonly', 'Clone', 'While',
    'If', 'For', 'Return', 'Hole', 'Literal', 'StringLiteral', 'Name', 'Field',
    'Binary', 'Not', 'Call', 'Record', 'Sequence',
)


@dataclass(frozen=True)
class Quotation:
    version: str
    graph: Graph
    names: tuple[str, ...]


def _children(node):
    for field in fields(node):
        value = getattr(node, field.name)
        for index, item in enumerate(value if isinstance(value, tuple) else (value,)):
            # Record and RecordType store a key and value together.
            if isinstance(item, tuple):
                yield 'label', index, item[0]
                yield 'values', index, item[1]
            elif isinstance(getattr(item, 'span', None), Span):
                role = 'alias_name' if isinstance(node, TypeAlias) and field.name == 'name' else field.name
                yield role, index, item


def quote(info: Analysis, *, length: int) -> Quotation:
    """Use occurrence order for identity. Root 绑定缺口 flags unresolved span-only links."""
    root = info.program.root
    if not root or info.diagnostics or type(length) is not int or length < 0:
        raise ValueError('expected a main file, clean analysis and natural source length')
    version = info.environment.version
    names = {'': 0}
    sites = {id(site.call): site for site in info.calls}
    attributes = []
    edges = []
    sources = []
    identities = defaultdict(list)
    references = defaultdict(list)
    definitions = defaultdict(list)

    def edge(source, target, kind, role='', index=0):
        edges.append(Edge(len(edges), source, target, 0, (source, target), (
            ('包含', kind == '包含'), ('绑定', kind == '绑定'), ('出口', kind == '出口'),
            ('实参', role == 'args'), ('键', role in ('keys', 'label')), ('序号', index),
        )))

    pending = [(None, None, '', 0, info.program)]
    while pending:
        parent, owner, role, index, node = pending.pop()
        i = len(attributes)
        span = Span(root, 0, length) if parent is None else node.span
        main = span.source == root
        if main and span.end > length:
            raise ValueError('source range exceeds main file')
        sources.append(span)
        name = getattr(node, 'name', '')
        if isinstance(name, Name):
            name = name.name
        top = role == 'alias_name' or (parent == 0 and isinstance(node, (Function, Variable, Effect)))
        operator = getattr(node, 'operator', '')
        value = node.value if isinstance(node, Literal) else None
        natural = type(value) is int and value >= 0
        negative = type(value) is int and value < 0
        site = sites.get(id(node))
        attributes.append((
            ('主文件', main), ('顶层', top),
            ('起', span.start), ('止', span.end), ('类别', KINDS.index(type(node).__name__)),
            ('名号', names.setdefault(name, len(names))), ('运算', names.setdefault(operator, len(names))),
            ('自然数', natural), ('数值', value if natural else 0),
            ('布尔', type(value) is bool), ('真值', value is True),
            ('负数', negative), ('绝对值', abs(value) if type(value) is int else 0),
            ('动态', site is not None and site.dynamic),
            ('外部', site is not None and site.effect is not None),
        ))
        # Shorthand fields reuse the value's Name as a non-binding label.
        if role != 'label':
            identities[id(node)].append(i)
            if isinstance(node, (Name, Field, Call, TypeRef)):
                references[span].append(i)
            if isinstance(node, (Name, Function, Variable, Effect)):
                definitions[span].append(i)
        if parent is not None:
            edge(parent, i, '包含', role, index)
        if isinstance(node, Function):
            owner = i
        if isinstance(node, Return):
            edge(i, owner, '出口')
        pending.extend((i, owner, key, pos, child) for key, pos, child in reversed(list(_children(node))))

    # Object evidence survives shared synthetic ranges. Consume its span pairs only once.
    remaining = Counter(info.bindings)
    affected = set()
    unbounded = False

    def bind(refs, targets):
        nonlocal unbounded
        if len(refs) == len(targets) == 1:
            edge(refs[0], targets[0], '绑定')
        elif targets:
            affected.update(targets)
        else:
            unbounded = True

    def exact(ref, target):
        bind(identities[id(ref)], identities[id(target)])
        remaining[ref.span, target.span] -= 1

    for site in info.calls:
        target = site.target or site.effect
        if target is not None and target.span is not None:
            exact(site.call, target)
    for ref, function in info.function_uses:
        exact(ref, function)
    for use in info.variable_uses:
        exact(use.reference, use.target)
    for ref, alias in info.type_bindings:
        exact(ref, alias.name)
    for ref, target in remaining.elements():
        bind(references[ref], definitions[target])
    for i in range(len(attributes)):
        attributes[i] += (('使用处缺口', i in affected),)
    attributes[0] += (('绑定缺口', unbounded or bool(affected)), ('缺口有界', bool(affected) and not unbounded))

    # The first source and its attributes carry the root and length. Order fixes all IDs.
    projection = (version, tuple(names), [span.source for span in sources],
                  [[(key, hex(v) if type(v) is int else v) for key, v in attrs] for attrs in attributes],
                  [(e.source, e.target, e.attributes) for e in edges])
    encoded = dumps(projection, ensure_ascii=False).encode('utf-8', 'surrogatepass')
    stamp = int.from_bytes(sha256(encoded).digest(), 'big')
    vertices = tuple(Vertex(i, (i,), (('版本', stamp), *attrs)) for i, attrs in enumerate(attributes))
    return Quotation(version, Graph(vertices, tuple(edges), tuple(sources)), tuple(names))
