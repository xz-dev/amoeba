"""Inspect one supplied text. Selection belongs to the host, never to the document."""

import json
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from hashlib import sha256
from importlib import metadata

from amoeba_sdk import (
    Analysis,
    Diagnostic,
    Environment,
    Span,
    Unsupported,
    format_source,
)
from amoeba_sdk.translation import Document


@dataclass(frozen=True)
class View:
    source: str
    text: str
    version: str
    diagnostics: tuple[Diagnostic, ...]
    analysis: Analysis | None
    document: Document | None = None

    def definition_at(self, offset: int) -> Span | None:
        if self.analysis is None:
            return None
        # A generated guard can use a single written name twice. Resolve the
        # smallest enclosing occurrence, not the first entry in binding order.
        choices = {}
        calls = {
            site.call.span: site.call.name.partition('.')[0] if site.dynamic else site.call.name
            for site in self.analysis.calls
        }
        for ref, target in self.analysis.bindings:
            if ref.source == self.source and ref.start <= offset < ref.end:
                # A dynamic call binds only its receiver, not the method name.
                name = calls.get(ref)
                if name is not None and (offset >= ref.start + len(name)
                                         or not self.text.startswith(name, ref.start, ref.end)):
                    continue
                choices.setdefault(ref.end - ref.start, set()).add(target)
        if not choices:
            return None
        targets = choices[min(choices)]
        return next(iter(targets)) if len(targets) == 1 else None

    def completions_at(self, offset: int) -> tuple[str, ...]:
        if self.analysis is None:
            return ()
        # An insertion cursor can be immediately after the identifier. Keep
        # half-open ranges for navigation and never reach across whitespace.
        if offset and any(span.source == self.source and span.end == offset
                          and self.text[span.start:offset].isidentifier() for span in self.analysis.scope_spans):
            offset -= 1
        return self.analysis.completions_at(self.source, offset)

    def offset(self, line: int, column: int) -> int:
        lines = self.text.split('\n')
        if not 1 <= line <= len(lines) or not 1 <= column <= len(lines[line - 1].removesuffix('\r')) + 1:
            raise ValueError('位置超出本版文档')
        return sum(len(s) + 1 for s in lines[:line - 1]) + column - 1

    def location(self, span: Span):
        if span.source != self.source or not 0 <= span.start <= span.end <= len(self.text):
            raise ValueError('无法在本版文档定位')
        return {'start': span.start, 'end': span.end, 'line': self.text.count('\n', 0, span.start) + 1,
                'column': span.start - self.text.rfind('\n', 0, span.start)}


@dataclass(frozen=True)
class Service:
    revision: str
    read: Callable[[str, str], Document | Diagnostic]
    analyze: Callable[..., Analysis]

    def inspect(self, text: str, source: str) -> View:
        try:
            doc = self.read(text, source)
        except Unsupported as error:
            doc = Diagnostic(error.span, 'unsupported_syntax', str(error))
        if isinstance(doc, Diagnostic):
            key = (self.revision, source, text, 'unread')
            version = sha256(json.dumps(key).encode()).hexdigest()
            return View(source, text, version, (doc,), None)
        if not isinstance(doc, Document) or doc.text != text or doc.source != source:
            raise ValueError('读入结果不属于当前文档')
        version = sha256(json.dumps((self.revision, doc.version)).encode()).hexdigest()
        info = self.analyze(doc.program, Environment(version), collect_scopes=True)
        return View(source, text, version, tuple(dict.fromkeys(info.diagnostics)), info, doc)

    def format(self, view: View) -> str:
        original = view.document
        if original is None or original.layout is None:
            raise Unsupported(Span(view.source, 0, 0), '当前文档缺少排印依据')

        def layout(text, source):
            doc = self.read(text, source)
            if isinstance(doc, Diagnostic):
                raise Unsupported(doc.span, doc.message)
            if (doc.source != source or doc.text != text or doc.layout is None
                    or (doc.language, doc.revision, doc.spellings, doc.indent)
                    != (original.language, original.revision, original.spellings, original.indent)
                    or (text == view.text and doc != original)):
                raise Unsupported(Span(source, 0, 0), '重读时原文或排印规则改变')
            return doc.program, doc.layout, ()

        spellings = dict(original.spellings)
        if len(spellings) != len(original.spellings):
            raise Unsupported(Span(view.source, 0, 0), '排印规则重复')
        return format_source(view.text, view.source, layout, spellings, indent=original.indent)


def _entry(distribution, group, name):
    try:
        dist = metadata.distribution(distribution)
    except metadata.PackageNotFoundError as exc:
        raise ValueError(f'未安装组件：{distribution}') from exc
    matches = dist.entry_points.select(group=group, name=name)
    if len(matches) != 1:
        raise ValueError(f'缺少唯一的 {group} 入口：{distribution}:{name}')
    entry, = matches
    return entry, dist.version


def _component(selector: str, group: str):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*:[A-Za-z0-9][A-Za-z0-9._-]*', selector):
        raise ValueError('请用 发行包:入口 指定已审核的组件')
    package, name = selector.split(':')
    return _entry(package, group, name)


def select(dialect: str, base: str | None = None) -> Service:
    """Only the operator at startup selects trusted installed components."""
    reader, revision = _component(dialect, 'amoeba.derived' if base is not None else 'amoeba.readers')
    kernel, version = _entry('amoeba-core', 'amoeba.services', 'analyze')
    if kernel.value != 'amoeba_core:analyze':
        raise ValueError('内核入口不匹配')
    key = (dialect, reader.value, revision, version)
    if base is None:
        read = reader.load()
    else:
        parser, parser_version = _component(base, 'amoeba.parsers')
        key = (*key, base, parser.value, parser_version)
        read = partial(reader.load(), factory=parser.load())
    return Service(json.dumps(key), read, kernel.load())


def command(options):
    try:
        service = select(options.trusted_dialect, options.trusted_base)
        text = (sys.stdin.buffer.read() if options.stdin else options.source.read_bytes()).decode('utf-8')
        view = service.inspect(text, str(options.source))
        problems = [{'code': d.code, 'message': d.message, **view.location(d.span)} for d in view.diagnostics]
        report = {'action': 'document', 'source': view.source, 'version': view.version,
                  'status': 'error' if problems else 'checked', 'diagnostics': problems}
        if options.formatted:
            try:
                report['formatted'] = service.format(view)
            except Unsupported as exc:
                report.update(status='error', format_issue=str(exc))
        if options.at is not None:
            if not re.fullmatch(r'[0-9]+:[0-9]+', options.at):
                raise ValueError('请指定从 1 开始的 行:列')
            offset = view.offset(*(int(v) for v in options.at.split(':')))
            target = view.definition_at(offset)
            report.update(definition=view.location(target) if target else None, completions=view.completions_at(offset))
    except (ValueError, OSError, ImportError) as error:
        report = {'action': 'document', 'status': 'error', 'message': str(error)}
        print(json.dumps(report, ensure_ascii=False) if options.json else str(error))
        return 2
    if options.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        print(f'{view.source} · {view.version[:12]} · {len(problems)} 条诊断')
        for d in problems:
            print(f"{d['line']}:{d['column']} [{d['code']}] {d['message']}")
        if 'formatted' in report:
            print(report['formatted'], end='')
        if 'format_issue' in report:
            print('不能排印：' + report['format_issue'])
        if options.at is not None:
            loc = report['definition']
            print('定义：' + (f"{loc['line']}:{loc['column']}" if loc else '未定位'))
            print('补全：' + ('、'.join(report['completions']) or '无'))
    return int(report['status'] == 'error')
