"""Export ordered, versioned projections with a caller-supplied Mermaid renderer."""

import os
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from contextlib import ExitStack
from dataclasses import KW_ONLY, dataclass, replace
from pathlib import Path

from amoeba_core.pagination import paginate
from amoeba_core.selection import Projection
from amoeba_sdk import Edge


@dataclass(frozen=True)
class Diagram:
    kind: str
    title: str
    view: Projection
    meaning: str
    _: KW_ONLY
    entries: tuple[int, ...] = ()
    groups: Mapping[int, str] | None = None
    labels: Mapping[int, str] | None = None
    edge_labels: Mapping[int, str] | None = None
    comparisons: tuple[tuple[Edge, str], ...] = ()


def _pages(diagram, budget):
    view = diagram.view
    notes = {}
    if not isinstance(diagram.comparisons, tuple):
        raise TypeError('comparisons must be a tuple')
    if diagram.comparisons:
        used = {e.id for e in view.graph.edges} | {b.edge.id for b in view.boundary}
        for pair in diagram.comparisons:
            if not isinstance(pair, tuple) or len(pair) != 2 or not isinstance(pair[0], Edge):
                raise ValueError('expected a comparison edge and explanation')
            edge, note = pair
            if not isinstance(note, str) or not note.strip():
                raise ValueError('comparison explanation must be a non-empty string')
            if edge.id in used or edge.id in notes:
                raise ValueError(f'conflicting comparison edge id: {edge.id}')
            notes[edge.id] = note
        # Only the planner sees a combined graph; SDK checks endpoints and source indices.
        edges = view.graph.edges + tuple(e for e, _ in diagram.comparisons)
        view = replace(view, graph=replace(view.graph, edges=edges))
    for page in paginate(view, budget=budget, groups=diagram.groups):
        comparisons = tuple((e, notes[e.id]) for e in page.graph.edges if e.id in notes)
        if comparisons:
            edges = tuple(e for e in page.graph.edges if e.id not in notes)
            page = replace(page, graph=replace(page.graph, edges=edges))
        yield page, comparisons


def _text(value):
    # Character references display literally without introducing Markdown syntax.
    return re.sub(r'(?i)(?<=www)\.|[^\w .\-/]|_', lambda m: f'&#{ord(m[0])};',
                  ' '.join(value.splitlines()))


def _span(span):
    return f'{_text(span.source)}:{span.start}–{span.end}'


def _natural_numbers(ids):
    return all(type(n) is int and n >= 0 for n in ids)


def _numbers(ids):
    return '、'.join(map(str, sorted(ids))) or '无'


def _scope(s):
    parts = []
    for name, ids in [('点', s.vertices), ('边', s.edges), ('边类型', s.edge_types),
                      ('黑盒', s.black_boxes or None)]:
        if ids is not None:
            parts.append(f'{name}：{_numbers(ids)}')
    for name, value in [('入口', s.entry), ('调用点', s.call), ('根', s.root), ('深度', s.depth)]:
        if value is not None:
            parts.append(f'{name}：{value}')
    if s.module is not None:
        parts.append('模块：' + _text(s.module))
    if s.step is not None:
        parts.append('步骤：' + _span(s.step))
    if s.path is not None:
        parts.append(f'路径：{s.path[0]} → {s.path[1]}')
    return '；'.join(parts) or '所给图全部'


def _details(diagram, pages, prefix):
    view = diagram.view
    gaps = '；'.join(f'点 {v}：{_text(reason)}' for v, reason in view.gaps)
    yield f'#### {prefix} · {_text(diagram.title)}\n'
    yield f'- 版本：{_text(view.version)}；边义：{_text(diagram.meaning)}（{_text(view.relation)}）'
    selected = {v.id for v in view.graph.vertices}
    unseen = set(diagram.entries).difference(selected)
    note = f'（未见于选区：{_numbers(unseen)}）' if unseen else ''
    yield f'- 给定入口：{_numbers(diagram.entries)}{note}；范围：{_scope(view.selection)}'
    yield f'- 未展开、截断与缺口：{gaps or "未报告"}；边界引用：{len(view.boundary)}'
    if diagram.comparisons:
        yield '- 候选对照仅表示对应，没有执行方向，不属于程序边。'

    # List each incidence once, even when a hub occurs on hundreds of pages.
    locations = defaultdict(dict)
    references = defaultdict(dict)
    candidates = defaultdict(list)
    for filename, (page, comparisons) in pages.items():
        for vertex in page.graph.vertices:
            locations[vertex.id][filename] = []
        for edge in page.graph.edges:
            for v in {edge.source, edge.target}:
                locations[v][filename].append(edge.id)
        for edge, _ in comparisons:
            for v in {edge.source, edge.target}:
                candidates[v, filename].append(edge.id)
        for b in page.boundary:
            v = b.edge.source if b.direction == 'out' else b.edge.target
            locations[v][filename].append(b.edge.id)
            if b.other in selected and filename not in locations[b.other]:
                references[b.other].setdefault(filename, []).append(b.edge.id)

    for v, files in locations.items():
        if len(files) > 1 or v in references:
            yield f'\n##### {prefix}-v{v}\n'
            role = '实点' if v in references else '点'
            for filename, edges in files.items():
                ids = candidates.get((v, filename))
                extra = f'；候选对照 {_numbers(ids)}' if ids else ''
                yield f'- [{role} {v} · {filename}]({filename})：边 {_numbers(edges)}{extra}'
            for filename, edges in references.get(v, {}).items():
                yield f'- [引用点 {v} · {filename}]({filename})：边 {_numbers(edges)}'

    def point(v):
        if len(locations.get(v, ())) > 1 or v in references:
            return f'[点 {v}](#{prefix}-v{v})'
        return f'点 {v}'

    def source(item):
        return '、'.join(_span(view.graph.sources[i]) for i in item.origins)

    def relation(edge):
        label = (diagram.edge_labels or {}).get(edge.id, '')
        return (f'边 {edge.id}：{point(edge.source)} → {point(edge.target)}，'
                f'条件 {edge.condition} {_text(label)}；来源：{source(edge)}')

    for number, (filename, (page, comparisons)) in enumerate(pages.items(), 1):
        graph = page.graph
        refs = len(page.boundary)
        yield f'\n##### {_text(diagram.title)} · 第 {number} 页 [{filename}]({filename})\n'
        count = len(graph.edges) + refs + len(comparisons)
        extra = f'、{len(comparisons)} 条候选对照' if comparisons else ''
        yield f'- {len(graph.vertices) + refs} 点、{count} 边（含 {refs} 个边界引用{extra}）'
        for vertex in graph.vertices:
            label = (diagram.labels or {}).get(vertex.id, '')
            group = (diagram.groups or {}).get(vertex.id)
            note = f'（组：{_text(group)}）' if group is not None else ''
            yield f'- {point(vertex.id)} {_text(label)}{note}；来源：{source(vertex)}'
        for edge in graph.edges:
            yield '- ' + relation(edge)
        for b in page.boundary:
            direction = '出' if b.direction == 'out' else '入'
            yield f'- 边界（{direction}）：{relation(b.edge)}'
        for edge, note in comparisons:
            yield (f'- 候选对照 {edge.id}：{point(edge.source)} 与 {point(edge.target)}，'
                   f'{_text(note)}；来源：{source(edge)}')


def _write(directory, files):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    with ExitStack() as stack:
        parent = None
        for part in directory.absolute().parent.parts:
            parent = os.open(part, flags, dir_fd=parent)
            stack.callback(os.close, parent)
        os.mkdir(directory.name, dir_fd=parent)
        folder = os.open(directory.name, flags, dir_fd=parent)
        stack.callback(os.close, folder)
        for name, data in files.items():
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666, dir_fd=folder)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(data)


def export(directory: Path, diagrams: Iterable[Diagram], *, render, budget=(20, 32)) -> None:
    """Render in input order; group the index by first occurrence of each kind."""
    if budget is not None and (
        not isinstance(budget, tuple) or len(budget) != 2 or not _natural_numbers(budget)
    ):
        raise ValueError('budget must be a pair of natural numbers or None')
    if isinstance(diagrams, (set, frozenset)):
        raise TypeError('diagrams must be ordered')
    diagrams = tuple(diagrams)
    for diagram in diagrams:
        for text in (diagram.kind, diagram.title, diagram.meaning):
            if not isinstance(text, str) or not text.strip():
                raise ValueError('kind, title and meaning must be non-empty strings')
        if not isinstance(diagram.entries, tuple) or not _natural_numbers(diagram.entries):
            raise ValueError('entries must be a tuple of natural numbers')
        for ids in (diagram.labels, diagram.edge_labels, diagram.groups):
            if ids is not None and not _natural_numbers(ids):
                raise ValueError('mapping keys must be natural numbers')

    limit = '不分页' if budget is None else f'{budget[0]} 点、{budget[1]} 边（含边界引用）'
    overview = ['# 图目录', '', f'每页预算：{limit}', '', '## 概览']
    details = ['\n## 分页详情']
    kinds = defaultdict(list)
    files = {}
    for i, diagram in enumerate(diagrams, 1):
        kind = re.sub('[^a-z0-9]+', '-', diagram.kind.lower()).strip('-')[:40] or 'diagram'
        prefix = f'{kind}-{i}'
        pages = {}
        for n, (page, comparisons) in enumerate(_pages(diagram, budget), 1):
            name = f'{prefix}-{n}.mmd'
            pages[name] = page, comparisons
            extra = {'comparisons': comparisons} if comparisons else {}
            boundary = tuple((b.direction, b.edge) for b in page.boundary)
            files[name] = render(page.graph, boundary=boundary, labels=diagram.labels,
                                 edge_labels=diagram.edge_labels, **extra).encode('utf-8')
        kinds[diagram.kind].append((diagram, pages, prefix))
    for kind, items in kinds.items():
        heading = f'\n### 图种：{_text(kind)}\n'
        overview.append(heading)
        details.append(heading)
        for diagram, pages, prefix in items:
            links = '、'.join(f'[{name}]({name})' for name in pages)
            overview.append(f'- {_text(diagram.title)}：{links or "无页"}')
            details.append('')
            details.extend(_details(diagram, pages, prefix))
    files['index.md'] = ('\n'.join(overview + details) + '\n').encode('utf-8')
    _write(directory, files)
