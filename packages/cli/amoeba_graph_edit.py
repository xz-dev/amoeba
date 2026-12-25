"""Static, in-process edits of named integer arguments in a pinned main file.

Use the original replay Snapshot (including fixed imports and environment).
Adoption checks source, not behavior: replay the resulting main bytes separately.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from difflib import unified_diff

from amoeba_core.flow import Point, program_flow
from amoeba_sdk import Function, Literal, Name
from amoeba_session import Snapshot


@dataclass(frozen=True)
class BindingRow:
    version: str
    entries: tuple[str, ...]
    definition: Function
    parameter: Name
    actuals: tuple[Point, ...]


@dataclass(frozen=True)
class Draft:
    row: BindingRow
    actual: Point
    value: int
    diff: str


def _checked(snapshot):
    if type(snapshot) is not Snapshot:
        raise ValueError('需要固定源码快照，不接受分析图')
    analysis = snapshot.analysis()
    if analysis.diagnostics:
        raise ValueError(analysis.diagnostics)
    return analysis


def fold_bindings(snapshot: Snapshot, entries: Iterable[str]) -> tuple[BindingRow, ...]:
    """Group named function bindings in the static flow of the requested roots."""
    analysis = _checked(snapshot)
    roots = (entries,) if isinstance(entries, str) else tuple(entries)
    if not all(type(name) is str for name in roots):
        raise ValueError('需要入口名称')
    flow = program_flow(analysis, roots)
    groups = {}
    for edge in flow.calls.edges:
        if flow.call_edges[edge.id] != 'binds':
            continue
        actual, formal = flow.call_points[edge.source], flow.call_points[edge.target]
        target, param = formal.definition, formal.key
        if actual.key is None or not isinstance(target, Function):
            continue
        key = id(target), id(param)
        if key not in groups:
            groups[key] = (target, param, [])
        _, _, points = groups[key]
        points.append(actual)
    return tuple(BindingRow(flow.version, roots, target, param, tuple(points))
                 for target, param, points in groups.values())


def _change(snapshot, row, actual, value):
    if type(row) is not BindingRow or type(snapshot) is not Snapshot or row.version != snapshot.version:
        raise ValueError('需要同一版本的完整绑定行')
    if type(actual) is not Point or not any(p is actual for p in row.actuals):
        raise ValueError('须点选行内实参')
    # Recover the binding from the snapshot, never splice at a supplied span.
    matches = [(r, p) for r in fold_bindings(snapshot, row.entries)
               for p in r.actuals if p.span == actual.span]
    if len(matches) != 1 or matches[0] != (row, actual):
        raise ValueError('无法唯一复原绑定及其来源')
    original, point = matches[0]
    span, site = point.span, point.site
    if span.source != str(snapshot.source) or site.target is not original.definition or site.dynamic:
        raise ValueError('只支持主文件内静态绑定的实参')
    call = site.call
    arg, = (a for k, a in zip(call.keys, call.args, strict=True) if k is point.key)
    if not isinstance(arg, Literal) or type(arg.value) is not int or type(value) is not int:
        raise ValueError('只支持整数字面量')
    source_call = actual.site.call
    if actual.site.target is not row.definition or not any(
        k is actual.key and a.span is actual.span and a == arg and type(a.value) is int
        for k, a in zip(source_call.keys, source_call.args, strict=True)
    ):
        raise ValueError('实参来源不符')
    if value == arg.value:
        raise ValueError('未改变实参值')
    before = snapshot.read(snapshot.source).decode('utf-8')
    if not before[span.start:span.end].removeprefix('-').isdecimal():
        raise ValueError('只支持连续的整数字面量')
    after = before[:span.start] + str(value) + before[span.end:]
    diff = '\n'.join(unified_diff(before.splitlines(), after.splitlines(), span.source, span.source, lineterm=''))
    return Draft(row, actual, value, diff), after.encode('utf-8')


def preview(snapshot: Snapshot, row: BindingRow, requests: Iterable[tuple[Point, int]]) -> Draft:
    """Select one original point from row.actuals; inspect the returned diff before adoption."""
    edits = tuple(requests)
    if len(edits) != 1:
        values = {}
        for point, value in edits:
            if values.setdefault(id(point), value) != value:
                raise ValueError('冲突：同一实参不能同时取不同值')
        raise ValueError('须且仅能指定一次唯一位置')
    return _change(snapshot, row, *edits[0])[0]


def adopt(snapshot: Snapshot, draft: Draft) -> Snapshot:
    """Explicitly accept the reviewed diff into a new, rechecked snapshot."""
    if type(draft) is not Draft:
        raise ValueError('只接受源码差异稿')
    expected, content = _change(snapshot, draft.row, draft.actual, draft.value)
    if draft.diff != expected.diff:
        raise ValueError('所见差异与指定改动不符')
    revised = snapshot.with_source(content)
    _checked(revised)
    return revised
