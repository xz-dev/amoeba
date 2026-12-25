"""Read this checkout's distributions, never import the inspected modules.

Graph 类别 indexes POINT_KINDS or EDGE_KINDS. Gaps are keyed by expected
canonical distribution name, including absent packages. External requirements
and imports stop at the boundary; missing, unknown and dynamic sites are open.
"""

import ast
import hashlib
import json
import re
import sys
import tomllib
from dataclasses import asdict, dataclass
from importlib.util import resolve_name
from pathlib import Path

from amoeba_sdk import Edge, Graph, Span, Vertex

PACKAGES = ('sdk', 'core', 'cli', 'frontend', 'python', 'lean', 'mermaid', 'tools')
POINT_KINDS = ('package',)
EDGE_KINDS = ('runtime', 'build', 'import', 'optional')


@dataclass(frozen=True)
class Gap:
    kind: str
    name: str
    span: Span


@dataclass(frozen=True)
class PackageGraph:
    graph: Graph
    version: str
    ids: dict[str, int]
    gaps: dict[str, tuple[Gap, ...]]


def _canonical(name):
    return re.sub('[-_.]+', '-', name.lower())


def _declarations(config, text, path):
    project = config['project']
    arrays = [('project', 'dependencies', 'runtime', project.get('dependencies', [])),
              ('build-system', 'requires', 'build', config.get('build-system', {}).get('requires', []))]
    file_span = Span(str(path), 0, len(text))
    optional = project.get('optional-dependencies', {})
    if not isinstance(optional, dict):
        yield 'unknown', 'project.optional-dependencies', file_span
        optional = {}
    for key, values in optional.items():
        arrays.append(('project.optional-dependencies', key, 'optional', values))
    for section, key, kind, values in arrays:
        if not isinstance(values, list):
            yield 'unknown', f'{section}.{key}', file_span
            continue
        header = re.search(rf'(?m)^\s*\[{re.escape(section)}\]', text)
        start = header.end() if header else 0
        assignment = re.compile(rf'(?m)^\s*{re.escape(key)}\s*=\s*\[').search(text, start)
        pos = assignment.end() if assignment else None
        quoted = re.compile(r'''(?:[\s,]|#[^\n]*)*(["'])(.*?)\1''')
        for value in values:
            # Once out of sync, a later match could still be inside the previous value.
            entry = quoted.match(text, pos) if pos is not None else None
            pos = entry.end() if entry and entry[2] == value else None
            if not isinstance(value, str):
                yield 'unknown', f'{section}.{key}', file_span
            elif pos is not None:
                yield kind, value, Span(str(path), *entry.span(2))
            else:
                yield kind, value, file_span


def _imports(path, text):
    try:
        tree = ast.parse(text, filename=str(path))
    except SyntaxError:
        yield 'unknown', str(path), Span(str(path), 0, len(text))
        return
    lines = text.split('\n')
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line) + 1)

    def offset(row, column):
        return starts[row - 1] + len(lines[row - 1].encode()[:column].decode())

    def span(node):
        return Span(str(path), offset(node.lineno, node.col_offset),
                    offset(node.end_lineno, node.end_col_offset))

    nodes = list(ast.walk(tree))
    loaders = {'__import__', 'import_module'}
    for node in nodes:
        if isinstance(node, ast.ImportFrom) and node.module in ('importlib', 'builtins'):
            loaders.update(a.asname for a in node.names if a.name in loaders and a.asname)
    for node in nodes:
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield 'import', alias.name, span(node)
        elif isinstance(node, ast.ImportFrom):
            name = '.' * node.level + (node.module or '')
            if node.module:
                yield 'import', name, span(node)
            else:
                for alias in node.names:
                    yield 'import', name + alias.name, span(node)
        elif isinstance(node, ast.Call):
            func = node.func
            if ((isinstance(func, ast.Name) and func.id in loaders) or
                    (isinstance(func, ast.Attribute) and func.attr in loaders)):
                yield 'dynamic', ast.get_source_segment(text, node), span(node)


def package_graph(packages: Path) -> PackageGraph:
    digest = hashlib.sha256()
    ids, gaps, modules = {}, {}, {}
    vertices, edges, sources, observations = [], [], [], []

    def read(path):
        data = path.read_bytes()
        digest.update(str(path.relative_to(packages)).encode() + b'\0' + hashlib.sha256(data).digest())
        try:
            return data.decode()
        except UnicodeDecodeError:
            return None

    def origin(span):
        sources.append(span)
        return (len(sources) - 1,)

    for folder in PACKAGES:
        root = packages / folder
        name = 'amoeba-' + folder
        gaps[name] = []
        path = root / 'pyproject.toml'
        ids[name] = len(vertices)
        if folder != 'cli':
            modules['amoeba_' + folder] = name
        linked_root = packages.is_symlink() or root.is_symlink()
        missing = linked_root or path.is_symlink() or not path.is_file()
        text = '' if missing else read(path) or ''
        try:
            config = tomllib.loads(text)
        except tomllib.TOMLDecodeError:
            config = {}
        project = config.get('project', {})
        declared_name = project.get('name') if isinstance(project, dict) else None
        valid = isinstance(declared_name, str) and _canonical(declared_name) == name
        start = text.find(declared_name) if valid else -1
        site = (Span(str(path), start, start + len(declared_name)) if start >= 0
                else Span(str(path), 0, len(text)))
        vertices.append(Vertex(ids[name], origin(site), (('类别', 0),)))
        if not valid:
            gaps[name].append(Gap('missing' if missing else 'unknown', str(path), site))
            if linked_root or folder == 'cli':
                continue
        else:
            if not isinstance(config.get('build-system', {}), dict):
                gaps[name].append(Gap('unknown', str(path), Span(str(path), 0, len(text))))
                config['build-system'] = {}
            for kind, value, location in _declarations(config, text, path):
                observations.append((name, kind, value, location, ''))
            dynamic = project.get('dynamic', [])
            if not isinstance(dynamic, list) or not all(isinstance(key, str) for key in dynamic):
                gaps[name].append(Gap('unknown', str(path), Span(str(path), 0, len(text))))
                dynamic = []
            for key in ('dependencies', 'optional-dependencies'):
                if key in dynamic:
                    gaps[name].append(Gap('dynamic', key, site))
            build = config.get('build-system', {})
            if 'requires' not in build:
                gaps[name].append(Gap('missing', 'build-system.requires', site))
            if 'backend-path' in build:
                gaps[name].append(Gap('unknown', 'build-system.backend-path', site))
            elif 'build-backend' not in build:
                gaps[name].append(Gap('missing', 'build-system.build-backend', site))
            else:
                backend = build['build-backend']
                section = re.search(r'(?ms)^\s*\[build-system\](.*?)(?=^\s*\[|\Z)', text)
                assignment = re.compile(r'''(?m)^\s*build-backend\s*=\s*(["'])(.*?)\1''')
                entry = section and assignment.search(text, *section.span(1))
                if not isinstance(backend, str):
                    gaps[name].append(Gap('unknown', 'build-system.build-backend', site))
                elif backend != 'setuptools.build_meta':
                    location = (Span(str(path), *entry.span(2)) if entry and entry[2] == backend
                                else Span(str(path), 0, len(text)))
                    observations.append((name, 'backend', backend, location, ''))

        if folder == 'cli':
            declared = config.get('tool', {}).get('setuptools', {}).get('py-modules', [])
            if not declared:
                gaps[name].append(Gap('missing', 'py-modules', site))
            files = []
            for module in declared:
                if module.isidentifier():
                    files.append(root / (module + '.py'))
                else:
                    gaps[name].append(Gap('unknown', module, site))
        else:
            directory = root / ('amoeba_' + folder)
            if directory.is_symlink():
                gaps[name].append(Gap('missing', str(directory), Span(str(directory), 0, 0)))
                continue
            files = sorted({p for p in directory.rglob('*') if p.suffix == '.py' or p.is_symlink()}
                           | {directory / '__init__.py'})
        for file in files:
            relative = file.relative_to(root)
            if 'tests' in relative.parts:
                continue
            if file.is_symlink() or not file.is_file():
                gaps[name].append(Gap('missing', str(file), Span(str(file), 0, 0)))
                continue
            package = '.'.join(relative.parts[:-1])
            module = package if file.name == '__init__.py' else '.'.join(relative.with_suffix('').parts)
            modules[module] = name
            source = read(file)
            if source is None:
                gaps[name].append(Gap('unknown', str(file), Span(str(file), 0, 0)))
                continue
            for kind, value, location in _imports(file, source):
                observations.append((name, kind, value, location, package))

    for name, kind, value, location, package in observations:
        if kind in ('dynamic', 'unknown'):
            gaps[name].append(Gap(kind, value, location))
            continue
        if kind == 'backend':
            module = value.partition(':')[0]
            if not all(part.isidentifier() for part in value.replace(':', '.', 1).split('.')):
                gaps[name].append(Gap('unknown', value, location))
                continue
            target = modules.get(module.partition('.')[0])
            if module not in modules:
                gaps[name].append(Gap('unknown', value, location))
            kind = 'build'
        elif kind == 'import':
            try:
                module = resolve_name(value, package)
            except ImportError:
                module = value
            top = module.partition('.')[0]
            if top in sys.stdlib_module_names:
                continue
            target = modules.get(top)
            if not target or module not in modules:
                reason = 'unknown' if value.startswith(('.', 'amoeba_')) else 'external'
                gaps[name].append(Gap(reason, value, location))
        else:
            match = re.match(r'\s*([\w.-]+)', value)
            target = _canonical(match[1]) if match else ''
            if target not in ids:
                reason = 'unknown' if not target or target.startswith('amoeba-') else 'external'
                gaps[name].append(Gap(reason, value, location))
        if target in ids and target != name:
            attributes = (('类别', EDGE_KINDS.index(kind)),)
            edges.append(Edge(len(edges), ids[name], ids[target], 0, origin(location), attributes))

    graph = Graph(tuple(vertices), tuple(edges), tuple(sources))
    for name, items in gaps.items():
        for gap in items:
            if gap.kind == 'missing':
                digest.update(f'\0{name}:{Path(gap.span.source).relative_to(packages)}'.encode())
    return PackageGraph(graph, digest.hexdigest(), ids, {k: tuple(v) for k, v in gaps.items()})


ROOTS = {'kernel': 'amoeba-core', 'sdk': 'amoeba-sdk'}
PLUGINS = {'frontend': 'amoeba-frontend', 'python': 'amoeba-python',
           'lean': 'amoeba-lean', 'mermaid': 'amoeba-mermaid'}


def check_packages(packages: Path) -> dict:
    """Check static dependencies using the tool environment, not the subject's imports."""
    import amoeba_core
    from amoeba_session import capture

    observed = package_graph(packages)
    ids = observed.ids
    library = Path(amoeba_core.__file__).with_name('graph.al')
    snapshot = capture(library)
    analysis = snapshot.analysis('查依赖')
    if analysis.diagnostics:
        raise ValueError(analysis.diagnostics)

    def query(source, target, complete):
        args = (observed.graph, ids[source], ids[target], complete)
        run = amoeba_core.simulate(analysis, '查依赖', args, ())
        if run.error:
            raise ValueError(run.error)
        return run.result

    def incomplete(gap):
        return gap.kind == 'missing' or (
            gap.kind == 'unknown' and gap.name == gap.span.source and Path(gap.name).name == 'pyproject.toml')

    missing = {name for name, gaps in observed.gaps.items() if any(map(incomplete, gaps))}
    uncertain = {name for name, gaps in observed.gaps.items()
                 if any(g.kind in ('dynamic', 'unknown') for g in gaps)}
    checks = []
    for source in ROOTS.values():
        blockers = set(missing)
        for name in sorted(uncertain - missing):
            if name == source or query(source, name, False)['可达']:
                blockers.add(name)
        for target in PLUGINS.values():
            result = query(source, target, not blockers)
            status = 'unknown'
            if result['有效'] and result['可达']:
                status = 'direct' if result['直连'] else 'indirect'
            elif result['有效'] and result['无直连'] and result['不可达']:
                status = 'pass'
            checks.append({'source': source, 'target': target, 'blockers': sorted(blockers),
                           'status': status, 'evidence': result})

    statuses = {item['status'] for item in checks}
    status = 'violation' if statuses & {'direct', 'indirect'} else (
        'pass' if statuses == {'pass'} else 'unknown')
    return {
        'status': status, 'checks': checks, 'scope': PACKAGES, 'edge_kinds': EDGE_KINDS,
        'observation': asdict(observed),
        'rule': {'version': 'no-plugin-path/v1', 'roots': ROOTS.copy(), 'forbidden': PLUGINS.copy()},
        'analysis': {'source': str(library), 'version': snapshot.version, 'entry': '查依赖',
                     'tools': ['amoeba_session.capture', 'amoeba_core.simulate']},
        'boundary': '仅查所列包声明和非测试 Python 静态导入；外部依赖不回流，未覆盖隐式执行。'
                    '不可达包的动态或未知出口（含 CLI）只列缺口。',
    }


if __name__ == '__main__':
    report = check_packages(Path('packages'))
    print(json.dumps(report, ensure_ascii=False))
    sys.exit(0 if report['status'] == 'pass' else 1)
