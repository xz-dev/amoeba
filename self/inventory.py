"""Inventory this project's source, setuptools builds, wheels and entry points as data."""

import argparse
import ast
import json
import sys
import tomllib
from collections import Counter, defaultdict
from hashlib import sha256
from importlib.util import resolve_name
from pathlib import Path, PurePosixPath

from tests.inventory.check_inventory import MODULES

from .wheel_inputs import read_entries, read_wheel

# The old wheel checklist supplies expectations, never the discovery boundary.
PLUGINS = {'amoeba-example-python': 'python', 'amoeba-example-c': 'c'}
ENTRIES = {
    'amoeba-tools': {('console_scripts', 'amoeba', 'amoeba_tools:main')},
    'amoeba-core': {('amoeba.services', 'analyze', 'amoeba_core:analyze')},
    'amoeba-frontend': {('amoeba.readers', 'factory', 'amoeba_frontend:read_document'),
                        ('amoeba.parsers', 'parse', 'amoeba_frontend:parse')},
    'amoeba-cli': {('amoeba.tools', 'default', 'amoeba_cli:command'),
                   ('amoeba.readers', 'scoped', 'amoeba_language:read_document')},
    'amoeba-example-c': {('amoeba.derived', 'same', 'personal_c:read_personal')},
    'amoeba-example-python': {('amoeba.readers', 'same', 'personal_python:read_personal'),
                              ('amoeba.readers', 'plain', 'personal_python:read')},
}
SCRIPTS = {
    'self/inventory.py': 'inventory',
    'self/navigation.py': 'dependency navigation',
    'self/collect.py': 'explicit self probes',
    'self/index.py': 'project index',
    'self/wheel_inputs.py': 'inventory',
    'self/package_graph.py': 'architecture',
    'tests/inventory/check_inventory.py': 'inventory',
    'tests/isolated.sh': 'build',
    'tests/toolchain/upgrade.sh': 'installation',
    'tests/toolchain/dialects/documents.sh': 'plugin build',
    'tests/toolchain/dialects/run.sh': 'plugin verification',
    'tests/toolchain/mermaid/run.sh': 'target setup',
    'tests/cross_target/emitted_graph.py': 'target checks',
    'tests/proofs/Audit.lean': 'target checks',
    'packages/mermaid/tests/check.mjs': 'target checks',
    'tests/toolchain/pages/check.py': 'evidence checks',
    'tests/toolchain/protocol/check.py': 'evidence checks',
    'examples/dialects/neovim.lua': 'lsp client',
    'examples/graph/authorization.py': 'graph analysis',
    'examples/graph/discover.py': 'discovery',
    'examples/graph/export.py': 'graph export',
    'examples/graph/partition.py': 'discovery',
    'examples/graph/trials.py': 'candidate checks',
    'examples/pages/compare.py': 'evidence comparison',
    'examples/protocol/compare.py': 'evidence comparison',
    'examples/program/orders.py': 'program transformation',
    'examples/reports/evidence.py': 'evidence comparison',
    'examples/retry/layers.py': 'effect analysis',
    'examples/retry/response_codes.py': 'protocol checks',
}
FIXTURES = {
    'self/response_cursor.al', 'self/response_cursor_personal.al', 'self/indent.al', 'self/verdict.al', 'self/fragment.al', 'self/rules.al', 'self/blocks.al', 'self/scoped.al', 'self/reading.al', 'self/transform.al', 'self/question.al',
    'self/project_reader.al', 'self/binding.al',
    'examples/dialects/choose.py', 'examples/dialects/choose.c', 'examples/pages/snapshot.c',
    'tests/toolchain/inventory/fragment_sample.py', 'tests/toolchain/inventory/layout_sample.py',
    'tests/proofs/Expected.lean', 'tests/proofs/Retry.lean', 'tests/toolchain/lean/Invalid.lean',
    'tests/toolchain/lean/Smoke.lean', 'tests/toolchain/dialects/editor.lua', 'tests/toolchain/mermaid/smoke.mjs',
}


def _read(root, relative):
    parts = PurePosixPath(relative)
    if parts.is_absolute() or '..' in parts.parts or str(parts) != relative or '\\' in relative:
        raise ValueError(f'不是相对文件：{relative}')
    path = root
    if root.is_symlink():
        raise ValueError(f'不能沿链接读取：{root}')
    for part in parts.parts:
        path = path / part
        if path.is_symlink():
            raise ValueError(f'不能沿链接读取：{path}')
    return path.read_bytes() if path.is_file() else None


def _files(root):
    if root.is_symlink() or not root.is_dir():
        raise ValueError(f'缺少目录或目录为链接：{root}')
    for directory, children, files in root.walk(on_error=_raise):
        children.sort()
        for name in sorted(files):
            path = directory / name
            if path.is_symlink():
                raise ValueError(f'不能沿链接清点：{path}')
            if not (directory.name == '__pycache__' and path.suffix == '.pyc'):
                yield path.relative_to(root).as_posix()


def _raise(error):
    raise error


def _digest(data):
    return sha256(data).hexdigest() if data is not None else None


def _test_fixture(path, root):
    if path.suffix != '.py' or not path.name.startswith('test_'):
        return False
    if path.parts[0] not in ('tests', 'examples') and path.parts[2:3] != ('tests',):
        return False
    tree = ast.parse(_read(root, str(path)), filename=str(path))
    return any(isinstance(node, ast.ClassDef) and any(ast.unparse(base) in ('TestCase', 'unittest.TestCase')
                                                    for base in node.bases) for node in tree.body)


def _source_files(root, excluded):
    folders = ('packages', 'self', 'tests', 'examples')
    for path in sorted(root.iterdir()):
        if path.name.startswith('.') or path.name in (*folders, 'docs', 'PLAN', 'openspec', 'skills', 'ameodapy', 'LICENSE'):
            continue
        if path.is_symlink() or path.is_dir():
            raise ValueError(f'未归类的项目根路径：{path.name}')
        if path.suffix not in ('.md', '.txt'):
            yield path.name
    for folder in folders:
        for relative in _files(root / folder):
            name = folder + '/' + relative
            path = PurePosixPath(name)
            if name in SCRIPTS:
                yield name
            elif name in FIXTURES or _test_fixture(path, root):
                excluded[name] = '独立测试、手写预期或示例输入'
            elif folder == 'examples' and path.suffix in ('.al', '.awk'):
                excluded[name] = '被分析的原件或示例程序，不是工具实现'
            elif path.name == 'pyproject.toml':
                yield name
            elif path.suffix in ('.md', '.json', '.txt', '.lock') or path.name == 'lean-toolchain':
                excluded[name] = '文档、数据或依赖清单'
            else:
                yield name


def _used_fixtures(root, sources, excluded, issues):
    # A name or folder cannot exempt an implementation imported by a tool.
    fixtures = {p[:-3].removesuffix('/__init__').replace('/', '.'): p for p in excluded if p.endswith('.py')}
    pending = sorted(p for p in sources if p.endswith('.py'))
    for path in pending:
        parent = path.rpartition('/')[0].replace('/', '.')
        nodes = list(ast.walk(ast.parse(_read(root, path), filename=path)))
        loaders = {'__import__', 'import_module'}
        for node in nodes:
            if isinstance(node, ast.ImportFrom) and node.module in ('builtins', 'importlib'):
                loaders.update(a.asname for a in node.names if a.name in loaders and a.asname)
        for node in nodes:
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = resolve_name('.' * node.level + (node.module or ''), parent)
                names = [base, *(f'{base}.{alias.name}' for alias in node.names)]
            elif isinstance(node, ast.Call) and (
                    isinstance(node.func, ast.Name) and node.func.id in loaders
                    or isinstance(node.func, ast.Attribute) and node.func.attr in loaders):
                arg = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == 'name'), None)
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    names = [resolve_name(arg.value, parent)]
                elif (path in ('packages/cli/amoeba_cli.py', 'packages/cli/amoeba_recheck.py')
                      and isinstance(arg, ast.Subscript) and isinstance(arg.value, ast.Name) and arg.value.id == 'TARGETS'):
                    continue  # All target distributions are required, independent of runtime selection.
                else:
                    issues.append(['unresolved_dynamic_import', path, node.lineno])
                    continue
            else:
                continue
            for name in names:
                for key in (name, parent + '.' + name):
                    if key in fixtures:
                        dependency = fixtures.pop(key)
                        pending.append(dependency)
                        yield path, dependency


def _build_files(build, dialects, stages, modules, issues):
    # A generated helper might exist only in SOURCES.txt or build/lib, even
    # in a project nobody has registered yet.
    found = defaultdict(set)
    for base in (build / 'packages', dialects):
        for stage in sorted(base.iterdir()):
            if stage.is_symlink():
                raise ValueError(f'不能沿链接清点：{stage}')
            owner = stages.get(stage)
            if base == dialects and not owner and not (
                    (stage / 'pyproject.toml').exists() or (stage / 'build').exists() or any(stage.glob('*.egg-info'))):
                continue
            if not stage.is_dir():
                issues.append(['unknown_build_file', stage.name])
                continue
            if not owner:
                issues.append(['unknown_build', stage.name])
            for file in _files(stage):
                if file == 'pyproject.toml':
                    continue
                if file.endswith('.egg-info/SOURCES.txt'):
                    if not owner or file != owner.replace('-', '_') + '.egg-info/SOURCES.txt':
                        issues.append(['unexpected_manifest', stage.name, file])
                        for item in _read(stage, file).decode().splitlines():
                            if item != 'pyproject.toml' and '.egg-info/' not in item:
                                found[stage].add(item)
                elif file.startswith('build/lib/'):
                    found[stage].add(file.removeprefix('build/lib/'))
                elif '.egg-info/' not in file or file.endswith(('.py', '.al')):
                    found[stage].add(file)
            if not owner:
                for member in sorted(found[stage]):
                    modules[f'build:{stage.name}/{member}'] = {
                        'status': 'unclassified', 'staged': _digest(_read(stage, member)),
                        'built': _digest(_read(stage, 'build/lib/' + member))}
    return found


def _entries(project):
    groups = dict(project.get('entry-points', {}))
    for key, group in [('scripts', 'console_scripts'), ('gui-scripts', 'gui_scripts')]:
        if key in project:
            if group in groups:
                raise ValueError(f'重复入口组：{group}')
            groups[group] = project[key]
    return sorted((group, name, value) for group, items in groups.items() for name, value in items.items())


def _launcher(build, dialects, issues):
    # The launcher is generated independently of the wheel's Python modules.
    # Record each installed variant, not a path guessed from the active interpreter.
    variants = {}
    for root, names in ((build, ('tools', 'python', 'lean', 'mermaid', 'joint')), (dialects, ('env', 'derived'))):
        for name in names:
            data = _read(root, f'{name}/bin/amoeba')
            variants[name] = _digest(data)
            if not data:
                issues.append(['missing_launcher', name])
                continue
            tree = ast.parse(data)
            targets = [(n.level, n.module, alias.name, alias.asname or alias.name)
                       for n in tree.body if isinstance(n, ast.ImportFrom) for alias in n.names]
            guard = tree.body[-1] if tree.body else None
            if (targets != [(0, 'amoeba_tools', 'main', 'main')] or not isinstance(guard, ast.If)
                    or ast.unparse(guard.test) != "__name__ == '__main__'"
                    or ast.unparse(guard.body[-1]) != 'sys.exit(main())'):
                issues.append(['launcher_target', name])
    return {'role': 'installed command', 'status': 'unmodeled', 'variants': variants,
            'generated_from': 'packages/tools/pyproject.toml:project.scripts.amoeba',
            'entries': [('console_scripts', 'amoeba', 'amoeba_tools:main')]}


def inventory(root: Path, build: Path, dialects: Path) -> dict:
    """Keep absent and unexpected inputs in the report. Do not load the subject."""
    for directory in (root, build, dialects, build / 'packages'):
        if directory.is_symlink() or not directory.is_dir():
            raise ValueError(f'缺少实际目录：{directory}')
    issues, excluded, configurations, modules = [], {}, {}, {}
    expected = {m.source: m.entries for m in MODULES.values()}
    expected.update(SCRIPTS)
    expected.update({f'examples/dialects/personal_{lang}.py': 'read_personal, emit' for lang in PLUGINS.values()})
    folders = {name.replace('_', '-'): 'packages/' + name.removeprefix('amoeba_') for name, _ in MODULES}
    folders.update({name: f'examples/dialects/{lang}' for name, lang in PLUGINS.items()})
    manifests = {folder + '/pyproject.toml' for folder in folders.values()}
    sources = set(_source_files(root, excluded))
    for user, path in _used_fixtures(root, sources, excluded, issues):
        issues.append(['production_import', user, path])
        excluded.pop(path, None)
        sources.add(path)
    stages = {dialects / PLUGINS[name] if name in PLUGINS else build / folder: name
              for name, folder in folders.items()}
    staged = _build_files(build, dialects, stages, modules, issues)
    wheels = defaultdict(list)
    for stage in (build, dialects):
        for filename in _files(stage / 'dist'):
            if filename.endswith('.whl'):
                wheel = read_wheel(stage / 'dist' / filename)
                wheels[wheel['name']].append(wheel)
                if (stage == dialects) != (wheel['name'] in PLUGINS):
                    issues.append(['wrong_distribution_set', filename])
            elif filename != '.gitignore':
                issues.append(['unknown_artifact', filename])
    for name in sorted(set(wheels) - folders.keys()):
        issues.append(['unknown_distribution', name])
        for wheel in wheels[name]:
            for member, digest in wheel['members'].items():
                modules[f'{name}:{member}'] = {'wheel': digest, 'status': 'unclassified'}

    for path in sorted((sources | expected.keys()) - manifests):
        digest = _digest(_read(root, path))
        if digest is None:
            issues.append(['missing_source', path])
        if path not in expected:
            issues.append(['unclassified', path])
        modules[path] = {'source': digest, 'role': expected.get(path), 'entries': [],
                         'status': 'unmodeled' if path in expected else 'unclassified'}
        if path in SCRIPTS:
            modules[path]['checkout'] = _digest(_read(build, path))
            if digest != modules[path]['checkout']:
                issues.append(['stale_script', path])

    imported, commands = {}, {}
    for stage, name in sorted(stages.items()):
        folder = folders[name]
        manifest = folder + '/pyproject.toml'
        original = _read(root, manifest)
        plugin = name in PLUGINS
        prefix = 'examples/dialects/' if plugin else folder + '/'
        if not original or original != _read(stage, 'pyproject.toml'):
            issues.append(['missing_or_stale_manifest', manifest])
        config = tomllib.loads((original or b'').decode())
        project = config.get('project', {})
        if project.get('name') != name or config.get('build-system', {}).get('build-backend') != 'setuptools.build_meta':
            issues.append(['unsupported_build', manifest])
        options = config.get('tool', {}).get('setuptools', {})
        if project.get('dynamic') or set(options) - {'py-modules', 'package-data'}:
            issues.append(['unsupported_build_configuration', manifest])
        declared = {module.replace('.', '/') + '.py' for module in options.get('py-modules', [])}
        for package, resources in options.get('package-data', {}).items():
            declared.update(package.replace('.', '/') + '/' + item for item in resources)
        metadata = name.replace('-', '_') + '.egg-info/'
        raw = _read(stage, metadata + 'SOURCES.txt')
        lines = (raw or b'').decode().splitlines()
        if lines.count('pyproject.toml') != 1 or any(n != 1 for n in Counter(lines).values()):
            issues.append(['missing_or_duplicate_build_input', name])
        inputs = {p for p in lines if p != 'pyproject.toml' and (
            not p.startswith(metadata) or p.endswith(('.py', '.al')))}
        if (stage / 'build').is_symlink():
            raise ValueError(f'不能沿链接清点：{stage / "build"}')
        library = set(_files(stage / 'build/lib')) if (stage / 'build/lib').is_dir() else set()
        if len(wheels[name]) != 1:
            issues.append(['wheel_count', name, len(wheels[name])])
        entries = _entries(project)
        if set(entries) != ENTRIES.get(name, set()):
            issues.append(['entry_set_changed', name])
        built_entries = read_entries((_read(stage, metadata + 'entry_points.txt') or b'').decode())
        if built_entries != entries:
            issues.append(['build_entries', name])
        optional = project.get('optional-dependencies', {})
        requirements = list(project.get('dependencies', []))
        requirements.extend(f'{dep}; extra == "{extra}"' for extra, deps in optional.items() for dep in deps)
        configurations[name] = {'manifest': manifest, 'source': _digest(original), 'version': project.get('version'),
                                'optional': optional, 'entries': entries, 'inputs': _digest(raw),
                                'requires': sorted(requirements), 'wheels': [w['sha256'] for w in wheels[name]],
                                'build': config.get('build-system')}
        for dep in (*requirements, *config.get('build-system', {}).get('requires', [])):
            if not dep.startswith('amoeba-'):
                excluded[f'dependency:{dep}'] = '外部依赖，只核声明和版本要求，不计入一方实现'
        members = {}
        for wheel in wheels[name]:
            if (project.get('version') != wheel['version'] or sorted(optional) != wheel['extras']
                    or sorted(requirements) != wheel['requires'] or entries != wheel['entries']):
                issues.append(['wheel_metadata', name])
            members.update(wheel['members'])
            entries = sorted(set(entries) | set(wheel['entries']))
        configurations[name]['build_entries'] = built_entries
        configurations[name]['wheel_entries'] = [w['entries'] for w in wheels[name]]
        entries = sorted(set(entries) | set(built_entries))
        candidates = {p.removeprefix(prefix) for p in modules if p.startswith(prefix) and p not in SCRIPTS
                      and (not plugin or p == prefix + f'personal_{PLUGINS[name]}.py')}
        by_path = defaultdict(list)
        packaged = candidates | declared | inputs | staged[stage] | members.keys()
        for group, command, target in entries:
            module, _, attr = target.partition(':')
            stem = module.replace('.', '/')
            path = stem + '/__init__.py' if stem + '/__init__.py' in packaged else stem + '.py'
            by_path[path].append((group, command, target))
            source = _read(root, prefix + path)
            if not source or not any(isinstance(node, ast.FunctionDef) and node.name == attr
                                     for node in ast.parse(source).body):
                issues.append(['unresolved_entry', name, group, command, target])
            if group in ('console_scripts', 'gui_scripts') and commands.setdefault(command, name) != name:
                issues.append(['duplicate_command', command])
        for member in sorted(packaged | by_path.keys()):
            path = prefix + member
            if (path in excluded or path in SCRIPTS) and member not in declared | library | members.keys() | by_path.keys():
                continue
            if path in excluded or path not in expected or path in SCRIPTS:
                excluded.pop(path, None)
                issues.append(['unclassified_member', name, member])
            row = modules.setdefault(path, {'source': _digest(_read(root, path)), 'entries': [],
                                            'status': 'unclassified'})
            if 'distribution' in row:
                issues.append(['duplicate_owner', path, row['distribution'], name])
                row = modules[f'{name}:{path}'] = {'source': row['source'], 'status': 'unclassified'}
            row.update(distribution=name, entries=by_path[member], member=member, build_input=member in inputs,
                       staged=_digest(_read(stage, member)), built=_digest(_read(stage, 'build/lib/' + member)),
                       wheel=members.get(member), generated_from=None)
            if not row.get('source') or member not in inputs or member not in library or member not in members:
                issues.append(['incomplete_module', name, member])
            elif len({row[k] for k in ('source', 'staged', 'built', 'wheel')}) != 1:
                issues.append(['content_mismatch', name, member])
            if member.endswith('.py'):
                mod = member[:-3].removesuffix('/__init__').replace('/', '.')
                if imported.setdefault(mod, (name, path)) != (name, path):
                    issues.append(['duplicate_import', mod])
    if not modules:
        issues.append(['empty_inventory'])
    modules['generated:bin/amoeba'] = _launcher(build, dialects, issues)
    log = _read(build, 'build.log')
    toolchain = log.decode().splitlines()[:2] if log else []
    if len(toolchain) != 2 or not toolchain[0].startswith('uv '):
        issues.append(['missing_build_versions', 'build.log'])
    report = {'toolchain': toolchain, 'configurations': configurations, 'modules': modules,
              'excluded': excluded, 'issues': sorted(issues),
              'status': 'incomplete' if issues else 'unmodeled'}
    report['version'] = sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build', type=Path)
    parser.add_argument('dialects', type=Path)
    parser.add_argument('--root', type=Path, default=Path('.'))
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    try:
        result = inventory(args.root, args.build, args.dialects)
    except (OSError, ValueError, SyntaxError, TypeError, AttributeError, ImportError) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    else:
        print(f"{result['version']} · {len(result['modules'])} 个模块候选，尚未核验模型")
        for key, row in result['modules'].items():
            print(row['status'], key)
        for issue in result['issues']:
            print(*issue)
    sys.exit(2 if result['issues'] else 1)
