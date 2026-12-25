"""Explicit host snapshots. No project code is run while capturing or binding."""

from contextlib import contextmanager
from dataclasses import asdict, dataclass, field, replace
from hashlib import sha256
import json
from multiprocessing import Pipe
from multiprocessing.connection import Connection
from pathlib import Path
from subprocess import DEVNULL, Popen, TimeoutExpired
import sys
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread
from uuid import uuid4
from types import MappingProxyType
from typing import Mapping

import amoeba_frontend
import lark
from amoeba_cli import _boundary, _read_file, _read_program, _resolve_import
from amoeba_core import InputRequest, Supplement, analyze, inquire, simulate, type_references
from amoeba_sdk import Analysis, Environment


def _tool_version():
    modules = {__name__, amoeba_frontend.__name__, _read_program.__module__, Environment.__module__,
               analyze.__module__, inquire.__module__, simulate.__module__, type_references.__module__}
    hashes = {name: sha256(Path(sys.modules[name].__file__).read_bytes()).hexdigest()
              for name in modules}
    return sha256(json.dumps((sys.version, lark.__version__, hashes), sort_keys=True).encode()).hexdigest()


# The already-loaded tools, not future replacements at the same paths.
_TOOLS = _tool_version()


@dataclass(frozen=True)
class Snapshot:
    root: Path
    source: Path
    environment: Environment
    tools: str
    sources: frozenset[Path]
    language_files: tuple[Path, ...]
    artifacts: tuple[Path, ...]
    _files: Mapping[Path, bytes]
    _targets: Mapping[tuple[Path, str], Path]
    _aliases: Mapping[Path, Path]
    _entry: Path
    _late: tuple[Path, ...]

    @property
    def version(self) -> str:
        return self.environment.version

    def read(self, path: Path) -> bytes:
        """Read a pinned path without consulting the workspace, even for symlinks."""
        name = self.root / path
        return self._files[self._aliases.get(name, name)]

    def with_source(self, content: bytes) -> 'Snapshot':
        """Try a replacement at the original location, never follow a new import."""
        if content == self.read(self.source):
            return self
        _, imports, errors = amoeba_frontend.index_source(content.decode('utf-8'), str(self.source))
        if errors:
            raise ValueError(errors)
        for item in imports:
            if (self.source, item.path) not in self._targets:
                raise ValueError(f'工作稿引用了原题未固定的导入：{item.path}')
        version = sha256(self.version.encode() + b'\0' + content).hexdigest()
        return replace(self, environment=replace(self.environment, version=version),
                       _files=MappingProxyType({**self._files, self.source: content}))

    def analysis(self, entry: str | None = None, *, source: Path | None = None,
                 lookups: list[dict] | None = None) -> Analysis:
        """Analyze an entry or, if omitted, all definitions in the source's explicit import closure.

        Optionally append each indexed name search, including empty candidate lists.
        """
        return self._analyze(entry, source, lookups, direct=False)

    def _analyze(self, entry, source, lookups, *, direct):
        path = self.source if source is None else self.root / source
        path = self._aliases.get(path, path)
        if path not in self.sources:
            raise KeyError(path)

        def resolve(parent, item):
            return str(self._targets[parent, item.path])

        program, errors, _ = _read_program(path, path, entry, self.read, resolve,
                                           lookups=lookups, direct=direct, initialize=not direct,
                                           externals=self.environment.externals)
        info = analyze(program, self.environment)
        return replace(info, diagnostics=errors + info.diagnostics) if errors else info

    def direct_calls(self, entry: str, *, source: Path | None = None) -> dict:
        """Report only the entry's call sites. Bound means a declaration, not an execution."""
        lookups = []
        info = self._analyze(entry, source, lookups, direct=True)
        root = info.program.root
        imports = {i.name.name: i.target for i in info.program.imports if i.span.source == root}
        try:
            owner = info.definition(entry)
        except LookupError:
            owner = None
        sites = [s for s in info.calls if s.owner is owner]
        # No lookup was requested for a mere value reference or a nested function's calls.
        spans = {s.call.span for s in sites}
        spans.update(key.span for s in sites for key in s.call.keys)
        if owner:
            spans.update(param.span for param in owner.params)
        diagnostics = [d for d in info.diagnostics if not owner or d.span.source != root
                       or not owner.span.start < d.span.start < owner.span.end or d.span in spans]
        conflicts = {(d.span.source, d.message) for d in diagnostics if d.code == 'duplicate_definition'}
        calls = []
        for site in sites:
            if (root, entry) in conflicts:
                break
            call = site.call
            head, _, member = call.name.partition('.')
            target = None
            if site.dynamic:
                status = 'dynamic'
            elif (root, head) in conflicts or (imports.get(head), member or head) in conflicts:
                status = 'ambiguous'
            elif site.target is not None:
                status = 'bound'
                fn = site.target
                target = dict(source=fn.span.source, start=fn.span.start, name=fn.name)
            elif site.effect is not None:
                status = 'external'
            else:
                status = 'unresolved'
            calls.append(dict(name=call.name, start=call.span.start, end=call.span.end,
                              status=status, target=target))
        errors = [asdict(d) for d in diagnostics]
        if owner is None and not errors:
            errors.append(dict(code='missing_entry', message=entry))
        return dict(entry=entry, source=root, version=self.version, tools=self.tools,
                    environment=dict(externals=sorted(self.environment.externals),
                                     fields=sorted(self.environment.fields)),
                    lookups=lookups, calls=calls, diagnostics=errors,
                    implementations='not_expanded')


def capture(source: Path, *, root=None, externals=(), timeout_field=None,
            language_files=(), artifacts=(), late=(), _fixed_root=None) -> Snapshot:
    """Pin the explicit import closure and selected extra files. Do not scan directories."""
    entry = Path(source).absolute()
    root, source = _boundary(entry, Path(root) if root is not None else None)
    if _fixed_root is not None and root != _fixed_root:
        raise OSError('project root changed; start a separate snapshot')
    files = {}
    targets = {}
    aliases = {entry: source}

    def pin(path):
        if path not in files:
            files[path] = _read_file(path)
        return files[path]

    def selected(paths):
        result = []
        for path in paths:
            resolved = (root / path).resolve(strict=True)
            if not resolved.is_relative_to(root):
                raise OSError(f'输入文件不在项目根目录 {root} 内')
            aliases[root / path] = resolved
            pin(resolved)
            result.append(root / path)
        return tuple(result)

    language_files = selected(language_files)
    artifacts = selected(artifacts)
    late = selected(late)
    pending = [source, *(aliases[p] for p in late)]
    sources = set()
    for path in pending:
        if path in sources:
            continue
        sources.add(path)
        # Only headers and boundaries are needed to freeze imports, not their bodies.
        _, imports, errors = amoeba_frontend.index_source(pin(path).decode('utf-8'), str(path))
        if errors:
            raise ValueError(errors)
        for item in imports:
            target = _resolve_import(path, item, root)
            targets[path, item.path] = target
            aliases[path.parent / item.path] = target
            pending.append(target)

    externals = frozenset(externals)
    manifest = dict(root=str(root), entry=str(entry), late=list(map(str, late)), tools=_TOOLS,
                    sources=sorted(map(str, sources)), language=list(map(str, language_files)),
                    artifacts=list(map(str, artifacts)), externals=sorted(externals), timeout=timeout_field,
                    imports=sorted((str(p), ref, str(t)) for (p, ref), t in targets.items()),
                    aliases={str(p): str(t) for p, t in aliases.items()},
                    files={str(p): sha256(data).hexdigest() for p, data in files.items()})
    version = sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    fields = frozenset() if timeout_field is None else frozenset({timeout_field})
    return Snapshot(root, source, Environment(version, externals, fields), _TOOLS, frozenset(sources),
                    language_files, artifacts, MappingProxyType(files), MappingProxyType(targets),
                    MappingProxyType(aliases), entry, late)


# Do not inherit sys.path or re-import the launching script. Project inputs are data.
_BOOT = '''
import importlib.util, sys
for name, path in zip(sys.argv[2::2], sys.argv[3::2], strict=True):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
module._serve(int(sys.argv[1]))
'''


@dataclass(frozen=True)
class Pause:
    run_id: str
    version: str
    sequence: int
    request: InputRequest


_active: Snapshot


def _serve(fd):
    global _active
    with Connection(fd) as channel:
        channel.send(_TOOLS)
        _active, run_id = channel.recv()
        sequence = 0

        def wait_for_input(request):
            nonlocal sequence
            sequence += 1
            point = Pause(run_id, _active.version, sequence, request)
            channel.send(point)
            while True:
                action, args = channel.recv()
                if action == 'resume' and args[:2] == (run_id, point.sequence):
                    return args[2]
                channel.send(ValueError('inactive request'))

        while True:
            try:
                action, args = channel.recv()
                if action == 'read':
                    result = _active.read(*args)
                elif action in ('inquire', 'trace', 'begin'):
                    entry, source, inputs, responses = args
                    lookups = [] if action == 'trace' else None
                    info = _active.analysis(entry, source=source, lookups=lookups)
                    result = inquire(info, entry, args=inputs, responses=responses,
                                     on_input=wait_for_input if action == 'begin' else None)
                    if lookups is not None:
                        result = result, lookups
                else:
                    raise ValueError('inactive request')
            except EOFError:
                return
            except (KeyError, ValueError) as error:
                result = error
            channel.send(result)


@dataclass(frozen=True)
class Notice:
    run_id: str
    version: str
    checked: tuple[Path, ...]
    changes: Mapping[Path, str]
    observed: tuple[tuple[Path, Path | None, str | None], ...]
    limit: str = '仅复查固定输入；未检查未选入的文件及新引入的依赖。运行仍使用原版，可手动载入。'


class ConfirmationRequired(ValueError):
    """The notice did not cover every candidate input or the candidate changed."""
    def __init__(self, candidate):
        self.version = candidate.version
        self.files = tuple(candidate._aliases)
        super().__init__(f'candidate inputs changed; confirm version {self.version}')


@dataclass
class Run:
    snapshot: Snapshot
    pid: int
    run_id: str
    _host: Connection
    _waiting: Pause | None = field(default=None, init=False)
    _lock: Lock = field(default_factory=Lock, init=False)

    def recheck(self) -> Notice:
        """Read the workspace in the parent, never through the running evaluator."""
        if self._host.closed:
            raise RuntimeError('run has ended')
        snap = self.snapshot
        changes = {}
        observed = []
        for path, pinned in snap._aliases.items():
            current = digest = None
            try:
                current = path.resolve(strict=True)
                if not current.is_relative_to(snap.root):
                    changes[path] = 'outside_root'
                elif current != pinned:
                    changes[path] = 'retargeted'
                else:
                    content = _read_file(current)
                    digest = sha256(content).hexdigest()
                    if content != snap._files[pinned]:
                        changes[path] = 'modified'
            except FileNotFoundError:
                changes[path] = 'deleted'
            except (OSError, RuntimeError):
                changes[path] = 'unreadable'
            observed.append((path, current, digest))
        return Notice(self.run_id, snap.version, tuple(snap._aliases), MappingProxyType(changes),
                      tuple(observed))

    @contextmanager
    def watch(self, notify, *, interval=0.5):
        """Report content changes, not timestamps. Manual checks do not require this watcher."""
        if interval <= 0:
            raise ValueError('expected positive interval')
        stop = Event()

        def poll():
            previous = None
            while not self._host.closed and not stop.wait(interval):
                notice = self.recheck()
                if notice != previous and (notice.changes or previous is not None):
                    notify(notice)
                previous = notice

        thread = Thread(target=poll, daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join()

    def load(self, entry: str, notice: Notice, *, confirm=None) -> Snapshot:
        """Check a new candidate without touching the old stack or running the entry."""
        if self.recheck() != notice:
            raise ValueError('workspace changed or notice belongs to another run; recheck first')
        snap = self.snapshot

        def candidate_snapshot():
            return capture(snap._entry, root=snap.root, _fixed_root=snap.root,
                           externals=snap.environment.externals,
                           timeout_field=next(iter(snap.environment.fields), None), late=snap._late,
                           language_files=snap.language_files, artifacts=snap.artifacts)

        candidate = candidate_snapshot()
        # The workspace can change and change back between two rechecks.
        covered = set(notice.observed)
        unexpected = any((name, path, sha256(candidate.read(path)).hexdigest()) not in covered
                         for name, path in candidate._aliases.items())
        if (unexpected or confirm is not None) and confirm != candidate.version:
            raise ConfirmationRequired(candidate)
        with start(candidate) as isolated:
            ready = isolated.inquire(entry)
            if ready.status == 'error':
                raise ValueError((ready.location, ready.gap, ready.basis))
        current = candidate_snapshot()
        if current.version != candidate.version:
            raise ConfirmationRequired(current)
        if self.recheck() != notice:
            raise ValueError('workspace changed while loading; recheck first')
        return candidate

    def _request(self, action, *args):
        with self._lock:
            if self._host.closed:
                raise RuntimeError('run has ended')
            if action == 'resume':
                point, answer = args
                if point is None or point is not self._waiting:
                    raise ValueError('inactive request')
                args = point.run_id, point.sequence, answer
            elif self._waiting is not None:
                raise RuntimeError('reply to or leave the active request first')
            self._host.send((action, args))
            result = self._host.recv()
            self._waiting = result if isinstance(result, Pause) else None
            if isinstance(result, Exception):
                raise result
            return result

    def inquire(self, entry, *, source=None, args=None, responses=(), lookups=None, reuse=None):
        """Only batch questions opt into reuse. A live request never enters the cache."""
        if reuse is not None:
            return reuse.inquire(self, entry, source=source, args=args, responses=responses, lookups=lookups)
        inputs = None if args is None else tuple(args)
        if lookups is not None:
            answer, searched = self._request('trace', entry, source, inputs, tuple(responses))
            lookups.extend(searched)
            return answer
        return self._request('inquire', entry, source, inputs, tuple(responses))

    def begin(self, entry, *, args, responses=(), source=None):
        """Evaluate until completion or a missing input, keeping the live stack in the host."""
        return self._request('begin', entry, source, tuple(args), tuple(responses))

    def reply(self, point: Pause, value, *, origin: str):
        point.request.validate(value, origin)
        answer = Supplement(point.run_id, point.sequence, origin, value, point.request.operation,
                            point.request.span, point.request.call_span, point.request.number)
        return self._request('resume', point, answer)

    def leave(self, point: Pause):
        return self._request('resume', point, None)

    def read(self, path: Path) -> bytes:
        return self._request('read', path)


@contextmanager
def start(snapshot: Snapshot):
    """Start an isolated host without evaluating the entry or executing supplied files."""
    if snapshot.tools != _TOOLS or snapshot.tools != _tool_version():
        raise RuntimeError('tool version changed before the run started')
    tools = ('lark', 'amoeba_sdk', 'amoeba_core', 'amoeba_frontend', 'amoeba_cli', __name__)
    paths = [arg for name in tools for arg in (name, sys.modules[name].__file__)]
    parent, child = Pipe()
    # -B stops writes, not reads of stale timestamp-based bytecode beside the tools.
    with parent, child, TemporaryDirectory(dir='/var/tmp') as isolated:
        fd = child.fileno()
        process = Popen([sys.executable, '-IBS', '-X', f'pycache_prefix={isolated}',
                         '-c', _BOOT, str(fd), *paths],
                        cwd=isolated, pass_fds=(fd,), stdin=DEVNULL)
        child.close()
        try:
            if not parent.poll(10) or parent.recv() != snapshot.tools:
                raise RuntimeError('child tool version differs from snapshot')
            run_id = uuid4().hex
            frozen = replace(snapshot, _files=dict(snapshot._files), _targets=dict(snapshot._targets),
                             _aliases=dict(snapshot._aliases))
            parent.send((frozen, run_id))
            yield Run(snapshot, process.pid, run_id, parent)
        finally:
            parent.close()
            try:
                process.wait(timeout=2)
            except TimeoutExpired:
                process.kill()
                process.wait()
