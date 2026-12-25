"""Structural witnesses on a selected SDK graph, without interpreting edge conditions."""

from collections import deque
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from itertools import pairwise

from amoeba_sdk import Graph


@dataclass(frozen=True)
class Query:
    graph: Graph
    version: str
    relation: str
    selection: str
    kind: str
    entries: tuple[int, ...] = ()
    target: int | None = None
    cut: int | None = None
    assumptions: tuple[str, ...] = ()
    gaps: tuple[str, ...] = ()

    def __post_init__(self):
        labels = (self.version, self.relation, self.selection)
        if not isinstance(self.graph, Graph) or not all(isinstance(s, str) and s.strip() for s in labels):
            raise ValueError('expected an SDK Graph and nonempty version, relation and selection')
        for notes in (self.assumptions, self.gaps):
            if not isinstance(notes, tuple) or not all(isinstance(note, str) for note in notes):
                raise ValueError('assumptions and gaps must be tuples of strings')
        if self.kind not in ('path', 'mandatory_vertex', 'mandatory_edge', 'impact', 'order'):
            raise ValueError('invalid query kind')
        if self.kind == 'order':
            if self.entries or self.target is not None:
                raise ValueError('order takes neither entries nor target')
        elif self.target is None:
            raise ValueError('target required')
        mandatory = self.kind in ('mandatory_vertex', 'mandatory_edge')
        if mandatory != (self.cut is not None):
            raise ValueError('only mandatory queries require a cut')
        if not isinstance(self.entries, tuple) or any(type(v) is not int or v < 0 for v in self.entries):
            raise ValueError('entries must be a tuple of natural numbers')
        if any(type(v) is not int or v < 0 for v in (self.target, self.cut) if v is not None):
            raise ValueError('target and cut must be natural numbers when present')
        if len(set(self.entries)) != len(self.entries):
            raise ValueError('entries must be distinct')


@dataclass(frozen=True)
class Certificate:
    query: Query
    status: str
    path: tuple[int, ...] = ()
    closed: tuple[int, ...] = ()
    order: tuple[int, ...] = ()
    routes: tuple[tuple[int, tuple[int, ...]], ...] = ()


def _order(query: Query) -> Certificate:
    sorter = TopologicalSorter()
    for vertex in query.graph.vertices:
        sorter.add(vertex.id)
    edge_ids = {}
    for edge in query.graph.edges:
        sorter.add(edge.target, edge.source)
        edge_ids[edge.source, edge.target] = edge.id
    try:
        order = tuple(sorter.static_order())
    except CycleError as error:
        path = tuple(edge_ids[pair] for pair in pairwise(error.args[1]))
        return Certificate(query, 'cycle', path=path)
    return Certificate(query, 'incomplete' if query.gaps else 'topological', order=order)


def _search(graph: Graph, roots: tuple[int, ...], *, reverse: bool = False,
            vertex_cut: int | None = None, edge_cut: int | None = None):
    neighbors = {v.id: [] for v in graph.vertices}
    for edge in graph.edges:
        if edge.id == edge_cut or vertex_cut in (edge.source, edge.target):
            continue
        a, b = (edge.target, edge.source) if reverse else (edge.source, edge.target)
        neighbors[a].append((b, edge.id))
    parents = {root: None for root in roots if root != vertex_cut}
    queue = deque(parents)
    while queue:
        current = queue.popleft()
        for neighbor, edge_id in neighbors[current]:
            if neighbor not in parents:
                parents[neighbor] = (current, edge_id)
                queue.append(neighbor)
    return parents


def _trace(parents: dict[int, tuple[int, int] | None], vertex: int) -> tuple[int, ...]:
    edges = []
    while (step := parents[vertex]) is not None:
        vertex, edge_id = step
        edges.append(edge_id)
    return tuple(edges)


def prove(query: Query) -> Certificate:
    if query.kind == 'order':
        return _order(query)

    graph = query.graph
    vertices = {v.id for v in graph.vertices}
    target = query.target
    if not query.entries or target not in vertices or not vertices.issuperset(query.entries):
        return Certificate(query, 'unknown')
    vertex_cut = query.cut if query.kind == 'mandatory_vertex' else None
    edge_cut = query.cut if query.kind == 'mandatory_edge' else None
    if vertex_cut is not None and vertex_cut not in vertices:
        return Certificate(query, 'unknown')
    if edge_cut is not None and not any(e.id == edge_cut for e in graph.edges):
        return Certificate(query, 'unknown')

    if query.kind == 'impact':
        parents = _search(graph, (target,), reverse=True)
        routes = tuple((v, _trace(parents, v)) for v in query.entries if v in parents)
        return Certificate(query, 'incomplete' if query.gaps else 'impact',
                           closed=tuple(parents), routes=routes)

    parents = _search(graph, query.entries)
    if target not in parents:
        return Certificate(query, 'incomplete' if query.gaps else 'unreachable', closed=tuple(parents))
    path = _trace(parents, target)[::-1]
    if query.kind == 'path':
        return Certificate(query, 'reachable', path=path)

    remaining = _search(graph, query.entries, vertex_cut=vertex_cut, edge_cut=edge_cut)
    if target in remaining:
        return Certificate(query, 'bypass', path=_trace(remaining, target)[::-1])
    return Certificate(query, 'incomplete' if query.gaps else 'mandatory',
                       path=path, closed=tuple(remaining))
