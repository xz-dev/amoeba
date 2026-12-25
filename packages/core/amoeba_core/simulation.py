"""Reference evaluation for the seed subset. External calls consume inputs only."""

from collections import Counter
from dataclasses import dataclass, field

from amoeba_sdk import (
    Analysis,
    Assign,
    Binary,
    Call,
    CallSite,
    Clone,
    ContractCheck,
    Diagnostic,
    Expression,
    Field,
    For,
    Function,
    Graph,
    Hole,
    HoleSite,
    If,
    Literal,
    Name,
    Not,
    Readonly,
    Record,
    Requirement,
    Return,
    Sequence,
    Span,
    TypeRef,
    While,
)

from .contracts import accepts, expand

type Value = int | bool | str | dict[str, Value] | list[Value]


@dataclass(eq=False)
class _Object:
    # All bindings hold references, including those for numbers and booleans.
    data: int | bool | str | dict[str, '_Object'] | list['_Object']
    operation: Function | None = None
    frozen: bool = False
    field_writes: dict[str, Span] | None = None
    lexical_owner: Function | None = None
    private_members: frozenset[str] = frozenset()
    captured_sources: dict[str, Expression] | None = None

    def visible(self, name, owner):
        return name not in self.private_members or (owner is not None and owner is self.lexical_owner)

    def freeze(self):
        pending = [self]
        while pending:
            obj = pending.pop()
            if obj.frozen:
                continue
            obj.frozen = True
            if isinstance(obj.data, dict):
                pending.extend(obj.data.values())
            elif isinstance(obj.data, list):
                pending.extend(obj.data)

    def clone(self):
        # Allocate each copy before following edges, including captured state and cycles.
        copies = {}
        pending = []

        def allocate(obj):
            if obj not in copies:
                copies[obj] = _Object({}, obj.operation, lexical_owner=obj.lexical_owner,
                                      private_members=obj.private_members)
                pending.append(obj)
            return copies[obj]

        root = allocate(self)
        while pending:
            obj = pending.pop()
            other = copies[obj]
            if isinstance(obj.data, dict):
                other.data = {k: allocate(v) for k, v in obj.data.items()}
            elif isinstance(obj.data, list):
                other.data = [allocate(v) for v in obj.data]
            else:
                other.data = obj.data
        return root


@dataclass(frozen=True)
class Event:
    name: str
    span: Span
    args: tuple[Value, ...]
    response: str
    keys: tuple[Name, ...] = ()
    argument_spans: tuple[Span, ...] = ()


@dataclass(frozen=True)
class HoleRequest:
    site: CallSite
    arguments: tuple[tuple[str, int | bool | str], ...]
    unobserved: tuple[str, ...]


@dataclass(frozen=True)
class InputRequest:
    operation: str
    caller: str
    span: Span
    call_span: Span
    expected: str
    arguments: tuple[tuple[str, Value], ...]
    locals: tuple[tuple[str, int | bool | str], ...]
    events: tuple[Event, ...]
    remaining: tuple[str, ...]

    @property
    def number(self) -> int | None:
        """External request number, including calls already served by the scenario."""
        return len(self.events) + 1 if self.expected == 'response' else None

    def validate(self, value, origin):
        if not isinstance(origin, str) or not origin.strip():
            raise ValueError('missing input origin')
        allowed = {'response': type(value) is str and value in ('T', 'S', 'D'),
                   'natural': type(value) is int and value >= 0,
                   'boolean': type(value) is bool}
        if not (any(allowed.values()) if self.expected == 'scalar' else allowed[self.expected]):
            raise ValueError(f'expected {self.expected}')


@dataclass(frozen=True)
class Supplement:
    run_id: str
    sequence: int
    origin: str
    value: int | bool | str
    operation: str
    span: Span
    call_span: Span
    number: int | None


@dataclass(frozen=True)
class Access:
    """Observed module binding or field access; a writer is not a copy of the value."""
    kind: str
    span: Span
    definition: Span | None
    writer: Span | None
    field_path: tuple[str | int, ...] = ()


@dataclass(frozen=True)
class Simulation:
    result: Value | None
    events: tuple[Event, ...]
    remaining: tuple[str, ...]
    error: Diagnostic | None = None
    pending: HoleSite | None = None
    request: HoleRequest | None = None
    unchecked: tuple[Requirement, ...] = ()
    supplements: tuple[Supplement, ...] = ()
    contracts: tuple[ContractCheck, ...] = ()
    accesses: tuple[Access, ...] = ()
    stop_context: tuple[Span, ...] = field(default=(), compare=False, repr=False)
    event_contexts: tuple[tuple[Span, ...], ...] = field(default=(), compare=False, repr=False)
    result_inputs: tuple[int | None, ...] = field(default=(), compare=False, repr=False)

    @property
    def next_request(self):
        if self.error and self.error.code == 'responses_exhausted':
            return len(self.events) + 1
        return None


class _Pending(Exception):
    def __init__(self, span):
        self.span = span
        self.site = None
        self.request = None


class _Stop(Exception):
    def __init__(self, node, code, message=None):
        self.diagnostic = Diagnostic(node.span, code, message or code)


def _observe(obj, node, accesses, path=frozenset(), field_path=()):
    if obj.operation is not None:
        return {'operation': obj.operation.name}
    if not isinstance(obj.data, (dict, list)):
        return obj.data
    if obj in path:
        raise _Stop(node, 'cyclic_observation')
    if isinstance(obj.data, list):
        return [_observe(item, node, accesses, path | {obj}, (*field_path, index))
                for index, item in enumerate(obj.data)]
    return {key: _observe(_member(obj, key, node, accesses, field_path), node, accesses,
                          path | {obj}, (*field_path, key)) for key in obj.data if obj.visible(key, None)}


def _boolean(value, node):
    if type(value) is not bool:
        raise _Stop(node, 'expected_bool')
    return value


def _natural(value, node):
    if type(value) is not int or value < 0:
        raise _Stop(node, 'expected_nat')
    return value


def _member(obj, name, node, accesses=None, field_path=(), *, owner=None):
    if not obj.visible(name, owner):
        raise _Stop(node, 'private_member', name)
    if obj.operation or not isinstance(obj.data, dict) or name not in obj.data:
        raise _Stop(node, 'unresolved_field', name)
    if accesses is not None and obj.field_writes and name in obj.field_writes:
        accesses.append(Access('field_read', node.span, None, obj.field_writes[name], (*field_path, name)))
    return obj.data[name]


def _possible_cycle(analysis, missing, initial):
    """Find a static way back, never force a later initializer to test it."""
    if initial is None:
        return ''
    if missing is initial:
        return '；初始化依赖自身'
    edges = {}
    for use in analysis.variable_uses:
        if not use.write:
            edges.setdefault(id(use.owner), []).append((use.reference.span, use.target))
    for site in analysis.calls:
        if site.target is not None:
            edges.setdefault(id(site.owner), []).append((site.call.span, site.target))
    pending = [missing]
    parent = {id(missing): None}
    for owner in pending:
        for span, target in edges.get(id(owner), ()):
            if id(target) in parent:
                continue
            parent[id(target)] = owner, span
            if target is initial:
                steps = []
                while target is not missing:
                    prev, ref = parent[id(target)]
                    steps.append(f'{ref.source}:{ref.start} → {target.name} ({target.span.source}:{target.span.start})')
                    target = prev
                return '；可能的依赖环（以下路径未执行）：' + ' → '.join(reversed(steps))
            pending.append(target)
    return ''


class InvalidResponse(ValueError):
    def __init__(self, index):
        super().__init__('expected T, S or D')
        self.index = index


def _model_choices(program, fn):
    # A generated span can describe more than one operation, even across functions.
    counts = Counter()
    pending = list(program.functions)
    for node in pending:
        counts[node.span] += 1
        if isinstance(node, (Function, For, If, While)):
            pending.extend(node.body)
    choices = set()
    if counts[fn.span] == 1:
        choices.add(Requirement(fn.span, 'algorithm', 'as_written'))
    for statement in fn.body:
        span = statement.span
        if counts[span] != 1:
            continue
        match statement:
            case Assign(target=Name(), value=Name()):
                choices.add(Requirement(span, 'binding', 'shared'))
            case Clone():
                choices.add(Requirement(span, 'binding', 'deep_copy'))
    return choices


def simulate(analysis: Analysis, entry: str, args, responses, *, max_steps=100_000,
             model_only=False, on_input=None, collect_context=False, collect_references=False) -> Simulation:
    """A step limit is an incomplete simulation, never a program result."""
    inputs = tuple(responses)
    if analysis.diagnostics:
        return Simulation(None, (), inputs, analysis.diagnostics[0], unchecked=analysis.program.requirements)
    fn = analysis.definition(entry)
    supported = _model_choices(analysis.program, fn) if analysis.program.requirements else ()
    gaps = analysis.program.check_requirements('simulator', supported=supported, model_only=model_only,
                                               supports_types=True, supports_variables=True, supports_private=True)
    for index, response in enumerate(inputs, 1):
        if response not in ('T', 'S', 'D'):
            raise InvalidResponse(index)
    events = []
    event_contexts = []
    supplements = []
    contracts = []
    aliases = dict(analysis.type_bindings)
    path = [fn.span]
    variables = {id(use.reference): use.target for use in analysis.variable_uses}
    result_site = fn
    modules = {(imp.span.source, imp.name.name) for imp in analysis.program.imports if imp.qualified}
    bindings = {}
    accesses = []
    initializing = None
    lexical_owner = None
    parameter_sources = {}

    def access(node, obj=None):
        var = variables[id(node)]
        if id(var) not in bindings:
            accesses.append(Access('uninitialized', node.span, var.span, None))
            chain = [f'{span.source}:{span.start}' for span in path]
            chain.append(f'{var.name} ({var.span.source}:{var.span.start})')
            origin = initializing.name if initializing is not None else entry
            reason = f'{origin}：' + ' → '.join(chain) + _possible_cycle(analysis, var, initializing)
            raise _Stop(node, 'uninitialized_variable', reason)
        if obj is not None:
            bindings[id(var)] = obj, node.span
        current, writer = bindings[id(var)]
        accesses.append(Access('read' if obj is None else 'write', node.span, var.span, writer))
        return current

    def assign(target, obj, scope):
        if id(target) in variables:
            access(target, obj)
        elif isinstance(target, Field):
            owner = value(target.owner, scope)
            _member(owner, target.name, target, owner=lexical_owner)
            if owner.frozen:
                raise _Stop(target, 'readonly')
            owner.data[target.name] = obj
            if variables:
                if owner.field_writes is None:
                    owner.field_writes = {}
                owner.field_writes[target.name] = target.span
        else:
            parameter_sources.pop(target.name, None)
            scope[target.name] = obj

    def check(owner, phase, annotation, obj, location):
        passed = accepts(annotation, obj, aliases, lexical_owner)
        contracts.append(ContractCheck(owner.name, phase, annotation, (*path, location.span), passed))
        if not passed:
            raise _Stop(location, phase + '_type', owner.name)

    def ask(operation, caller, span, call_span, expected, arguments, scope):
        local = tuple((name, obj.data) for name, obj in scope.items()
                      if type(obj.data) in (int, bool, str))
        request = InputRequest(operation, caller, span, call_span, expected, arguments, local,
                               tuple(events), inputs[len(events):])
        answer = on_input(request)
        if answer is None:
            return None
        request.validate(answer.value, answer.origin)
        supplements.append(answer)
        return answer.value

    sites = {id(site.call): site for site in analysis.calls}
    captures = {id(fn): names for fn, names in analysis.closure_bindings}
    operations = {id(node): _Object({}, fn) for node, fn in analysis.function_uses}

    def tick(node):
        nonlocal max_steps
        max_steps -= 1
        if max_steps < 0:
            raise _Stop(node, 'step_limit')

    def expected_kind(annotation, default):
        if annotation is not None:
            resolved = expand(annotation, aliases)
            if isinstance(resolved, TypeRef):
                return 'boolean' if resolved.name == '布尔' else 'natural'
        return default

    def call(fn, values, operation=None, site=None, expected='scalar'):
        nonlocal lexical_owner, parameter_sources
        previous_sources = parameter_sources
        parameter_sources = operation.captured_sources.copy() if operation and operation.captured_sources else {}
        # Lexical access travels with a method, never with the caller's stack.
        owner = operation.lexical_owner if operation else None
        previous, lexical_owner = lexical_owner, owner or fn
        if len(fn.params) != len(values):
            raise _Stop(fn, 'arity_mismatch')
        scope = operation.data.copy() if operation else {}
        expressions = site.call.arguments_for(fn) if site is not None else ()
        for i, (param, arg) in enumerate(zip(fn.params, values)):
            if fn.param_types and fn.param_types[i] is not None:
                check(fn, 'parameter', fn.param_types[i], arg, param)
            if param in analysis.natural_parameters:
                _natural(arg.data, param)
            scope[param.name] = arg
            if site is not None:
                parameter_sources[param.name] = expressions[i]
        expected = expected_kind(fn.result_type, expected)
        try:
            result = execute(fn.body, scope, expected, fn)
        except _Pending as stop:
            if stop.site is None:
                stop.site = HoleSite(stop.span, fn.name, owner=fn)
                if site is not None:
                    # A mutable reference at the stop need not reflect its input state.
                    scalars, unobserved = [], []
                    for param, arg in zip(fn.params, values, strict=True):
                        if isinstance(arg.data, (dict, list)):
                            unobserved.append(param.name)
                        else:
                            scalars.append((param.name, arg.data))
                    stop.request = HoleRequest(site, tuple(scalars), tuple(unobserved))
                # Only an omitted body stands for a return value, not a missing statement.
                if on_input is not None and len(fn.body) == 1 and isinstance(fn.body[0], Hole):
                    arguments = (stop.request.arguments if site else
                                 tuple((p.name, _observe(v, fn, accesses))
                                       for p, v in zip(fn.params, values, strict=True)))
                    supplied = ask(fn.name, site.caller if site else entry, stop.span,
                                   site.call.span if site else fn.span, expected, arguments, scope)
                    if supplied is not None:
                        obj = _Object(supplied)
                        if fn.result_type is not None:
                            check(fn, 'supplement', fn.result_type, obj, fn.body[0])
                        return obj
            raise
        finally:
            parameter_sources = previous_sources
            lexical_owner = previous
        if result is None:
            raise _Stop(fn, 'missing_return')
        return result

    def invoke(node, scope, expected):
        site = sites[id(node)]
        target = site.target
        operation = None
        if site.dynamic:
            head, *members = node.name.split('.')
            if id(node) in variables:
                operation = access(node)
                if (node.span.source, head) in modules:
                    members = members[1:]
            elif head in scope:
                operation = scope[head]
            else:
                raise _Stop(node, 'uninitialized_capture', head)
            for index, member in enumerate(members):
                if member == '接上' and index == len(members) - 1 and isinstance(operation.data, list):
                    for position, key in enumerate(node.keys):
                        if position or key.name != '元素':
                            raise _Stop(key, 'unknown_argument', key.name)
                    if len(node.args) != 1:
                        raise _Stop(node, 'arity_mismatch')
                    item = value(node.args[0], scope)
                    return _Object([*operation.data, item])
                operation = _member(operation, member, node, accesses, owner=lexical_owner)
            target = operation.operation
            if target is None:
                if id(node) not in variables and not members and head in parameter_sources:
                    raise _Stop(parameter_sources[head], 'not_callable', f'{head} ({node.span.source}:{node.span.start})')
                raise _Stop(node, 'not_callable', node.name)
            if len(operation.data) != len(captures.get(id(target), ())):
                raise _Stop(node, 'uninitialized_capture', target.name)
            if node.keys:
                missing = {p.name: p for p in target.params}
                for key in node.keys:
                    if key.name not in missing:
                        raise _Stop(key, 'unknown_argument', key.name)
                    del missing[key.name]
                if missing:
                    raise _Stop(node, 'missing_argument', next(iter(missing)))
            elif len(node.args) != len(target.params):
                raise _Stop(node, 'arity_mismatch')
        if target is not None:
            # Carry the callee's known constraints back without reordering evaluation.
            params = target.params
            if node.keys:
                declared = {p.name: p for p in target.params}
                params = tuple(declared[key.name] for key in node.keys)
            annotations = dict(zip(target.params, target.param_types))
            values = tuple(value(arg, scope, expected_kind(annotations.get(param),
                                                            'natural' if param in analysis.natural_parameters else 'scalar'))
                           for arg, param in zip(node.args, params, strict=True))
            if node.keys:
                by_name = {k.name: v for k, v in zip(node.keys, values, strict=True)}
                values = tuple(by_name[p.name] for p in target.params)
            path.append(site.call.span)
            result = call(target, values, operation, site, expected)
            path.pop()
            return result
        values = tuple(value(arg, scope) for arg in node.args)
        if len(events) >= len(inputs) and on_input is None:
            raise _Stop(node, 'responses_exhausted')
        observed = tuple(_observe(arg, expr, accesses) for arg, expr in zip(values, node.args, strict=True))
        if len(events) < len(inputs):
            response = inputs[len(events)]
        else:
            arguments = tuple((key.name, val) for key, val in zip(node.keys, observed))
            response = ask(node.name, site.caller, node.span, node.span, 'response', arguments, scope)
            if response is None:
                raise _Stop(node, 'responses_exhausted')
        events.append(Event(node.name, node.span, observed, response, node.keys,
                            tuple(arg.span for arg in node.args)))
        if collect_context:
            event_contexts.append(tuple(path))
        return _Object(response)

    def value(node, scope, expected='scalar'):
        tick(node)
        if id(node) in variables and not isinstance(node, Call):
            return access(node)
        match node:
            case Literal():
                return _Object(node.value)
            case Name():
                if node.name in scope:
                    return scope[node.name]
                if id(node) in operations:
                    return operations[id(node)]
                raise _Stop(node, 'unresolved_name', node.name)
            case Sequence():
                return _Object([value(item, scope) for item in node.items])
            case Record():
                return _Object({key.name: value(expr, scope) for key, expr in node.fields},
                               lexical_owner=lexical_owner, private_members=node.private_members)
            case Call():
                return invoke(node, scope, expected)
            case Field():
                owner = value(node.owner, scope)
                if isinstance(owner.data, dict):
                    return _member(owner, node.name, node, accesses, owner=lexical_owner)
                if owner.data not in ('T', 'S', 'D') or analysis.environment.fields != {node.name}:
                    raise _Stop(node, 'unsupported_field')
                return _Object(owner.data == 'T')
            case Not():
                return _Object(not _boolean(value(node.operand, scope, 'boolean').data, node.operand))
            case Binary():
                operand = 'boolean' if node.operator in ('and', 'or') else 'natural'
                left = value(node.left, scope, operand).data
                if node.operator == 'and':
                    return _Object(_boolean(left, node.left) and _boolean(value(node.right, scope, operand).data, node.right))
                if node.operator == 'or':
                    return _Object(_boolean(left, node.left) or _boolean(value(node.right, scope, operand).data, node.right))
                left = _natural(left, node.left)
                right = _natural(value(node.right, scope, operand).data, node.right)
                if node.operator == '>=':
                    return _Object(left >= right)
                if node.operator == '>':
                    return _Object(left > right)
                if node.operator == '+':
                    return _Object(left + right)
                if node.operator == '-':
                    if right > left:
                        raise _Stop(node, 'underflow')
                    return _Object(left - right)
        raise _Stop(node, 'unsupported_expression')

    def block(statement, scope, expected, owner, item=None, obj=None):
        local = scope.copy()
        if item is not None:
            shadowed = parameter_sources.pop(item, None)
            local[item] = obj
        path.append(statement.span if item is not None else statement.condition.span)
        result = execute(statement.body, local, expected, owner)
        if item is not None and shadowed is not None:
            parameter_sources[item] = shadowed
        path.pop()
        for name in scope:
            if name != item:
                scope[name] = local[name]
        return result

    def execute(body, scope, expected, function):
        nonlocal result_site
        declarations = {}
        for stmt in body:
            if isinstance(stmt, Function):
                parameter_sources.pop(stmt.name, None)
                declarations[id(stmt)] = scope[stmt.name] = _Object({}, stmt, lexical_owner=lexical_owner)
        for statement in body:
            tick(statement)
            match statement:
                case Function():
                    closure = declarations[id(statement)]
                    names = captures[id(statement)]
                    if closure.frozen and names:
                        raise _Stop(statement, 'readonly')
                    for name in names:
                        if name not in scope:
                            raise _Stop(statement, 'uninitialized_capture', name)
                        closure.data[name] = scope[name]
                    closure.captured_sources = {name: parameter_sources[name] for name in names
                                                if name in parameter_sources}
                case Assign():
                    assign(statement.target, value(statement.value, scope), scope)
                case Readonly():
                    if statement.initializer is not None:
                        assign(statement.value, value(statement.initializer, scope), scope)
                    value(statement.value, scope).freeze()
                case Clone():
                    assign(statement.target, value(statement.value, scope).clone(), scope)
                case For():
                    items = value(statement.sequence, scope).data
                    if not isinstance(items, list):
                        raise _Stop(statement.sequence, 'expected_sequence')
                    for obj in items:
                        tick(statement)
                        result = block(statement, scope, expected, function, statement.item.name, obj)
                        if result is not None:
                            return result
                case If() | While():
                    while _boolean(value(statement.condition, scope, 'boolean').data, statement.condition):
                        result = block(statement, scope, expected, function)
                        if result is not None:
                            return result
                        if isinstance(statement, If):
                            break
                case Hole():
                    raise _Pending(statement.span)
                case Return():
                    result = value(statement.value, scope, expected)
                    if function is fn:
                        result_site = statement.value
                    if function.result_type is not None:
                        check(function, 'return', function.result_type, result, statement)
                    return result
                case _:
                    raise _Stop(statement, 'unsupported_statement')
        return None

    result = error = None
    result_inputs = ()
    try:
        args = tuple(args)
        for arg in args:
            if type(arg) is not bool and type(arg) is not Graph:
                _natural(arg, fn)
        for initializing, imports in analysis.program.initializers(fn.span.source):
            path[:] = [*imports, initializing.span]
            tick(initializing)
            obj = value(initializing.value, {})
            bindings[id(initializing)] = obj, initializing.span
            accesses.append(Access('initialize', initializing.span, initializing.span, initializing.span))
        initializing = None
        path[:] = [fn.span]
        graphs = {}
        values = []
        for arg in args:
            if type(arg) is Graph:
                if id(arg) not in graphs:
                    graphs[id(arg)] = value(arg.expression(fn.span), {})
                values.append(graphs[id(arg)])
            else:
                values.append(_Object(arg))
        returned = call(fn, values)
        result = _observe(returned, result_site, accesses)
        if collect_references and returned.operation is None and isinstance(returned.data, dict):
            slots: dict[_Object, int | None] = {}
            for index, obj in enumerate(values):
                slots[obj] = None if obj in slots else index
            # Only observed keys are public, in the order exposed to the caller.
            result_inputs = tuple(slots.get(returned.data[key]) for key in result)
    except _Pending as stop:
        return Simulation(None, tuple(events), inputs[len(events):],
                          pending=stop.site, request=stop.request, unchecked=gaps, supplements=tuple(supplements),
                          contracts=tuple(contracts), accesses=tuple(accesses),
                          event_contexts=tuple(event_contexts),
                          stop_context=tuple(path) if collect_context else ())
    except _Stop as stop:
        error = stop.diagnostic
    except RecursionError:
        error = Diagnostic(fn.span, 'recursion_limit', entry)
    return Simulation(result, tuple(events), inputs[len(events):], error, unchecked=gaps,
                      supplements=tuple(supplements), contracts=tuple(contracts), accesses=tuple(accesses),
                      event_contexts=tuple(event_contexts),
                      stop_context=tuple(path) if collect_context and error else (), result_inputs=result_inputs)
