"""Static module dependencies, not execution order or evidence of plugin selection."""

import ast
import re
from importlib.util import resolve_name
from pathlib import Path
from tokenize import detect_encoding

from amoeba_core.structure import Query, prove
from amoeba_core.verify_structure import verify
from amoeba_sdk import Edge, Graph, Span, Vertex

from .inventory import _digest, _read


def _imports(path, text, package):
    lines = re.split(r'(?<=\n)|(?<=\r)(?!\n)', text)
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line))

    def offset(row, column):
        return starts[row - 1] + len(lines[row - 1].encode()[:column].decode())

    for node in ast.walk(ast.parse(text, filename=path)):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = resolve_name('.' * node.level + (node.module or ''), package)
            names = [base, *(f'{base}.{alias.name}' for alias in node.names)]
        else:
            continue
        span = Span(path, offset(node.lineno, node.col_offset), offset(node.end_lineno, node.end_col_offset))
        # A dotted absolute import also loads its parent packages.
        if not isinstance(node, ast.ImportFrom) or not node.level:
            for name in tuple(names):
                while '.' in name:
                    name = name.rpartition('.')[0]
                    names.append(name)
        for name in dict.fromkeys(names):
            yield name, span


def dependencies(root: Path, report: dict, *, diagnostic=False) -> tuple[Graph, tuple[str, ...], tuple[str, ...]]:
    """Use the host's rechecked inventory, never import from the inspected root."""
    if not diagnostic and (report['status'] != 'unmodeled' or report['issues']):
        raise ValueError('需要完整清点')
    modules = report['modules']
    paths = tuple(sorted(modules))
    ids = {path: i for i, path in enumerate(paths)}
    names, packages, texts = {}, {}, {}
    sources, edges, labels = [], [], []
    ambiguous = {issue[1] for issue in report['issues'] if issue[0] in ('duplicate_owner', 'duplicate_import')}
    for path in paths:
        row = modules[path]
        member = row.get('member', path)[:-3].replace('/', '.')
        name = member.removesuffix('.__init__')
        if diagnostic and (not row.get('source') or ':' in path or path in ambiguous or name in ambiguous):
            sources.append(Span(path, 0, 0))
            continue
        if path.endswith('.py'):
            data = _read(root, path)
            if data is None or _digest(data) != row['source']:
                raise ValueError(f'源码已变化：{path}')
            encoding, _ = detect_encoding(iter(data.splitlines(keepends=True)).__next__)
            texts[path] = data.decode(encoding)
            packages[path] = member.rpartition('.')[0]
            names[name] = path
        sources.append(Span(path, 0, len(texts.get(path, ''))))

    def link(source, target, label, origin):
        edges.append(Edge(len(edges), ids[source], ids[target], 0, (origin,)))
        labels.append(label)

    for path, text in texts.items():
        package = packages[path]
        for name, span in _imports(path, text, package):
            target = names.get(name)
            if not target and 'checkout' in modules[path]:
                target = names.get(f'{package}.{name}')
            if target and target != path:
                link(path, target, '静态导入', len(sources))
                sources.append(span)

    for path in texts:
        for group, command, value in modules[path]['entries']:
            if (group, command) == ('console_scripts', 'amoeba'):
                host = 'generated:bin/amoeba'
            elif (group, command) == ('amoeba.tools', 'default'):
                host = names.get('amoeba_tools')
            elif group in ('amoeba.readers', 'amoeba.derived', 'amoeba.parsers', 'amoeba.services'):
                host = names.get('amoeba_tools.document')
            else:
                continue
            if host in ids:
                link(host, path, f'宿主可选：{group}/{command} → {value}', ids[host])

    vertices = tuple(Vertex(i, (i,)) for i in range(len(paths)))
    return Graph(vertices, tuple(edges), tuple(sources)), paths, tuple(labels)


def impact(graph: Graph, paths: tuple[str, ...], report: dict, target: str) -> dict[str, tuple[int, ...]]:
    """Only positive routes: missing edges cannot establish absence of impact."""
    modules = report['modules']
    entries = tuple(i for i, path in enumerate(paths) if modules[path].get('entries') or 'checkout' in modules[path])
    query = Query(graph, report['version'], '静态模块依赖', '安装入口与独立脚本', 'impact', entries,
                  paths.index(target), gaps=('未覆盖编译、动态加载和非 Python 依赖',))
    certificate = prove(query)
    if not verify(query, certificate):
        raise ValueError('依赖路径未通过核验')
    return {paths[i]: route for i, route in certificate.routes}
