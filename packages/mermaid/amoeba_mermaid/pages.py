"""Render one already selected SDK graph as a Mermaid page."""

from collections.abc import Mapping
from string import punctuation

from amoeba_sdk import Edge, Graph

from . import _link, _node, _serialize

# Use visible full-width punctuation rather than entities a renderer might decode.
_FULL_WIDTH = {ord(char): ord(char) + 0xFEE0 for char in punctuation if char != '_'}


def _title(labels: Mapping[int, str] | None, number: int) -> str:
    if labels is None:
        return ''
    return _safe_title(labels.get(number, ''))


def _safe_title(text: str) -> str:
    text = text.translate(_FULL_WIDTH)
    title = ''.join(char if char.isprintable() else ' ' for char in text).strip()
    return f' {title}' if title else ''


def _edge_label(edge: Edge, labels: Mapping[int, str] | None) -> str:
    return f'边{edge.id} 条件{edge.condition}{_title(labels, edge.id)}'


def render_page(
    graph: Graph,
    *,
    boundary: tuple[tuple[str, Edge], ...] = (),
    labels: Mapping[int, str] | None = None,
    edge_labels: Mapping[int, str] | None = None,
    comparisons: tuple[tuple[Edge, str], ...] = (),
) -> str:
    """Keep graph order, with one separate stub per directed boundary reference."""
    nodes = []
    links = []
    visible = set()
    for vertex in graph.vertices:
        visible.add(vertex.id)
        nodes.append(_node(f'n{vertex.id}', f'点{vertex.id}{_title(labels, vertex.id)}'))
    for edge in graph.edges:
        label = _edge_label(edge, edge_labels)
        links.append(_link(f'n{edge.source}', f'n{edge.target}', f'"{label}"'))
    for index, (direction, edge) in enumerate(boundary):
        stub = f'b{index}'
        if direction == 'in':
            local, remote = edge.target, edge.source
            source, target = stub, f'n{local}'
        elif direction == 'out':
            local, remote = edge.source, edge.target
            source, target = f'n{local}', stub
        else:
            raise ValueError('boundary direction must be in or out')
        if local not in visible:
            raise ValueError(f'boundary endpoint {local} is not on this page')
        nodes.append(_node(stub, f'未展开 点{remote}'))
        label = _edge_label(edge, edge_labels)
        links.append(_link(source, target, f'"未展开 {label}"', 'dotted'))
    if comparisons:
        used = {edge.id for edge in graph.edges}
        used.update(edge.id for _, edge in boundary)
        for edge, description in comparisons:
            if edge.source not in visible or edge.target not in visible:
                raise ValueError(f'comparison {edge.id} requires both endpoints on this page')
            if edge.id in used:
                raise ValueError(f'conflicting comparison edge id {edge.id}')
            used.add(edge.id)
            title = _safe_title(description)
            if not title:
                raise ValueError(f'comparison {edge.id} requires a description')
            label = f'"候选对照 {_edge_label(edge, None)}{title}"'
            link = _link(f'n{edge.source}', f'n{edge.target}', label, 'dotted')
            links.append(link | {'arrow': 'none'})
    return _serialize(nodes, links)
