"""CLI adapters for process-local reuse."""

from collections import defaultdict, deque
from dataclasses import replace
from hashlib import sha256
from importlib import import_module
from pathlib import Path

from amoeba_tools import TARGETS
from amoeba_tools.recheck import Rechecks as BaseRechecks
from amoeba_tools.recheck import ReuseMismatch as ReuseMismatch  # noqa: PLC0414 - public re-export


def supported(roots, reasons):
    """Least positive closure. Each alternative requires all of its premises."""
    known = set(roots)
    pending = deque(known)
    readers = defaultdict(list)
    for conclusion, alternatives in reasons.items():
        for premises in alternatives:
            missing = set(premises)
            if not missing:
                raise ValueError('空推导不能替代外部依据')
            for premise in missing:
                readers[premise].append((conclusion, missing))
    while pending:
        premise = pending.popleft()
        for conclusion, missing in readers[premise]:
            missing.discard(premise)
            if not missing and conclusion not in known:
                known.add(conclusion)
                pending.append(conclusion)
    return known


def check_consumer(contract, routes, observed, *, complete):
    """Check a finite Boolean consumer against independent business answers on named routes."""
    if not (isinstance(routes, dict) and all(isinstance(table, dict)
                                             for table in (contract, observed, *routes.values()))):
        raise ValueError('请分别给出旧约定、各路线的编码表和新判断')
    if type(complete) is not bool or any(type(v) is not bool and v is not None
                                         for table in (contract, observed) for v in table.values()):
        raise ValueError('判断须为布尔值，未知用 None；另说明是否穷尽')
    gaps, failures, rows = [], [], []
    if not complete or not routes or not contract:
        gaps.append(dict(reason='incomplete_scope'))
    by_code = defaultdict(list)
    for route, mapping in routes.items():
        if not isinstance(route, str) or not route.strip():
            raise ValueError('请给出可回查的路线名')
        for event in dict.fromkeys((*contract, *mapping)):
            code = mapping.get(event)
            if code is not None and (not isinstance(code, str) or not code.strip()):
                raise ValueError('编码须为非空文本，未知用 None')
            expected = contract.get(event)
            answer = observed.get(code) if code is not None else None
            row = dict(route=route, event=event, code=code, expected=expected, actual=answer)
            rows.append(row)
            if code is None or expected is None:
                gaps.append(dict(reason='missing_correspondence', row=row))
                continue
            # A cross-route witness must not hide a merge on the same route.
            for other in by_code[code]:
                if expected != other['expected']:
                    reason = 'lossy_merge' if route == other['route'] else 'route_conflict'
                    failures.append(dict(reason=reason, code=code, left=other, right=row))
            by_code[code].append(row)
            if answer is None:
                gaps.append(dict(reason='missing_observation', row=row))
            elif answer != expected:
                failures.append(dict(reason='changed_decision', row=row))
    status = 'pending' if gaps else 'supported'
    return dict(status='counterexample' if failures else status, rows=rows, failures=failures, gaps=gaps)


def _slice(snapshot, info, lookups):
    # Rebind first, including negative searches. Keep spans: events and diagnostics use them.
    extras = tuple((p, snapshot._aliases[p], sha256(snapshot.read(p)).digest())
                   for p in (*snapshot.language_files, *snapshot.artifacts))
    return (snapshot.tools, snapshot.root, snapshot.language_files, snapshot.artifacts, extras,
            replace(info.environment, version=''), info.program, info.diagnostics, lookups)


class Rechecks(BaseRechecks):
    def inquire(self, run, entry, *, source=None, args=None, responses=(), lookups=None):
        if run._waiting is not None or run._host.closed:
            raise RuntimeError('请使用空闲且活动的运行')
        values = None if args is None else tuple(args)
        inputs = tuple(responses)
        searches = []
        info = run.snapshot.analysis(entry, source=source, lookups=searches)
        if lookups is not None:
            lookups.extend(searches)
        dependencies = (_slice(run.snapshot, info, searches), entry, values, inputs)

        def cold():
            answer = run.inquire(entry, source=source, args=values, responses=inputs)
            # Keep calls and bindings in one object graph: Analysis.callee uses object identity.
            bound = answer.dependencies
            return replace(answer, dependencies=replace(bound, environment=replace(bound.environment, version='')))

        answer = self.compute('inquiry', dependencies, cold)
        return replace(answer, dependencies=replace(answer.dependencies, environment=info.environment))

    def observe(self, run, case, checker, observe):
        lookups = []
        info = run.snapshot.analysis(case['entry'], lookups=lookups)
        dependencies = (_slice(run.snapshot, info, lookups), case, checker)

        def cold():
            observation = observe(run, case)
            observation.pop('version')
            return observation

        result = self.compute('replay', dependencies, cold)
        return dict(result, version=run.snapshot.version)

    def generate(self, snapshot, target, entry, **options):
        """Generate in memory. Never execute a generated artifact or load a project plugin."""
        backend = import_module(TARGETS[target])
        lookups = []
        info = snapshot.analysis(entry, lookups=lookups)
        version = sha256(Path(backend.__file__).read_bytes()).hexdigest()
        dependencies = (_slice(snapshot, info, lookups), entry, backend.__name__, version, options)
        return self.compute(f'generate:{target}', dependencies, lambda: backend.generate(info, entry, **options))
