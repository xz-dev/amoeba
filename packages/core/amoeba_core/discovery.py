"""Finite observations of entries and isolated, straight-line expression slices."""

from copy import deepcopy
from dataclasses import asdict, replace
from functools import cache
from itertools import combinations, permutations, product

from amoeba_sdk import (
    Analysis,
    Assign,
    Binary,
    Call,
    Field,
    For,
    Function,
    If,
    Name,
    Not,
    Record,
    Return,
    Sequence,
    While,
)

from amoeba_core import analyze

from .simulation import simulate


def _walk(expr, *, strict):
    yield expr
    match expr:
        case Binary():
            children = (expr.left,) if strict and expr.operator in ('and', 'or') else (expr.left, expr.right)
        case Call():
            children = expr.args
        case Field():
            children = (expr.owner,)
        case Not():
            children = (expr.operand,)
        case Record():
            children = (value for _, value in expr.fields)
        case Sequence():
            children = expr.items
        case _:
            return
    for child in children:
        yield from _walk(child, strict=strict)


def _references(expr):
    for node in _walk(expr, strict=False):
        if isinstance(node, Name):
            yield node.name
        elif isinstance(node, Call):
            yield node.name.partition('.')[0]


def _has_local_definition(body):
    # Definitions are predeclared even after a return.
    return any(isinstance(stmt, Function) or
               isinstance(stmt, (If, While, For)) and _has_local_definition(stmt.body)
               for stmt in body)


def _fragments(fn):
    locals_ = {}
    for stmt in fn.body:
        if not isinstance(stmt, (Assign, Return)):
            break
        for expr in _walk(stmt.value, strict=True):
            if not isinstance(expr, (Binary, Call)):
                continue
            needed = set(_references(expr))
            prefix = []
            for name, line in reversed(locals_.items()):
                if name in needed:
                    prefix.append(line)
                    needed.remove(name)
                    needed.update(_references(line.value))
            if isinstance(stmt, Return) and expr is stmt.value and len(prefix) == len(locals_):
                continue  # The entire body is already observed as an entry.
            params = tuple(p for p in fn.params if p.name in needed)
            if params:
                yield Function(expr.span, '@fragment', params, (*reversed(prefix), Return(expr.span, expr)))
        if (isinstance(stmt, Return) or not isinstance(stmt.target, Name)
                or stmt.target.name in locals_ or stmt.target.name in {p.name for p in fn.params}):
            break
        locals_[stmt.target.name] = stmt


# Only concrete language failures count as answers. New simulator stops default to gaps.
_FAILURES = {'underflow', 'expected_nat', 'expected_bool', 'expected_sequence', 'readonly',
             'parameter_type', 'return_type', 'missing_return', 'private_member', 'not_callable',
             'uninitialized_variable', 'uninitialized_capture'}
# Binding can emit these same codes before execution, without a stop context.
_RUNTIME_FAILURES = {'unresolved_field', 'unknown_argument', 'missing_argument', 'arity_mismatch'}


def _is_operation(value):
    # The simulator exposes only a name, indistinguishable from a record of this shape.
    return value.keys() == {'operation'} and isinstance(value['operation'], str)


def _has_operation(value):
    if isinstance(value, dict):
        return _is_operation(value) or any(_has_operation(item) for item in value.values())
    return isinstance(value, (list, tuple)) and any(_has_operation(item) for item in value)


def _observe(run):
    events = [{'name': event.name, 'keys': [k.name for k in event.keys],
               'args': event.args, 'response': event.response} for event in run.events]
    observation = {'events': events}
    if run.pending or run.unchecked or run.supplements:
        return observation, 'incomplete'
    error = run.error.code if run.error else None
    if error and error not in _FAILURES and not (error in _RUNTIME_FAILURES and (run.stop_context or run.events)):
        return observation, error
    observation.update(result=run.result, failure=error, remaining=run.remaining)
    return observation, 'operation_projection' if _has_operation(observation) else None


def _simulation_spans(run):
    stop = run.pending or run.error
    spans = {'events': [asdict(event.span) for event in run.events],
             'stop': {'code': stop.code, 'span': asdict(stop.span)} if stop else None}
    if run.event_contexts:
        spans['event_contexts'] = [[asdict(span) for span in context] for context in run.event_contexts]
    if run.stop_context:
        spans['stop_context'] = [asdict(span) for span in run.stop_context]
    return spans


def _value_differs(a, b):
    if type(a) is not type(b):  # In particular, True is not 1.
        return True
    if isinstance(a, dict):
        if _is_operation(a) and _is_operation(b):
            return False
        return tuple(a) != tuple(b) or any(_value_differs(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)):
        return len(a) != len(b) or any(_value_differs(u, v) for u, v in zip(a, b))
    return a != b


def _differs(x, y):
    if 'remaining' in x and 'remaining' in y:
        return _value_differs(x, y)
    if any(_value_differs(a, b) for a, b in zip(x['events'], y['events'])):
        return True
    # Only a completed run rules out another event after its observed prefix.
    return (('remaining' in x and len(x['events']) < len(y['events']))
            or ('remaining' in y and len(y['events']) < len(x['events'])))


def compare_runs(before, after) -> dict:
    """Compare two simulations; a gap need not hide a known conflict."""
    x, gx = _observe(before)
    y, gy = _observe(after)
    return {'before': x, 'after': y,
            'different': _differs(x, y), 'gaps': [gx, gy],
            'simulation_spans': [_simulation_spans(before), _simulation_spans(after)]}


def _pairs(parts):
    for left, right in combinations(range(len(parts)), 2):
        a, b = parts[left], parts[right]
        if a['owner'] == b['owner'] or len(a['keys']) != len(b['keys']):
            continue
        for order in permutations(range(len(a['keys']))):
            mapping = {key: a['keys'][i] for key, i in zip(b['keys'], order, strict=True)}
            yield {'left': left, 'right': right, 'mapping': mapping}, order


def _rows(domain, streams, order):
    for values in product(domain, repeat=len(order)):
        other = tuple(values[i] for i in order)
        for stream in streams:
            yield values, other, stream


def discover(info: Analysis, *, domain: tuple[int, ...], streams: tuple[str, ...],
             budget: int, steps: int = 1000) -> dict:
    """Charge one unit per simulation and one per mapped row (including cache hits)."""
    program = info.program
    sources = {item.span.source for item in (*program.functions, *program.type_aliases,
                                             *program.effects, *program.requirements) if item.span}
    if (info.diagnostics or not program.functions or program.imports or program.initialization_only
            or program.variables or len(sources) != 1 or program.root not in sources | {None}):
        raise ValueError('expected a clean single-source program without imports or file variables')
    if (not isinstance(domain, tuple) or not domain or any(type(x) is not int or x < 0 for x in domain)
            or not isinstance(streams, tuple) or not streams
            or any(not isinstance(s, str) or set(s) - set('TSD') for s in streams)
            or type(budget) is not int or budget < 0 or type(steps) is not int or steps <= 0):
        raise ValueError('expected natural inputs, TSD streams, nonnegative budget and positive steps')

    parts, functions = [], []
    report = {'version': info.environment.version, 'domain': domain, 'streams': streams, 'steps': steps,
              'budget': budget, 'spent': 0, 'simulations': 0, 'checked': 0, 'parts': parts, 'matches': [],
              'differences': [], 'gaps': [], 'skipped_slices': [],
              'scope': 'distinct owners, equal arity; parameter-dependent Binary/Call in strict '
                       'straight-line prefix, single-assignment dependencies only; isolated slices do not '
                       'establish reachability in their enclosing contexts',
              'order': 'part combinations, right-to-left permutations, domain product, streams'}

    def add(owner, fn, kind):
        parts.append({'owner': owner, 'kind': kind, 'span': asdict(fn.span), 'keys': [p.name for p in fn.params],
                      'dependencies': [asdict(s.span) for s in fn.body[:-1]] if kind == 'fragment' else []})
        functions.append(fn)

    for fn in program.functions:
        add(fn.name, fn, 'entry')
    dynamic = {id(site.owner) for site in info.calls if site.dynamic}
    for fn in program.functions:
        local = _has_local_definition(fn.body)
        if local or id(fn) in dynamic:
            report['skipped_slices'].append({'owner': fn.name, 'span': asdict(fn.span),
                                             'reason': 'local_definition' if local else 'dynamic_call'})
            continue
        for fragment in _fragments(fn):
            add(fn.name, fragment, 'fragment')

    @cache
    def analysis(index):
        if parts[index]['kind'] == 'entry':
            return info
        # Bind fresh AST identities; never introduce a call or definition into the original graph.
        trial = replace(program, functions=(*program.functions, deepcopy(functions[index])))
        return analyze(trial, info.environment)

    entries = {fn.name: i for i, fn in enumerate(program.functions)}
    entry_differences = {}

    @cache
    def witnesses(left, right, keys):
        # Entry pairs precede their slices. Index checked refutations once per key subset.
        index = {}
        for witness in entry_differences.get((left, right), ()):
            projection = tuple(witness['mapping'][key] for key in keys)
            index.setdefault(projection, witness)
        return index

    def outer(a, b, mapping):
        left, right = entries[a['owner']], entries[b['owner']]
        if left > right:
            left, right = right, left
            mapping = {v: k for k, v in mapping.items()}
        result = {'left': left, 'right': right, 'outer_status': 'not_compared'}
        if len(parts[left]['keys']) == len(parts[right]['keys']):
            keys = tuple(sorted(mapping))
            witness = witnesses(left, right, keys).get(tuple(mapping[key] for key in keys))
            if witness:
                result.update(outer_status='counterexample', difference=witness)
            else:
                result['outer_status'] = 'no_counterexample'
        return result

    observations = {}
    for pair, order in _pairs(parts):
        left, right = pair['left'], pair['right']
        a, b = parts[left], parts[right]
        difference = gap = None
        rows = len(domain) ** len(order) * len(streams)
        for row, (values, other, stream) in enumerate(_rows(domain, streams, order)):
            calls = ((left, values, stream), (right, other, stream))
            cost = 1 + sum(call not in observations for call in calls)
            if report['spent'] + cost > budget:
                report['gaps'].append(dict(pair, reason='budget', next_row=row, rows=rows,
                                           unchecked='this row and all later work'))
                if gap:
                    report['gaps'].append(gap)
                return report
            report['spent'] += cost
            report['simulations'] += cost - 1
            report['checked'] += 1
            for call in calls:
                if call not in observations:
                    index, args, _ = call
                    trial = analysis(index)
                    run = simulate(trial, functions[index].name, args, stream, max_steps=steps,
                                   collect_context=True)
                    observations[call] = _observe(run), _simulation_spans(run)
            ((x, gx), sx), ((y, gy), sy) = (observations[call] for call in calls)
            if gx or gy:
                if not gap:
                    gap = dict(pair, row=row, reason=[gx, gy], count=0, simulation_spans=[sx, sy])
                gap['count'] += 1
            if difference is None and _differs(x, y):
                difference = dict(pair, row=row, stream=stream,
                                  inputs=[dict(zip(a['keys'], values)), dict(zip(b['keys'], other))],
                                  observations=[x, y], sources=[a['span'], b['span']], simulation_spans=[sx, sy])
                report['differences'].append(difference)
                if b['kind'] == 'entry':
                    entry_differences.setdefault((left, right), []).append(difference)
        if gap:
            report['gaps'].append(gap)
        elif difference is None:
            if b['kind'] == 'fragment':
                pair['outer'] = outer(a, b, pair['mapping'])
            report['matches'].append(dict(pair, rows=rows))
    return report
