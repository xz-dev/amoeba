"""Check witnesses against a caller-supplied snapshot, not against a reconstructed graph."""

from dataclasses import fields, is_dataclass

from .structure import Certificate, Query


def _same(expected: object, actual: object) -> bool:
    # Ordinary dataclass equality conflates boolean attributes with integer attributes.
    if type(expected) is not type(actual):
        return False
    if isinstance(expected, tuple):
        return len(expected) == len(actual) and all(_same(x, y) for x, y in zip(expected, actual))
    if is_dataclass(expected):
        return all(_same(getattr(expected, f.name), getattr(actual, f.name)) for f in fields(expected))
    return expected == actual


def _ids(values: tuple[int, ...]) -> bool:
    return type(values) is tuple and all(type(i) is int for i in values)


def verify(expected: Query, candidate: Certificate) -> bool:
    """True validates the report, including a justified unknown, not program behavior."""
    q, c = expected, candidate
    if type(q) is not Query or type(c) is not Certificate or not _same(q, c.query):
        return False
    if type(c.status) is not str or not all(_ids(ids) for ids in (q.entries, c.path, c.closed, c.order)):
        return False
    if type(c.routes) is not tuple or any(
        type(pair) is not tuple or len(pair) != 2 or type(pair[0]) is not int or not _ids(pair[1])
        for pair in c.routes
    ):
        return False
    vertices = {v.id for v in q.graph.vertices}
    edges = {e.id: e for e in q.graph.edges}
    entries, closed = set(q.entries), set(c.closed)
    if len(entries) != len(q.entries) or len(closed) != len(c.closed) or not closed <= vertices:
        return False

    cut_vertex = q.cut if q.kind == 'mandatory_vertex' else None
    cut_edge = q.cut if q.kind == 'mandatory_edge' else None

    def walk(path: tuple[int, ...], starts: set[int], end: int, avoid: bool = False) -> bool:
        current = end
        if avoid and current == cut_vertex:
            return False
        for edge_id in reversed(path):
            edge = edges.get(edge_id)
            if edge is None or edge.target != current:
                return False
            if avoid and (edge.id == cut_edge or edge.source == cut_vertex):
                return False
            current = edge.source
        return current in starts

    if q.kind == 'order':
        if entries or q.target is not None or q.cut is not None or closed or c.routes:
            return False
        if c.status == 'cycle':
            if c.order or not c.path or c.path[0] not in edges:
                return False
            start = edges[c.path[0]].source
            return walk(c.path, {start}, start)
        position = {v: i for i, v in enumerate(c.order)}
        return (
            c.status == ('incomplete' if q.gaps else 'topological') and not c.path
            and len(position) == len(c.order) and position.keys() == vertices
            and all(position[e.source] < position[e.target] for e in edges.values())
        )

    mandatory = q.kind in ('mandatory_vertex', 'mandatory_edge')
    if c.order or type(q.target) is not int or (not mandatory and q.kind not in ('path', 'impact')):
        return False
    if (mandatory and type(q.cut) is not int) or (not mandatory and q.cut is not None):
        return False
    if (
        not entries or not entries <= vertices or q.target not in vertices
        or (cut_vertex is not None and cut_vertex not in vertices)
        or (cut_edge is not None and cut_edge not in edges)
    ):
        return c.status == 'unknown' and not (c.path or closed or c.routes)

    if q.kind == 'impact':
        routes = dict(c.routes)
        return (
            c.status == ('incomplete' if q.gaps else 'impact') and not c.path
            and q.target in closed and len(routes) == len(c.routes) and routes.keys() == entries & closed
            and all(e.target not in closed or e.source in closed for e in edges.values())
            and all(walk(path, {entry}, q.target) for entry, path in c.routes)
        )
    if c.routes:
        return False
    if c.status == ('bypass' if mandatory else 'reachable'):
        return not closed and walk(c.path, entries, q.target, avoid=mandatory)
    if q.target in closed:
        return False
    if c.status == ('incomplete' if q.gaps else 'unreachable') and not c.path and entries <= closed:
        return all(e.source not in closed or e.target in closed for e in edges.values())
    return (
        mandatory and c.status == ('incomplete' if q.gaps else 'mandatory')
        and walk(c.path, entries, q.target) and cut_vertex not in closed
        and entries - {cut_vertex} <= closed
        and all(
            e.source not in closed or e.target in closed or e.target == cut_vertex or e.id == cut_edge
            for e in edges.values()
        )
    )
