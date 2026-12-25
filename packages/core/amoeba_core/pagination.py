"""Pack a selected projection without renumbering or expanding its boundaries."""

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, fields, is_dataclass, replace

from amoeba_sdk import Edge, Graph, Vertex

from .selection import Boundary, Projection, Selection


@dataclass(frozen=True)
class _Identity:
    version: str
    relation: str
    selection: Selection
    gaps: tuple[tuple[int, str], ...]


def _identity(view: Projection) -> _Identity:
    return _Identity(view.version, view.relation, view.selection, view.gaps)


@dataclass(frozen=True)
class Page:
    graph: Graph
    boundary: tuple[Boundary, ...]
    identity: _Identity | None = None


def paginate(view: Projection, *, budget: tuple[int, int] | None = (20, 32),
             groups: Mapping[int, str] | None = None) -> tuple[Page, ...]:
    """Keep explicit groups together when possible; pack links between groups last."""
    if budget is not None and (
        not isinstance(budget, tuple) or len(budget) != 2
        or any(type(n) is not int or n < 0 for n in budget)
    ):
        raise ValueError('budget must be a pair of natural numbers or None')

    graph = view.graph
    identity = _identity(view)
    vertices = {v.id: v for v in graph.vertices}
    groups = {} if groups is None else groups

    def order(item: Vertex | Edge):
        spans = (graph.sources[i] for i in item.origins)
        return tuple((s.source, s.start, s.end) for s in spans), item.id

    # A unit is indivisible: real endpoints plus at most one relation.
    group_sizes = Counter(groups[i] for i in vertices if i in groups)
    batches = defaultdict(list)
    links = []
    covered = set()
    for edge in graph.edges:
        ends = {edge.source, edge.target}
        group = groups.get(edge.source)
        if group == groups.get(edge.target):
            batches[group].append((ends, edge))
            covered.update(ends)
        else:
            links.append((ends, edge))
            # Only multi-point groups need a home page beyond their link endpoints.
            covered.update(i for i in ends if group_sizes[groups.get(i)] < 2)
    for ref in view.boundary:
        i = ref.edge.target if ref.direction == 'in' else ref.edge.source
        batches[groups.get(i)].append(({i}, ref))
        covered.add(i)
    for i in vertices.keys() - covered:
        batches[groups.get(i)].append(({i}, None))

    def unit_order(unit):
        ends, relation = unit
        if relation is None:
            return order(vertices[next(iter(ends))]), 1
        return order(relation.edge if isinstance(relation, Boundary) else relation), 0

    pages = []
    visible, edges, boundary = set(), [], []

    def flush():
        if visible:
            points = tuple(sorted((vertices[i] for i in visible), key=order))
            # SDK validation also scans the shared source table once per page.
            pages.append(Page(Graph(points, tuple(edges), graph.sources), tuple(boundary), identity))
            visible.clear()
            edges.clear()
            boundary.clear()

    def fits(ids, extra, count):
        return budget is None or (
            len(visible) + len(ids - visible) + len(boundary) + extra <= budget[0]
            and len(edges) + len(boundary) + count <= budget[1]
        )

    for name in sorted(k for k in batches if k is not None) + [None]:
        units = batches[name]
        if name is not None and budget is not None:
            ids = {i for ends, _ in units for i in ends}
            extra = sum(isinstance(r, Boundary) for _, r in units)
            count = sum(r is not None for _, r in units)
            if len(ids) + extra <= budget[0] and count <= budget[1] and not fits(ids, extra, count):
                flush()
        units.sort(key=unit_order)
        if name is None:
            units.extend(sorted(links, key=unit_order))
        for ends, relation in units:
            extra = int(isinstance(relation, Boundary))
            count = int(relation is not None)
            if not fits(ends, extra, count):
                flush()
                if not fits(ends, extra, count):
                    raise ValueError(f'budget {budget} cannot fit {len(ends) + extra} vertices and {count} edges')
            visible.update(ends)
            if isinstance(relation, Boundary):
                boundary.append(relation)
            elif relation is not None:
                edges.append(relation)
    flush()
    return tuple(pages)


def _same(expected, actual) -> bool:
    if expected is actual:
        return True
    if type(expected) is not type(actual):
        return False
    if isinstance(expected, frozenset):
        # Selection sets contain IDs, where True must not stand in for 1.
        return all(type(i) is int for i in actual) and expected == actual
    if isinstance(expected, tuple):
        return len(expected) == len(actual) and all(_same(x, y) for x, y in zip(expected, actual))
    if is_dataclass(expected):
        return all(_same(getattr(expected, f.name), getattr(actual, f.name)) for f in fields(expected))
    return expected == actual


def reassemble(expected: Projection, pages: Iterable[Page]) -> Projection:
    """Check page contents against the trusted projection and restore its order."""
    identity = _identity(expected)
    original = expected.graph
    vertices, edges, boundary = {}, {}, {}
    # Keep shared metadata alive and check it only once per distinct object.
    identities, sources = {}, {}
    for page in pages:
        if not isinstance(page, Page) or not isinstance(page.graph, Graph) or type(page.boundary) is not tuple:
            raise ValueError('invalid page')
        graph = page.graph
        if id(page.identity) not in identities:
            if not _same(identity, page.identity):
                raise ValueError('page identity mismatch')
            identities[id(page.identity)] = page.identity
        if id(graph.sources) not in sources:
            if not _same(original.sources, graph.sources):
                raise ValueError('page sources mismatch')
            sources[id(graph.sources)] = graph.sources
        local = {v.id for v in graph.vertices}
        for v in graph.vertices:
            if not _same(vertices.setdefault(v.id, v), v):
                raise ValueError('conflicting vertex')
        for edge in graph.edges:
            if edge.id in edges:
                raise ValueError('duplicate edge')
            edges[edge.id] = edge
        for ref in page.boundary:
            if (not isinstance(ref, Boundary) or not isinstance(ref.edge, Edge)
                    or ref.direction not in ('in', 'out')):
                raise ValueError('invalid boundary')
            endpoint = ref.edge.target if ref.direction == 'in' else ref.edge.source
            if endpoint not in local or ref.edge.id in boundary:
                raise ValueError('misplaced or duplicate boundary')
            boundary[ref.edge.id] = ref

    def ordered(items, found, key):
        if len(found) != len(items) or any(not _same(item, found.get(key(item))) for item in items):
            raise ValueError('page contents do not match projection')
        return tuple(found[key(item)] for item in items)

    graph = Graph(ordered(original.vertices, vertices, lambda v: v.id),
                  ordered(original.edges, edges, lambda e: e.id), original.sources)
    return replace(expected, graph=graph, boundary=ordered(expected.boundary, boundary, lambda r: r.edge.id))
