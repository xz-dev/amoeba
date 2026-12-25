"""Protocol projections, never observations of a real service.

类别 uses flow.POINT_KINDS / EDGE_KINDS; 模式 and 结果 index MODES and OUTCOMES.
操作 indexes each projection's operation spellings (0 means no event), not service
identities. Only the simulator's T/S/D alphabet is modeled, not feasibility.
"""

from collections.abc import Iterable
from dataclasses import dataclass, replace

from amoeba_sdk import Analysis, Edge, Function, Graph, Vertex

from .flow import EDGE_KINDS, POINT_KINDS, ProgramFlow, program_flow
from .simulation import Simulation, simulate

MODES = ('static', 'simulated')
OUTCOMES = ('', 'T', 'S', 'D')


@dataclass(frozen=True)
class ProtocolGraph:
    """Vertex IDs index flow.control_points; 原边 indexes flow.control.edges."""
    graph: Graph
    operations: tuple[str, ...]
    flow: ProgramFlow

    @property
    def version(self) -> str:
        return self.flow.version


@dataclass(frozen=True)
class SimulatedProtocol:
    """Edge IDs index simulation.events, without guessing a static call context."""
    graph: Graph
    operations: tuple[str, ...]
    version: str
    simulation: Simulation


def protocol_graph(analysis: Analysis, entries: Iterable[str | Function]) -> ProtocolGraph:
    """Expand each possible event into parallel alternatives, retaining all control exits."""
    flow = program_flow(analysis, entries)
    mode = ('模式', MODES.index('static'))
    vertices = tuple(replace(v, attributes=(*v.attributes, mode)) for v in flow.control.vertices)
    operations = {'': 0}
    edges = []
    for edge in flow.control.edges:
        point = flow.control_points[edge.target]
        operation = 0
        if point.kind == 'event':
            assert point.site is not None
            operation = operations.setdefault(point.site.call.name, len(operations))
        outcomes = range(1, len(OUTCOMES)) if operation else (0,)
        for outcome in outcomes:
            attrs = (*edge.attributes, mode, ('原边', edge.id), ('操作', operation), ('结果', outcome))
            edges.append(replace(edge, id=len(edges), attributes=attrs))
    return ProtocolGraph(Graph(vertices, tuple(edges), flow.control.sources), tuple(operations), flow)


def simulated_protocol(analysis: Analysis, entry: str, args, responses) -> SimulatedProtocol:
    """One vertex per consumed prefix including zero; only Simulation reports completion."""
    root = analysis.definition(entry)
    run = simulate(analysis, entry, args, responses)
    mode = ('模式', MODES.index('simulated'))
    operations = {'': 0}
    sources = [root.span]
    vertices = [Vertex(0, (0,), (('类别', POINT_KINDS.index('entry')), mode))]
    edges = []
    for i, event in enumerate(run.events):
        sources.append(event.span)
        origins = (i + 1,)
        vertices.append(Vertex(i + 1, origins, (('类别', POINT_KINDS.index('event')), mode)))
        operation = operations.setdefault(event.name, len(operations))
        attrs = (('类别', EDGE_KINDS.index('event')), mode, ('操作', operation),
                 ('结果', OUTCOMES.index(event.response)))
        edges.append(Edge(i, i, i + 1, 0, origins, attrs))
    graph = Graph(tuple(vertices), tuple(edges), tuple(sources))
    return SimulatedProtocol(graph, tuple(operations), analysis.environment.version, run)
