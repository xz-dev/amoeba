"""Static possibilities, not traces. No value, path-feasibility or resource identity inference."""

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

type Definition = Function | Variable | Effect

# Graph 属性.类别 is the zero-based index in these append-only tables.
POINT_KINDS = (
    'definition', 'call', 'actual', 'formal', 'entry', 'initialize', 'function',
    'resolve', 'reference', 'resume', 'failure', 'event', 'unknown', 'branch',
    'return', 'loop', 'assign', 'readonly', 'closure',
)
EDGE_KINDS = (
    'uses', 'calls', 'argument', 'binds', 'initializes', 'next', 'enter', 'return',
    'true', 'false', 'back', 'failure', 'event', 'unknown',
)


@dataclass(frozen=True)
class Point:
    kind: str
    span: Span
    definition: Definition
    site: CallSite | None = None
    reason: str = ''
    entry: Function | None = None
    context: tuple[CallSite, ...] = ()
    key: Name | None = None


@dataclass(frozen=True)
class ProgramFlow:
    """Dense vertex/edge IDs index the corresponding points/kinds in each graph."""
    version: str
    calls: Graph
    call_points: tuple[Point, ...]
    call_edges: tuple[str, ...]
    control: Graph
    control_points: tuple[Point, ...]
    control_edges: tuple[str, ...]

    def users(self, kind: str, *, definition: Definition | None = None,
              site: CallSite | None = None) -> tuple[Point, ...]:
        """Match bound identities, including an enclosing call or the terminal site."""
        return tuple(p for p in self.control_points if p.kind == kind
                     and (definition is None or p.definition is definition
                          or p.site is not None and p.site.owner is definition)
                     and (site is None or p.site is site or any(s is site for s in p.context)))


class _Graph:
    def __init__(self):
        self.points: list[Point] = []
        self.edges: list[Edge] = []
        self.kinds: list[str] = []

    def add(self, point):
        self.points.append(point)
        return len(self.points) - 1

    def link(self, source, target, kind):
        condition = {'true': 1, 'false': 2}.get(kind, 0)
        attributes = (('类别', EDGE_KINDS.index(kind)),)
        self.edges.append(Edge(len(self.edges), source, target, condition, (source, target), attributes))
        self.kinds.append(kind)

    def finish(self):
        vertices = tuple(Vertex(i, (i,), (('类别', POINT_KINDS.index(point.kind)),))
                         for i, point in enumerate(self.points))
        graph = Graph(vertices, tuple(self.edges), tuple(p.span for p in self.points))
        return graph, tuple(self.points), tuple(self.kinds)


class _Calls(_Graph):
    def __init__(self, analysis):
        super().__init__()
        self.sites = {(id(s.owner), id(s.call)): s for s in analysis.calls}
        self.variables = {id(use.reference): id(use.target) for use in analysis.variable_uses}
        self.invalid = {d.span: d.code for d in analysis.diagnostics if d.code in {
            'private_name', 'unresolved_name', 'unresolved_field', 'unsupported_effect_reference', 'ambiguous_call_binding',
            'arity_mismatch', 'named_argument_required', 'unknown_argument', 'duplicate_argument', 'missing_argument',
        }}
        self.definitions = {}
        self.seen = set()

    def definition(self, target, fallback=None):
        if id(target) not in self.definitions:
            self.definitions[id(target)] = self.add(Point('definition', target.span or fallback, target))
        return self.definitions[id(target)]

    def record(self, site, reason):
        if id(site) in self.seen:
            return
        self.seen.add(id(site))
        call, owner = site.call, site.owner
        node = self.add(Point('call', call.span, owner, site, reason))
        self.link(self.definition(owner), node, 'uses')
        target = site.target or site.effect
        if target:
            self.link(node, self.definition(target, call.span), 'calls')
        params = (target.params or ()) if target else ()
        named = {param.name: param for param in params}
        for i, arg in enumerate(call.args):
            key = call.keys[i] if i < len(call.keys) else None
            actual = self.add(Point('actual', arg.span, owner, site, key=key))
            self.link(node, actual, 'argument')
            if key:
                param = named.get(key.name)
            else:
                param = params[i] if i < len(params) else None
            if param:
                formal = self.add(Point('formal', param.span, target, site, key=param))
                self.link(actual, formal, 'binds')


class _Frame:
    """Pending labelled exits are local to one expansion, never to a shared definition."""
    def __init__(self, calls, graph, entry, owner, ready, context=()):
        self.ready = ready
        self.calls, self.graph = calls, graph
        self.entry, self.owner, self.context = entry, owner, context
        self.returns = []

    def step(self, pending, kind, node, site=None, reason='', definition=None):
        if not pending:
            return []
        v = self.graph.add(Point(kind, node.span, definition or self.owner, site, reason,
                                 self.entry, self.context))
        for source, label in pending:
            self.graph.link(source, v, kind if label == 'next' and kind in ('failure', 'unknown', 'event') else label)
        return [(v, 'next')]

    def invoke(self, pending, call):
        site = self.calls.sites.get((id(self.owner), id(call)))
        if not site:
            self.step(pending, 'failure', call, reason='unbound_call')
            return []
        target = site.target
        invalid = self.calls.invalid.get(call.span)
        if not (target or site.effect or site.dynamic):
            invalid = invalid or 'unresolved_call'
        for key in call.keys:
            invalid = invalid or self.calls.invalid.get(key.span)
        if invalid:
            self.calls.record(site, invalid)
            pending = self.step(pending, 'call', call, site, invalid)
            self.step(pending, 'failure', call, site, invalid)
            return []
        if site.dynamic:
            pending = self.step(pending, 'resolve', call, site, 'dynamic_call')
            self.step(pending, 'failure', call, site, 'dynamic_resolution')
        for arg in call.args:
            pending = self.value(pending, arg)
        if not pending:
            return []
        reason = '' if target else ('black_box' if site.effect else 'dynamic_call')
        self.calls.record(site, reason)
        pending = self.step(pending, 'call', call, site, reason)
        if target:
            if target is self.owner or any(s.owner is target for s in self.context):
                pending = self.step(pending, 'reference', call, site, 'unknown_recursive_summary', target)
            else:
                child = _Frame(self.calls, self.graph, self.entry, target, self.ready, self.context + (site,))
                return self.step(child.function([(pending[0][0], 'enter')]), 'resume', call, site)
        elif site.effect:
            self.step(pending, 'failure', call, site, 'external_failure', site.effect)
            pending = self.step(pending, 'event', call, site, reason, site.effect)
            return self.step(pending, 'resume', call, site, 'unknown_return')
        self.step(pending, 'failure', call, site, 'unknown_failure')
        return self.step(pending, 'resume', call, site, 'unknown_return')

    def test(self, pending, expr):
        match expr:
            case Not():
                yes, no = self.test(pending, expr.operand)
                return no, yes
            case Binary(operator='and'):
                yes, no = self.test(pending, expr.left)
                right, skipped = self.test(yes, expr.right)
                return right, no + skipped
            case Binary(operator='or'):
                yes, no = self.test(pending, expr.left)
                right, skipped = self.test(no, expr.right)
                return yes + right, skipped
        pending = self.step(self.value(pending, expr), 'branch', expr)
        return ([(v, 'true') for v, _ in pending], [(v, 'false') for v, _ in pending])

    def value(self, pending, expr):
        if not pending:
            return []
        target = self.calls.variables.get(id(expr))
        if target is not None:
            if target not in self.ready:
                site = self.calls.sites.get((id(self.owner), id(expr)))
                self.step(pending, 'failure', expr, site, 'uninitialized_variable')
                return []
            if not isinstance(expr, Call):
                return pending
        match expr:
            case Call():
                return self.invoke(pending, expr)
            case Binary(operator='and' | 'or'):
                yes, no = self.test(pending, expr)
                return yes + no
            case Binary():
                pending = self.value(self.value(pending, expr.left), expr.right)
                if expr.operator == '-':
                    self.step(pending, 'failure', expr, reason='underflow')
            case Not():
                return self.value(pending, expr.operand)
            case Field() | Name():
                if isinstance(expr, Field):
                    pending = self.value(pending, expr.owner)
                if expr.span in self.calls.invalid:
                    self.step(pending, 'failure', expr, reason=self.calls.invalid[expr.span])
                    return []
                if isinstance(expr, Field):
                    self.step(pending, 'failure', expr, reason='field_access')
            case Sequence() | Record():
                items = expr.items if isinstance(expr, Sequence) else (v for _, v in expr.fields)
                for item in items:
                    pending = self.value(pending, item)
            case Literal():
                pass
            case _:
                self.step(pending, 'failure', expr, reason='unsupported_expression')
                return []
        return pending

    def block(self, pending, body):
        for stmt in body:
            if not pending:
                break
            match stmt:
                case Return():
                    out = self.step(self.value(pending, stmt.value), 'return', stmt)
                    self.returns.extend((v, 'return') for v, _ in out)
                    return []
                case Hole():
                    self.step(pending, 'unknown', stmt, reason='explicit_hole')
                    return []
                case If():
                    yes, no = self.test(pending, stmt.condition)
                    pending = self.block(yes, stmt.body) + no
                case While() | For():
                    if isinstance(stmt, For):
                        pending = self.value(pending, stmt.sequence)
                        self.step(pending, 'failure', stmt.sequence, reason='expected_sequence')
                    if not pending:
                        return []
                    head = self.step(pending, 'loop', stmt)
                    loop = head[0][0]
                    if isinstance(stmt, While):
                        yes, pending = self.test(head, stmt.condition)
                    else:
                        yes, pending = [(loop, 'true')], [(loop, 'false')]
                    for v, label in self.block(yes, stmt.body):
                        self.graph.link(v, loop, 'back' if label == 'next' else label)
                case Assign() | Clone():
                    pending = self.value(pending, stmt.value)
                    if isinstance(stmt.target, Field) or id(stmt.target) in self.calls.variables:
                        pending = self.value(pending, stmt.target)
                    pending = self.step(pending, 'assign', stmt)
                case Readonly():
                    if stmt.initializer is not None:
                        pending = self.value(pending, stmt.initializer)
                    if id(stmt.value) in self.calls.variables:
                        pending = self.value(pending, stmt.value)
                    pending = self.step(pending, 'readonly', stmt)
                case Function():
                    pending = self.step(pending, 'closure', stmt)
        return pending

    def function(self, pending):
        pending = self.step(pending, 'function', self.owner)
        rest = self.block(pending, self.owner.body)
        self.step(rest, 'failure', self.owner, reason='missing_return')
        return self.returns


def program_flow(analysis: Analysis, entries: Iterable[str | Function]) -> ProgramFlow:
    """Expand explicit roots independently. Unknown calls/writes are not purity evidence.

    Failure exits model control boundaries, not exhaustive runtime type or contract checks.
    Conditions 1/2 mean true/false, 0 is unguarded; edge kinds retain transfer details.
    """
    calls, control = _Calls(analysis), _Graph()
    for entry in (entries,) if isinstance(entries, str) else entries:
        root = analysis.definition(entry) if isinstance(entry, str) else entry
        if not any(fn is root for fn in analysis.program.functions):
            raise LookupError(entry)
        calls.definition(root)
        start = control.add(Point('entry', root.span, root, entry=root))
        pending = [(start, 'next')]
        ready = set()
        for var, _ in analysis.program.initializers(root.span.source):
            calls.link(calls.definition(root), calls.definition(var), 'initializes')
            init = _Frame(calls, control, root, var, ready)
            pending = init.step(init.value(pending, var.value), 'initialize', var)
            if not pending:
                break
            ready.add(id(var))
        if pending:
            _Frame(calls, control, root, root, ready).function(pending)
    if not control.points:
        raise ValueError('at least one entry required')
    return ProgramFlow(analysis.environment.version, *calls.finish(), *control.finish())
