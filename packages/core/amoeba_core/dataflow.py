"""Static reaching definitions and possible sharing, not observations or path proofs."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from amoeba_sdk import (
    Analysis,
    Assign,
    Binary,
    Call,
    CallSite,
    Clone,
    Edge,
    Effect,
    Field,
    For,
    Function,
    Graph,
    Hole,
    If,
    Literal,
    Name,
    Not,
    Readonly,
    Record,
    Return,
    Sequence,
    Span,
    Variable,
    Vertex,
    While,
)

from .flow import program_flow

POINT_KINDS = (
    'formal', 'actual', 'return', 'result', 'read', 'write', 'field_read', 'field_write',
    'value', 'record', 'sequence', 'clone', 'unknown', 'unknown_write', 'unknown_alias',
)
EDGE_KINDS = (
    'reads', 'writes', 'operand', 'argument', 'binds', 'returns', 'receiver', 'clone',
    'may_write', 'alias', 'may_alias',
)


@dataclass(frozen=True)
class Point:
    kind: str
    span: Span
    entry: Function
    owner: Function | Variable | Effect
    context: tuple[CallSite, ...]
    name: str = ''
    reason: str = ''
    site: CallSite | None = None


@dataclass(frozen=True)
class DataFlow:
    """Dense IDs index points and edge_kinds. Only alias/may_alias are sharing edges."""
    version: str
    graph: Graph
    points: tuple[Point, ...]
    edge_kinds: tuple[str, ...]


class _Graph:
    def __init__(self, analysis, control):
        self.captures = {id(fn): names for fn, names in analysis.closure_bindings}
        self.closures = {}
        self.containers = {}
        self.field_updates = {}
        self.modules = {(imp.span.source, imp.name.name) for imp in analysis.program.imports if imp.qualified}
        self.variables = {id(u.reference): u.target for u in analysis.variable_uses}
        self.sites = {(id(s.owner), id(s.call)): s for s in analysis.calls}
        self.steps = {(id(p.entry), tuple(map(id, p.context)), p.kind, p.span): p
                      for p in control.control_points}
        self.ids = {}
        self.points = []
        self.edges = {}
        self.objects = defaultdict(set)
        self.maybe_scalar = set()
        self.in_loop = False
        self.summary_objects = set()
        self.loop_origins = {}

    def allocate(self, obj):
        self.objects[obj].add(obj)
        if self.in_loop:
            self.summary_objects.add(obj)

    def link(self, source, target, kind):
        self.edges[source, target, kind] = None

    def transfer(self, sources, target, kind):
        for source in sorted(sources):
            self.link(source, target, kind)
            if not self.objects[source] or source in self.maybe_scalar:
                self.maybe_scalar.add(target)
            if self.objects[source]:
                self.objects[target].update(self.objects[source])
                self.link(source, target, 'alias')
        return target

    def finish(self, version):
        vertices = tuple(Vertex(i, (i,), (('类别', POINT_KINDS.index(p.kind)),))
                         for i, p in enumerate(self.points))
        edges = tuple(Edge(i, s, t, 0, (s, t), (('类别', EDGE_KINDS.index(k)),))
                      for i, (s, t, k) in enumerate(self.edges))
        graph = Graph(vertices, edges, tuple(p.span for p in self.points))
        return DataFlow(version, graph, tuple(self.points), tuple(k for _, _, k in self.edges))


_FROZEN = ('frozen', None)


class _Exit(Exception):
    """No normal successor in this block."""


class _Frame:
    def __init__(self, graph, entry, owner, state, context=()):
        self.g, self.entry, self.owner = graph, entry, owner
        self.context, self.state = context, state
        self.path = id(entry), tuple(map(id, context))
        self.scope = self.path, id(owner)
        self.exits = []

    def step(self, kind, node):
        return self.g.steps.get((*self.path, kind, node.span))

    def point(self, kind, node, name='', reason='', site=None, origin=None):
        key = self.scope, kind, id(node), name, id(site), origin
        if key not in self.g.ids:
            self.g.ids[key] = len(self.g.points)
            self.g.points.append(Point(kind, node.span, self.entry, self.owner,
                                       self.context, name, reason, site))
        return self.g.ids[key]

    def location(self, node):
        var = self.g.variables.get(id(node))
        return ('global', id(var)) if var else (self.scope, node.name)

    def unknown(self, node, reason):
        self.point('unknown', node, reason=reason)
        raise _Exit

    def unknown_field(self, node, name):
        unknown = self.point('unknown_alias', node, name, 'unknown_field')
        self.g.allocate(unknown)
        return frozenset({unknown})

    def merge(self, states):
        states = iter(states)
        result = next(states).copy()
        for state in states:
            result[_FROZEN] &= state[_FROZEN]
            # An unwritten input field still has its original value on the other path.
            for key in sorted(k for k in result.keys() ^ state.keys() if isinstance(k[0], int)):
                if self.g.containers.get(key[0]) is not None:
                    continue
                writers = result[key] if key in result else state[key]
                updates = writers & self.g.field_updates.keys()
                if updates:
                    node = self.g.field_updates[min(updates)]
                    result[key] = result.get(key, frozenset()) | self.unknown_field(node, node.name)
            for key, sources in state.items():
                if key != _FROZEN:
                    result[key] = result.get(key, frozenset()) | sources
        return result

    def read(self, node, name, keys, kind='read', origin=None):
        read = self.point(kind, node, name, origin=origin)
        sources = set()
        for key in keys:
            if kind == 'field_read':
                if key not in self.state:
                    self.state[key] = self.unknown_field(node, name)
                sources.update(self.state.get((key[0], '*'), ()))
            sources.update(self.state.get(key, ()))
        for source in sorted(sources):
            if self.g.points[source].kind == 'unknown_write':
                self.g.link(source, read, 'may_write')
                self.g.objects[read].update(self.g.objects[source])
            else:
                self.g.transfer([source], read, 'reads')
        if not sources:
            unknown = self.point('unknown_alias', node, name, 'unknown_source')
            self.g.allocate(unknown)
            self.g.transfer([unknown], read, 'reads')
        return read

    def member(self, node, owner, name, origin=None):
        keys = [(obj, name) for obj in self.g.objects[owner]]
        read = self.read(node, name, keys, 'field_read', origin)
        self.g.link(owner, read, 'receiver')
        return read

    def assign(self, stmt, target, source, kind):
        if not self.step(kind, stmt):
            failure = self.step('failure', target)
            self.unknown(target, failure.reason if failure else 'unreachable_assignment')
        self.write(target, source)

    def write(self, node, source):
        if isinstance(node, Field) and id(node) not in self.g.variables:
            receiver = self.value(node.owner)
            objects = self.g.objects[receiver]
            if not objects:
                self.unknown(node, 'unknown_receiver')
            if objects <= self.state[_FROZEN]:
                self.unknown(node, 'readonly')
            write = self.point('field_write', node, node.name)
            self.g.field_updates[write] = node
            self.g.link(receiver, write, 'receiver')
            for obj in objects - self.state[_FROZEN]:
                key = obj, node.name
                weak = len(objects) > 1 or obj in self.g.summary_objects
                if weak and key not in self.state:
                    self.state[key] = self.unknown_field(node, node.name)
                old = self.state[key] if weak else frozenset()
                self.state[key] = old | {write}
        else:
            write = self.point('write', node, node.name)
            self.state[self.location(node)] = frozenset({write})
        self.g.transfer([source], write, 'writes')

    def freeze(self, source):
        pending = [source]
        while pending:
            writer = pending.pop()
            objects = self.g.objects[writer]
            if len(objects) != 1 or writer in self.g.maybe_scalar:
                continue
            obj, = objects
            if obj in self.state[_FROZEN] or obj in self.g.summary_objects:
                continue
            self.state[_FROZEN] |= {obj}
            if (obj, '*') in self.state:
                continue
            for (root, name), writers in self.state.items():
                if root == obj and (len(writers) == 1 or name == '[]'):
                    pending.extend(writers)

    def reachable(self, sources, consumer=None):
        objects = set()
        pending = list(sources)
        while pending:
            for obj in self.g.objects[pending.pop()] - objects:
                objects.add(obj)
                for (root, _), writers in self.state.items():
                    if root == obj:
                        pending.extend(writers)
                        if consumer is not None:
                            # Field contents influence this observation, not the object's identity.
                            for writer in sorted(writers):
                                if any((writer, source, 'may_write') in self.g.edges for source in sources):
                                    continue
                                unknown = self.g.points[writer].kind == 'unknown_write'
                                self.g.link(writer, consumer, 'may_write' if unknown else 'reads')
        return objects

    def opaque(self, site, inputs, reason):
        call = site.call
        write = self.point('unknown_write', call, call.name, reason, site)
        result = self.point('result', call, call.name, 'unknown_return', site)
        for source in inputs:
            self.g.link(source, write, 'argument')
            self.g.link(source, result, 'operand')
        roots = set(inputs)
        for key, writers in self.state.items():
            if key[0] == 'global':
                roots.update(writers)
                self.state[key] = writers | {write}
        objects = self.reachable(roots)
        for obj in sorted(objects):
            key = obj, '*'
            self.state[key] = self.state.get(key, frozenset()) | {write}
            self.g.link(obj, result, 'may_alias')
        for obj in (result, write):
            self.g.allocate(obj)
            self.g.objects[obj].update(objects)
        return result

    def append_sequence(self, site, sequence, item):
        result = self.point('result', site.call, site.call.name, site=site)
        self.g.allocate(result)
        self.g.containers[result] = Sequence
        self.g.link(sequence, result, 'receiver')
        self.g.link(item, result, 'argument')
        # The sequence is new, but the elements still share their original identities.
        self.state[result, '[]'] = self.state.get((result, '[]'), frozenset()) | {item}
        objects = self.g.objects[sequence]
        for obj in objects:
            # Multiple possible receivers do not guarantee any one receiver's elements.
            key = result, '[]' if len(objects) == 1 and obj not in self.g.summary_objects else '*'
            self.state[key] = self.state.get(key, frozenset()) | self.state.get((obj, '[]'), frozenset())
            if (obj, '*') in self.state:
                self.state[result, '*'] = self.state.get((result, '*'), frozenset()) | self.state[obj, '*']
        return result

    def invoke(self, call):
        site = self.g.sites.get((id(self.owner), id(call)))
        step = self.step('call', call)
        if not site or step and step.reason not in ('', 'black_box', 'dynamic_call'):
            self.unknown(call, step.reason if step else 'unbound_call')
        inputs = []
        sequence = None
        if site.dynamic:
            head, *members = call.name.split('.')
            if id(call) in self.g.variables:
                key = self.location(call)
                if (call.span.source, head) in self.g.modules:
                    members = members[1:]
            else:
                key = self.scope, head
            operation = self.read(call, head, [key])
            for index, member in enumerate(members):
                if member == '接上' and index == len(members) - 1:
                    kinds = set()
                    for obj in self.g.objects[operation]:
                        kind = self.g.containers.get(obj)
                        writers = self.state.get((obj, member))
                        # A successful field update rules out a built-in sequence on that path.
                        if kind is None and writers and writers <= self.g.field_updates.keys():
                            kind = Record
                        kinds.add(kind)
                    if kinds == {Sequence}:
                        sequence = operation
                        break
                    if kinds != {Record}:
                        inputs.append(operation)
                operation = self.member(call, operation, member, index)
            objects = self.g.objects[operation]
            if not inputs and objects and all(
                obj not in self.g.summary_objects
                and any((obj, name) not in self.state for name in self.g.closures.get(obj, ()))
                for obj in objects
            ):
                self.unknown(call, 'uninitialized_capture')
            inputs.append(operation)
        target = site.target or site.effect
        params = target.params or () if target else ()
        by_name = {p.name: p for p in params}
        actuals = {}
        for i, arg in enumerate(call.args):
            source = self.value(arg)
            name = call.keys[i].name if call.keys else (params[i].name if i < len(params) else str(i))
            actual = self.point('actual', arg, name, site=site)
            self.g.transfer([source], actual, 'argument')
            inputs.append(actual)
            actuals[name] = actual
        if not step:
            self.unknown(call, 'unreachable_call')
        child = _Frame(self.g, self.entry, target, self.state.copy(), self.context + (site,))
        for name, actual in actuals.items():
            if name in by_name:
                formal = child.point('formal', by_name[name], name, site=site)
                self.g.transfer([actual], formal, 'binds')
                child.state[child.scope, name] = frozenset({formal})
        reference = self.step('reference', call)
        if not site.target or reference:
            if not self.step('resume', call):
                self.unknown(call, step.reason)
            if sequence is not None and len(actuals) == 1:
                return self.append_sequence(site, sequence, next(iter(actuals.values())))
            for actual in actuals.values():
                self.reachable([actual], actual)
            return self.opaque(site, inputs, reference.reason if reference else step.reason)
        if child.block(site.target.body):
            child.point('unknown', site.target, reason='missing_return')
        if not self.step('resume', call) or not child.exits:
            raise _Exit
        self.state = self.merge(state for _, state in child.exits)
        result = self.point('result', call, call.name, site=site)
        return self.g.transfer([v for v, _ in child.exits], result, 'returns')

    def value(self, node):
        failure = self.step('failure', node)
        if failure and failure.reason in ('uninitialized_variable', 'unsupported_expression',
                                          'unresolved_name', 'unresolved_field', 'private_name'):
            self.unknown(node, failure.reason)
        if isinstance(node, Call):
            return self.invoke(node)
        if isinstance(node, Name) or id(node) in self.g.variables:
            return self.read(node, node.name, [self.location(node)])
        if isinstance(node, Field):
            return self.member(node, self.value(node.owner), node.name)
        if isinstance(node, (Record, Sequence)):
            obj = self.point('record' if isinstance(node, Record) else 'sequence', node)
            self.g.allocate(obj)
            self.g.containers[obj] = type(node)
            items = node.fields if isinstance(node, Record) else ((None, v) for v in node.items)
            for key, expr in items:
                source = self.value(expr)
                name = key.name if key else '[]'
                write = self.point('field_write', key or expr, name)
                self.g.transfer([source], write, 'writes')
                self.g.link(write, obj, 'operand')
                self.state[obj, name] = self.state.get((obj, name), frozenset()) | {write}
            return obj
        value = self.point('value', node)
        if isinstance(node, Not):
            self.g.link(self.value(node.operand), value, 'operand')
        elif isinstance(node, Binary):
            self.g.link(self.value(node.left), value, 'operand')
            skipped = self.state.copy() if node.operator in ('and', 'or') else None
            try:
                self.g.link(self.value(node.right), value, 'operand')
            except _Exit:
                if skipped is None:
                    raise
                self.state = skipped
            if skipped is not None:
                self.state = self.merge([skipped, self.state])
        elif not isinstance(node, Literal):
            self.unknown(node, 'unsupported_expression')
        return value

    def clone(self, stmt, source):
        clone = self.point('clone', stmt, stmt.target.name)
        self.g.link(source, clone, 'clone')
        # Allocate before following fields: records can share children or contain cycles.
        copies = {}
        for obj in sorted(self.reachable([source])):
            copy = clone
            if obj not in self.g.objects[source]:
                # Loop back edges reuse the original context-specific allocation, not a chain of copies.
                origin = self.g.loop_origins.get(obj, obj) if self.g.in_loop else obj
                copy = self.point('clone', stmt, reason='nested_snapshot', origin=origin)
                if self.g.in_loop:
                    self.g.loop_origins[copy] = origin
            copies[obj] = copy
            self.g.allocate(copy)
            # A reused snapshot keeps only facts shared by every source, including back edges.
            kind = self.g.containers.get(obj)
            if self.g.containers.setdefault(copy, kind) != kind:
                self.g.containers[copy] = None
            names = self.g.closures.get(obj, ())
            if self.g.closures.setdefault(copy, names) != names:
                self.g.closures[copy] = ()
        fields = [(copies[obj], name, writers) for (obj, name), writers in self.state.items() if obj in copies]
        snapshot = {w: self.g.objects[w].copy() for _, _, writers in fields for w in writers}
        for copy, name, writers in fields:
            key = copy, name
            field = self.point('clone', stmt.target, name, 'field_snapshot', origin=copy)
            for writer in sorted(writers):
                self.g.link(writer, field, 'clone')
                if writer in self.g.maybe_scalar or not snapshot[writer]:
                    self.g.maybe_scalar.add(field)
                self.g.objects[field].update(copies[o] for o in snapshot[writer])
            self.state[key] = self.state.get(key, frozenset()) | {field}
        return clone

    def branch(self, stmt, sequence=None):
        while True:
            before = self.state.copy()
            size = sum(map(len, self.g.objects.values()))
            if sequence is None:
                self.g.link(self.value(stmt.condition), self.point('value', stmt, 'condition'), 'operand')
            skipped = self.state.copy()
            if sequence is not None:
                keys = [(obj, '[]') for obj in self.g.objects[sequence]]
                item = self.read(stmt.item, '[]', keys, 'field_read')
                self.g.link(sequence, item, 'receiver')
                self.write(stmt.item, item)
            continued = self.block(stmt.body)
            if not continued:
                self.state = skipped
                return
            for key in list(self.state):
                if key[0] == self.scope and (key not in skipped or sequence is not None and key[1] == stmt.item.name):
                    self.state.pop(key)
            self.state = self.merge([skipped, self.state])
            if isinstance(stmt, If) or (before == self.state and size == sum(map(len, self.g.objects.values()))):
                return

    def block(self, body):
        declarations = {}
        for stmt in body:
            if isinstance(stmt, Function):
                closure = self.point('unknown_alias', stmt, stmt.name, 'closure_capture')
                self.g.allocate(closure)
                self.g.closures[closure] = self.g.captures.get(id(stmt), ())
                declarations[id(stmt)] = closure
                self.state[self.scope, stmt.name] = frozenset({closure})
        try:
            for stmt in body:
                match stmt:
                    case Return():
                        source = self.value(stmt.value)
                        if self.step('return', stmt):
                            result = self.point('return', stmt)
                            self.g.transfer([source], result, 'operand')
                            self.reachable([source], result)
                            self.exits.append((result, self.state))
                        return False
                    case Hole():
                        self.unknown(stmt, 'explicit_hole')
                    case Assign() | Clone():
                        source = self.value(stmt.value)
                        if isinstance(stmt, Clone):
                            source = self.clone(stmt, source)
                        self.assign(stmt, stmt.target, source, 'assign')
                    case If():
                        self.branch(stmt)
                    case While() | For():
                        sequence = self.value(stmt.sequence) if isinstance(stmt, For) else None
                        outer = self.g.in_loop
                        self.g.in_loop = True
                        try:
                            self.branch(stmt, sequence)
                        finally:
                            self.g.in_loop = outer
                    case Readonly():
                        if stmt.initializer is not None:
                            self.assign(stmt, stmt.value, self.value(stmt.initializer), 'readonly')
                        self.freeze(self.value(stmt.value))
                    case Function():
                        closure = declarations[id(stmt)]
                        names = self.g.closures[closure]
                        if names and closure in self.state[_FROZEN]:
                            self.unknown(stmt, 'readonly')
                        for name in names:
                            captured = self.state.get((self.scope, name), frozenset())
                            self.state[closure, name] = self.state.get((closure, name), frozenset()) | captured
                    case _:
                        self.unknown(stmt, 'unsupported_statement')
        except _Exit:
            return False
        return True


def data_flow(analysis: Analysis, entries: Iterable[str | Function]) -> DataFlow:
    """Sources point to consumers. Loops summarize allocation sites and union reaching writes."""
    control = program_flow(analysis, entries)
    graph = _Graph(analysis, control)
    for start in control.control_points:
        if start.kind != 'entry':
            continue
        entry = start.entry
        state = {_FROZEN: frozenset()}
        for var, _ in analysis.program.initializers(entry.span.source):
            init = _Frame(graph, entry, var, state)
            try:
                source = init.value(var.value)
            except _Exit:
                break
            state = init.state
            write = init.point('write', var, var.name)
            graph.transfer([source], write, 'writes')
            state['global', id(var)] = frozenset({write})
        else:
            frame = _Frame(graph, entry, entry, state)
            for param in entry.params:
                formal = frame.point('formal', param, param.name, 'unknown_input_alias')
                graph.objects[formal].add(formal)
                if len(entry.params) > 1:
                    shared = frame.point('unknown_alias', entry, reason='possible_shared_input')
                    graph.objects[formal].add(shared)
                    graph.link(formal, shared, 'may_alias')
                frame.state[frame.scope, param.name] = frozenset({formal})
            if frame.block(entry.body):
                frame.point('unknown', entry, reason='missing_return')
    return graph.finish(control.version)
