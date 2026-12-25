"""Read-only structural views of supplied graphs, not proofs about other scopes or feasible paths."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace

from amoeba_sdk import Edge, Graph, Span

from .flow import ProgramFlow


@dataclass(frozen=True)
class Boundary:
    direction: str  # relative to the visible endpoint
    edge: Edge
    other: int


@dataclass(frozen=True)
class Selection:
    vertices: frozenset[int] | None
    edges: frozenset[int] | None
    root: int | None
    depth: int | None
    path: tuple[int, int] | None
    edge_types: frozenset[int] | None
    black_boxes: frozenset[int]
    entry: int | None = None
    module: str | None = None
    call: int | None = None
    step: Span | None = None


@dataclass(frozen=True)
class Projection:
    version: str
    relation: str
    graph: Graph
    boundary: tuple[Boundary, ...]
    selection: Selection
    gaps: tuple[tuple[int, str], ...]


def _check(value, domain=None):
    if type(value) is not int or value < 0 or domain is not None and value not in domain:
        raise ValueError(f'invalid or unknown number: {value!r}')
    return value


def _ids(values, domain=None):
    return frozenset(_check(i, domain) for i in values)


def _eligible(graph, chosen, kinds):
    for edge in graph.edges:
        if chosen is not None and edge.id not in chosen:
            continue
        if kinds is not None:
            kind = dict(edge.attributes).get('类别')
            if type(kind) is not int or kind not in kinds:
                continue
        yield edge


def _reach(start, domain, adjacent, depth=None):
    frontier = {start} & domain
    seen = set(frontier)
    while frontier and depth != 0:
        frontier = {v for u in frontier for v in adjacent[u] if v in domain} - seen
        seen.update(frontier)
        if depth is not None:
            depth -= 1
    return seen


def project(graph: Graph, *, version: str, relation: str, vertices: Iterable[int] | None = None,
            edges: Iterable[int] | None = None, root: int | None = None, depth: int | None = None,
            path: tuple[int, int] | None = None, edge_types: Iterable[int] | None = None,
            black_boxes: Iterable[int] = ()) -> Projection:
    """Intersect filters. Explicit vertices induce a graph; edges alone select their endpoints.

    Edge IDs restrict traversal and internal edges; edge types also restrict boundaries.
    Filter edges first, then restrict to directed root distances, then intersect forward
    and reverse reachability in that scope (walks include cycles; no path means empty).
    A box can be reached but not left. Without a root, unrelated points remain visible.
    Conditions are preserved, not evaluated. Even an unrestricted view covers only graph.
    """
    if not isinstance(graph, Graph) or not all(isinstance(s, str) and s.strip() for s in (version, relation)):
        raise ValueError('expected an SDK Graph and nonempty version and relation')
    domain = {v.id for v in graph.vertices}
    selected = None if vertices is None else _ids(vertices, domain)
    chosen = None if edges is None else _ids(edges, {e.id for e in graph.edges})
    kinds = None if edge_types is None else _ids(edge_types)
    boxes = _ids(black_boxes, domain)
    if root is not None:
        _check(root, domain)
    if depth is not None:
        _check(depth)
        if root is None:
            raise ValueError('depth requires a root')
    if path is not None:
        start, end = path
        path = (_check(start, domain), _check(end, domain))

    eligible = tuple(_eligible(graph, chosen, kinds))
    forward, backward = defaultdict(list), defaultdict(list)
    if root is not None or path is not None:
        for e in eligible:
            if e.source not in boxes:
                forward[e.source].append(e.target)
                backward[e.target].append(e.source)

    visible = domain if selected is None else selected
    if chosen is not None and selected is None:
        visible = {i for e in eligible for i in (e.source, e.target)}
    if root is not None:
        visible = _reach(root, visible, forward, depth)
    if path is not None:
        visible = _reach(start, visible, forward) & _reach(end, visible, backward)

    internal, boundary = [], []
    adjacent = eligible if chosen is None else _eligible(graph, None, kinds)
    for e in adjacent:
        if e.source in visible:
            if e.target in visible and e.source not in boxes:
                if chosen is None or e.id in chosen:
                    internal.append(e)
            else:
                boundary.append(Boundary('out', e, e.target))
        elif e.target in visible:
            boundary.append(Boundary('in', e, e.source))
    result = Graph(tuple(v for v in graph.vertices if v.id in visible), tuple(internal), graph.sources)
    scope = Selection(selected, chosen, root, depth, path, kinds, boxes)
    gaps = tuple((v.id, 'black_box') for v in result.vertices if v.id in boxes)
    return Projection(version, relation, result, tuple(boundary), scope, gaps)


def _expansion(points, call):
    # _Frame.invoke emits the child and caller outcomes synchronously. A later
    # invocation can reuse both the same SDK site and the same caller context.
    yield call
    site = points[call].site
    depth = len(points[call].context)
    for i in range(call + 1, len(points)):
        p = points[i]
        if len(p.context) > depth and p.context[depth] is site:
            yield i
        elif len(p.context) == depth and p.site is site and p.kind in ('failure', 'reference', 'event', 'resume'):
            yield i
            if p.kind == 'resume':
                break
        else:
            break


def control_view(flow: ProgramFlow, *, entry: int | None = None, module: str | None = None,
                 call: int | None = None, step: Span | None = None, black_boxes: Iterable[int] = (),
                 **filters) -> Projection:
    """Select emitted points, not syntax without control points. A step contains whole spans.

    A concrete call includes its frame and caller-side outcomes, not argument evaluation
    or continuation. Each box hides only its own descendant frames, even without traversal.
    The caller's resume may remain disconnected; no summary edge is inferred.
    """
    points = flow.control_points
    calls = {i for i, p in enumerate(points) if p.kind == 'call'}
    boxes = _ids(black_boxes, calls)
    if call is not None:
        _check(call, calls)
    if entry is not None:
        _check(entry, {i for i, p in enumerate(points) if p.kind == 'entry'})
    if module is not None and (not isinstance(module, str) or not module):
        raise ValueError('expected a source path')
    if step is not None:
        if not isinstance(step, Span) or not isinstance(step.source, str):
            raise ValueError('expected a statement Span')
        _check(step.start)
        _check(step.end)

    expansion = None if call is None else set(_expansion(points, call))
    hidden = {i for box in boxes for i in _expansion(points, box)
              if len(points[i].context) > len(points[box].context)}
    visible = set()
    root = None
    for i, p in enumerate(points):
        if p.kind == 'entry':
            root = i
        if entry is not None and root != entry:
            continue
        if i in hidden or (expansion is not None and i not in expansion):
            continue
        if module is not None and p.span.source != module:
            continue
        if step is not None and not (p.span.source == step.source and step.start <= p.span.start
                                     and p.span.end <= step.end):
            continue
        visible.add(i)

    vertices = filters.pop('vertices', None)
    if vertices is not None:
        vertices = _ids(vertices, range(len(points)))
        visible.intersection_update(vertices)
    elif filters.get('edges') is not None:
        # Preserve edge-only endpoint semantics when adding a control scope.
        filters['edges'] = chosen = _ids(filters['edges'], {e.id for e in flow.control.edges})
        kinds = filters.get('edge_types')
        if kinds is not None:
            filters['edge_types'] = kinds = _ids(kinds)
        visible.intersection_update(i for e in _eligible(flow.control, chosen, kinds) for i in (e.source, e.target))
    view = project(flow.control, version=flow.version, relation='control', vertices=visible,
                   black_boxes=boxes, **filters)
    scope = replace(view.selection, vertices=vertices, entry=entry, module=module, call=call, step=step)
    reasons = tuple((v.id, points[v.id].reason) for v in view.graph.vertices if points[v.id].reason)
    return replace(view, selection=scope, gaps=tuple(dict.fromkeys(view.gaps + reasons)))
