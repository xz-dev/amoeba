"""Source-backed reading aids for a single draft. No execution or rewrite authority."""

from collections import defaultdict
from dataclasses import asdict, fields
from itertools import combinations

from amoeba_sdk import (
    Analysis,
    Assign,
    Call,
    Field,
    For,
    Function,
    Name,
    Readonly,
    Record,
    Return,
)

from .dataflow import data_flow
from .flow import program_flow


def _reach(starts, edges):
    seen = set()
    pending = list(starts)
    while pending:
        node = pending.pop()
        if node not in seen:
            seen.add(node)
            pending.extend(edges.get(node, ()))
    return seen


def _inside(child, parent):
    return parent.start <= child.start and child.end <= parent.end


def _nodes(node):
    if isinstance(node, tuple):
        for item in node:
            yield from _nodes(item)
    elif hasattr(node, 'span'):
        yield node
        if isinstance(node, Record):
            for key, value in node.fields:
                if key is not value:
                    yield from _nodes(key)
                yield from _nodes(value)
            return
        for field in fields(node):
            yield from _nodes(getattr(node, field.name))


def _class(fn, bindings, gaps):
    # The frontend creates the record first, then its closures, then returns the same receiver.
    match fn.body:
        case (Assign(target=Name(name='this') as receiver, value=Record() as record) as create,
              *methods, Return(value=result) as end) if result is receiver:
            if not (create.span == record.span == end.span and _inside(create.span, fn.span)):
                return
        case _:
            return
    if not all(isinstance(m, Function) for m in methods):
        return
    method_names = {m.name for m in methods}
    method_spans = {m.span for m in methods}
    # The frontend installs each method as (key, key), not a source reference.
    initializers = tuple(value for key, value in record.fields if value is not key)
    for n in _nodes((initializers, *methods)):
        if isinstance(n, Name) and bindings.get(n.span) in method_spans:
            gaps.append({'reason': 'method_binding_not_expanded', 'span': asdict(n.span)})
    accesses, cards = {}, []
    for method in methods:
        reads, writes = set(), set()
        sites = []
        body = list(_nodes(method.body))
        nested = [n.span for n in body if isinstance(n, Function)]
        gaps.extend({'reason': 'nested_closure', 'span': asdict(s)} for s in nested)
        nodes = [n for n in body if not any(_inside(n.span, s) for s in nested)]
        targets = {id(n.target) for n in nodes if isinstance(n, Assign)}
        direct = set()
        for n in nodes:
            if not isinstance(n, Field):
                continue
            if isinstance(n.owner, Name) and bindings.get(n.owner.span) == receiver.span:
                direct.add(id(n.owner))
                if n.name in method_names:
                    gaps.append({'reason': 'method_binding_not_expanded', 'span': asdict(n.span)})
                    continue
                write = id(n) in targets
                (writes if write else reads).add(n.name)
                sites.append({'field': n.name, 'write': write, 'span': asdict(n.span)})
            else:
                gaps.append({'reason': 'indirect_field', 'span': asdict(n.span)})
        for n in nodes:
            if isinstance(n, Name) and bindings.get(n.span) == receiver.span and id(n) not in direct:
                gaps.append({'reason': 'receiver_alias', 'span': asdict(n.span)})
            if isinstance(n, Readonly):
                gaps.append({'reason': 'readonly_freeze_not_expanded', 'span': asdict(n.span)})
            if isinstance(n, Call):
                gaps.append({'reason': 'method_call_not_expanded', 'span': asdict(n.span)})
        accesses[method.name] = reads, writes
        cards.append({'name': method.name, 'span': asdict(method.span), 'reads': sorted(reads),
                      'writes': sorted(writes), 'sites': sites})
    neighbors = defaultdict(set)
    links = []
    for a, b in combinations(accesses, 2):
        ar, aw = accesses[a]
        br, bw = accesses[b]
        shared = (aw & (br | bw)) | (ar & bw)
        if shared:
            links.append({'methods': [a, b], 'fields': sorted(shared)})
            neighbors[a].add(b)
            neighbors[b].add(a)
    groups = []
    remaining = set(accesses)
    while remaining:
        group = _reach([min(remaining)], neighbors)
        groups.append(sorted(group))
        remaining -= group
    # Source gaps precede flow gaps: creating a method normally captures the receiver.
    local = [g for g in gaps if fn.span.start <= g['span']['start'] and g['span']['end'] <= fn.span.end]
    return {'name': fn.name, 'span': asdict(fn.span), 'methods': cards, 'links': links,
            'groups': groups, 'gaps': local, 'candidate': not local and len(groups) > 1}


def _arguments(call):
    return [{'key': call.keys[i].name if call.keys else None,
             'key_span': asdict(call.keys[i].span) if call.keys else None, 'span': asdict(arg.span)}
            for i, arg in enumerate(call.args)]


def _forward(fn, call, bindings):
    if len(fn.body) != 1 or not isinstance(fn.body[0], Return) or fn.body[0].value is not call:
        return False
    return (not fn.result_type and not any(fn.param_types)
            and len(call.keys) == len(call.args) == len(fn.params)
            and all(isinstance(arg, Name) for arg in call.args)
            and {bindings.get(arg.span) for arg in call.args} == {p.span for p in fn.params})


def _uses(info, owners, bindings, gaps):
    top = {id(fn): fn for fn in info.program.functions}
    users, callers = defaultdict(list), defaultdict(set)
    blocked = set()
    calls, forward = [], []
    for site in info.calls:
        owner, target, call = site.owner, site.target, site.call
        if id(target) not in top or site.dynamic:
            reason = 'external' if site.effect else 'unknown_call'
            gaps.append({'reason': reason, 'span': asdict(call.span)})
            if id(owner) in top:
                blocked.add(owner.name)
            continue
        users[id(target)].append({'caller': owner.name, 'owner_span': asdict(owner.span),
                                  'span': asdict(call.span), 'kind': 'call'})
        if id(owner) not in top:
            blocked.add(target.name)
            continue
        callers[target.name].add(owner.name)
        edge = {'caller': owner.name, 'target': target.name, 'span': asdict(call.span),
                'arguments': _arguments(call)}
        calls.append(edge)
        if _forward(owner, call, bindings):
            forward.append({**edge, 'mapping': {key.name: arg.name for key, arg in zip(call.keys, call.args)}})
    for ref, fn in info.function_uses:
        owner = min((f for f in owners if _inside(ref.span, f.span)), key=lambda f: f.span.end - f.span.start)
        users[id(fn)].append({'caller': owner.name, 'owner_span': asdict(owner.span),
                              'span': asdict(ref.span), 'kind': 'value'})
        gaps.append({'reason': 'escaped_function', 'span': asdict(ref.span), 'target': fn.name})
        blocked.add(fn.name)
    for hole in info.holes:
        if id(hole.owner) in top:
            blocked.add(hole.function)
        gaps.append({'reason': 'explicit_hole', 'span': asdict(hole.span)})
    definitions = []
    recursive = set()
    for fn in top.values():
        upstream = _reach(callers[fn.name], callers)
        if fn.name in upstream:
            recursive.add(fn.name)
            blocked.add(fn.name)
        definitions.append({'name': fn.name, 'span': asdict(fn.span), 'users': users[id(fn)],
                            'callers': sorted(upstream)})
    exclusive = defaultdict(set)
    for target, parents in callers.items():
        if len(parents) == 1 and target not in blocked:
            parent, = parents
            if parent not in blocked:
                exclusive[parent].add(target)
    regions = [{'entry': name, 'members': sorted(_reach([name], exclusive) - {name})}
               for name in exclusive if not any(name in group for group in exclusive.values())]
    return definitions, calls, [edge for edge in forward if edge['caller'] not in recursive], regions


def _exits(info, gaps):
    """Shared predecessor tables; control prefixes overapproximate guards, not feasible paths."""
    roots = info.program.functions
    flow = program_flow(info, roots)
    data = data_flow(info, roots)
    points = []
    controls = flow.control_points
    offset = len(controls)
    by_frame = defaultdict(list)
    control_in, data_in, guards = defaultdict(list), defaultdict(list), defaultdict(list)
    for graph, kinds, base, incoming in ((flow.control, flow.control_edges, 0, control_in),
                                         (data.graph, data.edge_kinds, offset, data_in)):
        for edge, kind in zip(graph.edges, kinds, strict=True):
            if kind not in ('alias', 'may_alias'):
                incoming[base + edge.target].append(base + edge.source)
    for i, p in enumerate((*controls, *data.points)):
        owner = p.definition if i < offset else p.owner
        point = {'entry': p.entry.name, 'owner': owner.name, 'kind': p.kind, 'span': asdict(p.span),
                 'context': [asdict(s.call.span) for s in p.context], 'reason': p.reason}
        if i >= offset:
            point['name'] = p.name
            by_frame[id(p.entry), tuple(map(id, p.context))].append(i)
        if p.reason and p.kind in ('unknown', 'unknown_write', 'unknown_alias', 'reference', 'resume'):
            gaps.append({'point': i, 'reason': p.reason})
        points.append(point)
    sequences = {n.span: n.sequence.span for n in _nodes(roots) if isinstance(n, For)}
    unknown_sites = {}
    exits = []
    for i, p in enumerate(controls):
        if p.kind not in ('branch', 'loop', 'assign', 'readonly', 'return', 'event', 'failure', 'unknown',
                          'reference', 'resume'):
            continue
        seeds = []
        frame = id(p.entry), tuple(map(id, p.context))
        if p.kind in ('unknown', 'reference', 'resume', 'failure'):
            unknown_sites[frame, p.span] = i
        for j in by_frame[frame]:
            q = data.points[j - offset]
            if p.kind == 'loop':
                if q.span == sequences.get(p.span) or (q.name == 'condition' and q.span == p.span):
                    seeds.append(j)
            elif p.kind == 'return':
                if q.kind == 'return' and q.span == p.span:
                    seeds.append(j)
            elif p.kind == 'event' or p.reason in ('external_failure', 'unknown_failure'):
                if q.kind == 'actual' and q.site is p.site:
                    seeds.append(j)
            elif p.reason != 'missing_return' and _inside(q.span, p.span):
                seeds.append(j)
        if p.kind in ('branch', 'loop'):
            guards[i] = seeds
        elif p.kind != 'resume' or p.reason:
            exits.append({'kind': {'assign': 'write', 'readonly': 'write', 'reference': 'unknown',
                                   'resume': 'unknown'}.get(p.kind, p.kind), 'point': i, 'data': seeds})
    for j, q in enumerate(data.points, offset):
        if q.kind in ('unknown', 'unknown_write'):
            frame = id(q.entry), tuple(map(id, q.context))
            control = unknown_sites.get((frame, q.span))
            exits.append({'kind': q.kind, 'point': j, 'data': [j], 'control': control})
    for i, point in enumerate(points):
        point['predecessors'] = control_in[i] if i < offset else data_in[i]
        if i in guards:
            point['guard_data'] = guards[i]
    for item in exits:
        start = item.get('control', item['point'])
        control = _reach([start], control_in) if start is not None else set()
        sources = _reach(item['data'] + [j for i in control for j in guards.get(i, ())], data_in)
        item['inputs'] = sorted(j for j in sources if points[j]['kind'] == 'formal' and not points[j]['context'])
        item['definitions'] = sorted({points[j]['owner'] for j in sources | control})
    return exits, points


def boundaries(info: Analysis) -> dict:
    """Analyze all top-level entries of the supplied complete, authorized draft."""
    program = info.program
    if (not program.functions or info.diagnostics or program.imports or program.initialization_only
            or program.variables or len({f.name for f in program.functions}) != len(program.functions)):
        raise ValueError('expected one complete diagnostic-free draft without imports or file variables')
    source = program.functions[0].span.source
    if program.root not in (None, source) or any(n.span.source != source for n in _nodes(
            (program.functions, program.effects, program.type_aliases, program.requirements))):
        raise ValueError('mixed sources')
    nodes = list(_nodes(program.functions))
    owners = {id(n): n for n in nodes if isinstance(n, Function)}
    top = {id(fn) for fn in program.functions}
    if ({id(n) for n in nodes if isinstance(n, Call)} != {id(site.call) for site in info.calls}
            or any(id(site.owner) not in owners or site.target is not None and id(site.target) not in top
                   for site in info.calls)
            or any(id(fn) not in top for _, fn in info.function_uses)):
        raise ValueError('incomplete analysis or out-of-scope definition')
    bindings = dict(info.bindings)
    gaps = [{'reason': 'contract_checks_not_expanded', 'span': asdict(fn.span)}
            for fn in program.annotated_functions()]
    definitions, calls, forward, regions = _uses(info, owners.values(), bindings, gaps)
    classes = [card for fn in program.functions if (card := _class(fn, bindings, gaps))]
    exits, points = _exits(info, gaps)
    return {'version': info.environment.version, 'definitions': definitions, 'calls': calls,
            'forward': forward, 'regions': regions, 'classes': classes, 'exits': exits,
            'points': points, 'gaps': gaps}
