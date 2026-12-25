"""Review ordered quotations against pinned source, without running either program."""

from dataclasses import dataclass
from difflib import unified_diff
from io import StringIO

from amoeba_core.quotation import quote
from amoeba_sdk import Span
from amoeba_session import Snapshot

_KEYS = ('版本', '编号', '起', '止')


@dataclass(frozen=True)
class Draft:
    """recheck lists versioned top-level functions across both explicit import closures.

    Treat old evidence as stale; no other evidence carries over automatically.
    This conservative checklist neither evicts caches nor records execution or proof.
    """

    version: str
    candidate: str
    diff: str
    origins: tuple[tuple[Span, Span], ...]
    recheck: tuple[tuple[str, Span], ...]
    parts: tuple[tuple[int, int, int, int], ...]


def _diff(before, after, path):
    # Keep CRLF verbatim and mark unterminated lines on either side.
    lines = unified_diff(StringIO(before).readlines(), StringIO(after).readlines(), path, path)
    return ''.join(line if line.endswith('\n') else line + '\n\\ No newline at end of file\n'
                   for line in lines)


def _derive(snapshot, parts):
    if type(snapshot) is not Snapshot or type(parts) is not tuple or not parts:
        raise ValueError('需要固定快照和非空片段序列')
    before = snapshot.read(snapshot.source).decode()
    original = snapshot.analysis()
    graph = quote(original, length=len(before)).graph
    stamp = dict(graph.vertices[0].attributes)['版本']
    path = str(snapshot.source)
    cuts = {pos for span in graph.sources if span.source == path for pos in (span.start, span.end)}
    chunks = []
    origins = []
    offset = 0
    for part in parts:
        if (type(part) is not tuple or len(part) != 4
                or any(type(n) is not int or n < 0 for n in part)):
            raise ValueError('片段须含四个自然数')
        version, index, start, end = part
        if version != stamp or index >= len(graph.vertices) or not start < end <= len(before):
            raise ValueError('版本、节点或范围不符')
        span = graph.sources[graph.vertices[index].origins[0]]
        old = Span(path, start, end)
        if index:
            if old != span:
                raise ValueError('须引用主文件的完整节点')
        elif start not in cuts or end not in cuts or (start != 0 and end != len(before)):
            raise ValueError('主文件前后缀须切在节点边界')
        chunks.append(before[start:end])
        origins.append((Span(path, offset, offset + end - start), old))
        offset += end - start

    after = ''.join(chunks)
    if after == before:
        raise ValueError('源码未改变')
    revised = snapshot.with_source(after.encode())
    checked = revised.analysis()
    if checked.diagnostics:
        raise ValueError(checked.diagnostics)
    recheck = tuple(dict.fromkeys(
        (info.environment.version, fn.span) for info in (original, checked) for fn in info.program.functions
    ))
    return Draft(snapshot.version, revised.version, _diff(before, after, path),
                 tuple(origins), recheck, parts), revised


def preview(snapshot: Snapshot, parts: list[dict[str, int]]) -> Draft:
    """Freeze program records in 版本, 编号, 起, 止 order before deriving a candidate."""
    if type(parts) is not list:
        raise ValueError('需要片段记录列表')
    for part in parts:
        if type(part) is not dict or part.keys() != set(_KEYS) or any(type(k) is not str for k in part):
            raise ValueError('片段须含版本、编号、起、止')
    frozen = tuple(tuple(p[key] for key in _KEYS) for p in parts)
    return _derive(snapshot, frozen)[0]


def _same(actual, expected):
    # Dataclass equality alone would accept boolean coordinates as integers.
    if type(actual) is not type(expected):
        return False
    if type(expected) is tuple:
        return len(actual) == len(expected) and all(_same(a, b) for a, b in zip(actual, expected))
    if type(expected) is Span:
        return (_same(actual.source, expected.source) and _same(actual.start, expected.start)
                and _same(actual.end, expected.end))
    return actual == expected


def adopt(snapshot: Snapshot, draft: Draft) -> Snapshot:
    """Rebuild the reviewed edit from pinned bytes and return only the checked copy."""
    if type(draft) is not Draft:
        raise ValueError('需要程序差异稿')
    expected, revised = _derive(snapshot, draft.parts)
    if not all(_same(getattr(draft, key), value) for key, value in vars(expected).items()):
        raise ValueError('差异稿与固定原件推导不符')
    return revised
