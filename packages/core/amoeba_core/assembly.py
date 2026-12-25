"""Static result references, not execution order or architecture roles."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from amoeba_sdk import (
    Analysis,
    Assign,
    Binary,
    Call,
    Edge,
    Field,
    Function,
    Graph,
    Literal,
    Name,
    Not,
    Record,
    Return,
    Sequence,
    Span,
    Vertex,
)

# Graph 属性.类别 is the zero-based index in these append-only tables.
POINT_KINDS = ('result', 'definition', 'resource')
EDGE_KINDS = ('constructs', 'field', 'capture', 'resource')


@dataclass(frozen=True)
class Origin:
    kind: str
    name: str
    span: Span


@dataclass(frozen=True)
class Assembly:
    version: str
    graph: Graph
    vertices: tuple[Origin, ...]
    edges: tuple[Origin, ...]
    unknown: tuple[Origin, ...]


@dataclass(eq=False)
class _Record:
    creator: object
    fields: dict[str, _Reference]
    closure: bool = False
    result: Origin | None = None
    definition: Function | None = None
    private_members: frozenset[str] = frozenset()

    def has_public_field(self, name: str) -> bool:
        return not self.closure and name in self.fields and name not in self.private_members


@dataclass
class _Reference:
    origin: Origin
    value: _Record | None


class _UncertainWrite(Exception):
    """A partial environment before this boundary would report stale references."""


def assembly_graph(analysis: Analysis, entry: str, *,
                   resources: Mapping[Span, str] | None = None) -> Assembly:
    """Trace straight-line bindings reachable from the entry's final references.

    Vertex and edge IDs index the respective origin tables. Edges point from
    consumer to dependency. A result identifies a reference, not a fresh object.
    Each resources entry asserts a resource identity for a construction call
    span (all contexts); absent facts and opaque calls limit all conclusions.
    """
    root = analysis.definition(entry)
    calls = {id(site.call): site for site in analysis.calls}
    captures = {id(fn): names for fn, names in analysis.closure_bindings}
    unknown = []
    active = []
    global_writes = {id(use.reference) for use in analysis.variable_uses if use.write}

    def stop(node):
        unknown.append(Origin('boundary', type(node).__name__, node.span))
        raise _UncertainWrite

    def value(expr, scope, label):
        if isinstance(expr, Literal):
            return None
        if isinstance(expr, Name) and expr.name in scope:
            return scope[expr.name]
        if isinstance(expr, Field):
            owner = value(expr.owner, scope, label)
            if owner and owner.has_public_field(expr.name):
                return owner.fields[expr.name].value
        if isinstance(expr, Record):
            return _Record(active[-1][1], {
                key.name: _Reference(Origin('field', key.name, key.span), value(item, scope, key.name))
                for key, item in expr.fields
            }, private_members=expr.private_members)
        if isinstance(expr, Binary):
            value(expr.left, scope, label)
            if expr.operator in ('and', 'or'):
                stop(expr)
            value(expr.right, scope, label)
        elif isinstance(expr, Not):
            value(expr.operand, scope, label)
        elif isinstance(expr, Sequence):
            for item in expr.items:
                value(item, scope, label)
        elif isinstance(expr, Call):
            site = calls.get(id(expr))
            if not site or site.dynamic or site.target is None:
                for arg in expr.args:
                    value(arg, scope, expr.name)
                unknown.append(Origin('call', expr.name, expr.span))
                return None
            fn = site.target
            if any(caller is fn for caller, _ in active):
                stop(expr)
            args = {key.name: value(arg, scope, key.name)
                    for key, arg in zip(expr.keys or fn.params, expr.args, strict=True)}
            frame = object()
            result = bindings(fn, args, frame)
            # Forwarding an argument does not turn the callee into its constructor.
            if result and result.creator is frame:
                result.result = Origin('result', label, expr.span)
                result.definition = fn
            return result
        unknown.append(Origin('reference', getattr(expr, 'name', label), expr.span))
        return None

    def bindings(fn, scope, frame):
        active.append((fn, frame))
        declarations = {}
        for stmt in fn.body:
            if isinstance(stmt, Function):
                declarations[id(stmt)] = scope[stmt.name] = _Record(frame, {}, closure=True)
        result = None
        for stmt in fn.body:
            if isinstance(stmt, Function):
                if id(stmt) not in captures:
                    stop(stmt)
                for name in captures[id(stmt)]:
                    if name not in scope:
                        stop(stmt)
                    origin = Origin('capture', name, stmt.span)
                    declarations[id(stmt)].fields[name] = _Reference(origin, scope[name])
            elif isinstance(stmt, Assign):
                target = stmt.target
                if id(target) in global_writes:
                    stop(target)
                ref = value(stmt.value, scope, target.name)
                if isinstance(target, Name):
                    scope[target.name] = ref
                else:
                    owner = value(target.owner, scope, target.name)
                    if owner is None or not owner.has_public_field(target.name):
                        stop(target)
                    owner.fields[target.name] = _Reference(Origin('field', target.name, target.span), ref)
            elif isinstance(stmt, Return):
                result = value(stmt.value, scope, fn.name)
                break
            else:
                stop(stmt)
        active.pop()
        return result

    scope = {}
    try:
        if analysis.diagnostics:
            stop(root)
        returned = bindings(root, scope, object())
        roots = [*scope.values(), returned]
    except _UncertainWrite:
        roots = []

    vertices, nodes, edges, links, sources = [], [], [], [], []
    definitions, identities, results = {}, {}, {}

    def vertex(info):
        index = len(vertices)
        nodes.append(Vertex(index, (len(sources),), (('类别', POINT_KINDS.index(info.kind)),)))
        vertices.append(info)
        sources.append(info.span)
        return index

    def link(source, target, info):
        attributes = (('类别', EDGE_KINDS.index(info.kind)),)
        links.append(Edge(len(edges), source, target, 0, (len(sources),), attributes))
        edges.append(info)
        sources.append(info.span)

    def visit(record, consumer=None, via=None, path=frozenset()):
        if record is None:
            return
        if record in path:
            unknown.append(Origin('cycle', via.name, via.span))
            return
        if record.result:
            if record in results:
                if consumer is not None:
                    link(consumer, results[record], via)
                return
            info = record.result
            current = results[record] = vertex(info)
            if consumer is not None:
                link(consumer, current, via)
            consumer = current
            fn = record.definition
            if id(fn) not in definitions:
                definitions[id(fn)] = vertex(Origin('definition', fn.name, fn.span))
            link(current, definitions[id(fn)], Origin('constructs', fn.name, info.span))
            unknown.append(Origin('identity', info.name, info.span))
            if resources is not None and info.span in resources:
                key = resources[info.span]
                resource = Origin('resource', key, info.span)
                if key not in identities:
                    identities[key] = vertex(resource)
                link(current, identities[key], resource)
            else:
                unknown.append(Origin('resource', info.name, info.span))
        for ref in record.fields.values():
            visit(ref.value, consumer, ref.origin, path | {record})

    for record in roots:
        visit(record)
    graph = Graph(tuple(nodes), tuple(links), tuple(sources))
    return Assembly(analysis.environment.version, graph, tuple(vertices), tuple(edges), tuple(unknown))
