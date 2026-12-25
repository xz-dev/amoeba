"""Bind definitions and inspect their call graph without executing operations."""

from collections import defaultdict

from amoeba_sdk import (
    Analysis,
    Assign,
    Binary,
    Call,
    CallSite,
    Clone,
    Diagnostic,
    Effect,
    EffectPath,
    Environment,
    Field,
    For,
    Function,
    Hole,
    HoleSite,
    If,
    Literal,
    Name,
    Not,
    Program,
    Readonly,
    Record,
    Return,
    Sequence,
    StringLiteral,
    Variable,
    VariableUse,
    While,
)

from .contracts import bind_types
from .contracts import type_references as type_references
from .inquiry import check_positive as check_positive
from .inquiry import inquire as inquire
from .simulation import InputRequest as InputRequest
from .simulation import Supplement as Supplement
from .simulation import simulate as simulate


def global_references(function: Function | Variable, *, file_names=(), modules=(), externals=()) -> tuple[str, ...]:
    """Names that escape this definition's lexical scope, in source order."""
    references = {}
    program = Program((), variables=(function,)) if isinstance(function, Variable) else Program((function,))
    _bind(program, Environment('discovery', frozenset(externals)), references, file_names, modules)
    return tuple(references)


def analyze(program: Program, environment: Environment, *, collect_scopes: bool = False) -> Analysis:
    return _bind(program, environment, collect_scopes=collect_scopes)


def effect_paths(analysis: Analysis, entry: str, *, source: str | None = None) -> tuple[EffectPath, ...]:
    """Propagate each distinct origin backwards. A cycle adds no new evidence."""
    root = analysis.definition(entry, source=source)
    roots = {id(root), *(id(var) for var, _ in analysis.program.initializers(root.span.source))}
    callers = defaultdict(list)
    origins = []
    seen = set()
    for site in analysis.calls:
        key = (id(site.owner), id(site.call))
        if key in seen:
            continue
        seen.add(key)
        if site.target is not None:
            callers[id(site.target)].append(site)
        else:
            reason = 'dynamic_call' if site.dynamic else 'unresolved_call'
            if site.effect is not None:
                reason = 'external_call'
            origins.append((site.owner, site.call.span, reason, site))
    for hole in analysis.holes:
        origins.append((hole.owner, hole.span, hole.code, None))

    paths = []
    for owner, span, reason, terminal in origins:
        # Mark each definition once for this origin and keep the first step towards it.
        pending = [owner]
        first = {id(owner): None}
        for fn in pending:
            if id(fn) in roots:
                break
            for edge in callers.get(id(fn), ()):
                if id(edge.owner) not in first:
                    first[id(edge.owner)] = edge
                    pending.append(edge.owner)
        else:
            continue
        calls = []
        edge = first[id(fn)]
        while edge is not None:
            calls.append(edge)
            edge = first[id(edge.target)]
        if terminal is not None:
            calls.append(terminal)
        paths.append(EffectPath(tuple(calls), span, reason, terminal.effect if terminal else None))
    return tuple(paths)


def _bind(program, environment, references=None, file_names=(), modules=(), *, collect_scopes=False):
    scope_spans = []
    scope_names = []
    pending_names = []
    functions = {}
    variable_uses = []
    diagnostics = []
    edges = []
    bindings = []
    numeric_uses = set()
    annotated = set()
    origins = {}
    function_refs = []
    captures = []
    enclosing = []
    deferred_fields = []
    holes = {}
    effects = {name: Effect(name) for name in environment.externals}
    effects.update((effect.name, effect) for effect in environment.effects)

    # Collect all names before visiting bodies, including forward references.
    for fn in (*program.functions, *program.variables):
        key = (fn.span.source, fn.name)
        if key in functions or fn.name in effects:
            diagnostics.append(Diagnostic(fn.span, 'duplicate_definition', fn.name))
        else:
            functions[key] = fn

    def check_contract(name, declaration):
        contract = effects.get(name)
        if contract and contract.params is not None and (
                {p.name for p in contract.params} != {p.name for p in declaration.params}):
            diagnostics.append(Diagnostic(declaration.span, 'conflicting_effect', name))

    for declaration in program.effects:
        key = (declaration.span.source, declaration.name)
        if key in functions:
            diagnostics.append(Diagnostic(declaration.span, 'duplicate_definition', declaration.name))
        else:
            check_contract(declaration.name, declaration)
            functions[key] = declaration

    type_bindings, type_imports = bind_types(program, functions, effects, diagnostics, bindings)
    # Imports expose only the file's own definitions, not its imports.
    visible = functions.copy()
    aliases = {}
    for imp in program.imports:
        if imp in type_imports:
            continue
        key = (imp.span.source, imp.name.name)
        if key in visible or key in aliases or imp.name.name in effects:
            diagnostics.append(Diagnostic(imp.name.span, 'duplicate_definition', imp.name.name))
        elif imp.target is None:
            diagnostics.append(Diagnostic(imp.span, 'unresolved_import', imp.path))
        elif imp.qualified:
            aliases[key] = imp.target
        elif (imp.target, imp.name.name) in functions:
            target = functions[imp.target, imp.name.name]
            if target.private and imp.span.source != imp.target:
                diagnostics.append(Diagnostic(imp.name.span, 'private_name', imp.name.name))
                continue
            visible[key] = target
            bindings.append((imp.name.span, target.span))
        else:
            diagnostics.append(Diagnostic(imp.name.span, 'unresolved_import', imp.name.name))

    def local_use(node, name, scope):
        bindings.append((node.span, scope[name].span))
        for outer, captured in enclosing:
            if outer.get(name) is scope[name]:
                captured.add(name)

    def variable_use(node, var, caller, write=False):
        bindings.append((node.span, var.span))
        variable_uses.append(VariableUse(caller, node, var, write))

    def resolve(node):
        head, dot, member = node.name.partition('.')
        key = (node.span.source, head)
        if key in aliases or head in modules:
            member = member.partition('.')[0]
            target = functions.get((aliases.get(key), member))
            ref = f'{head}.{member}' if dot else head
        elif dot and node.name in effects:
            target = None
            ref = node.name
        elif isinstance(visible.get(key), Variable) or head in file_names:
            target = visible.get(key)
            ref = head
        else:
            target = None if dot else visible.get(key)
            ref = node.name
        if references is not None:
            references[ref] = None
        if target is not None and target.private and target.span.source != node.span.source:
            diagnostics.append(Diagnostic(node.span, 'private_name', node.name))
            return None, None
        if isinstance(target, Variable):
            return target, None
        if key in aliases and '.' in node.name.partition('.')[2]:
            target = None
        if isinstance(target, Effect):
            if dot:
                check_contract(node.name, target)
            return None, target
        effect = None if target is not None or key in aliases else effects.get(node.name)
        if target is None and effect is None:
            diagnostics.append(Diagnostic(node.span, 'unresolved_call', node.name))
        return target, effect

    def bind_call(node, target):
        if target is not None and target.span is not None:
            bindings.append((node.span, target.span))
        if target is not None and target.params is None:
            target = None
        if not node.keys:
            if target and len(node.args) != len(target.params):
                diagnostics.append(Diagnostic(node.span, 'arity_mismatch', node.name))
            return
        if len(node.keys) != len(node.args):
            diagnostics.append(Diagnostic(node.span, 'named_argument_required', '需要 key=value'))
            return
        params = {p.name: p for p in target.params} if target else {}
        seen = set()
        for key in node.keys:
            if key.name in seen:
                diagnostics.append(Diagnostic(key.span, 'duplicate_argument', key.name))
            elif target and key.name not in params:
                diagnostics.append(Diagnostic(key.span, 'unknown_argument', key.name))
            elif target:
                bindings.append((key.span, params[key.name].span))
            seen.add(key.name)
        for name in params:
            if name not in seen:
                diagnostics.append(Diagnostic(node.span, 'missing_argument', name))

    def visit(node, scope, caller, *, write=False):
        if collect_scopes:
            scope_spans.append(node.span)
        # A name carries either its source parameter or a known set of fields.
        match node:
            case Name():
                if node.name in scope:
                    local_use(node, node.name, scope)
                    return origins.get(node.name)
                if references is not None:
                    references[node.name] = None
                if (node.span.source, node.name) in visible:
                    fn = visible[node.span.source, node.name]
                    if isinstance(fn, Variable):
                        variable_use(node, fn, caller, write)
                        return
                    if isinstance(fn, Effect):
                        diagnostics.append(Diagnostic(node.span, 'unsupported_effect_reference', node.name))
                        return
                    bindings.append((node.span, fn.span))
                    function_refs.append((node, fn))
                else:
                    diagnostics.append(Diagnostic(node.span, 'unresolved_name', node.name))
            case Call():
                head = node.name.partition('.')[0]
                dynamic = node.definition is None and head in scope
                if dynamic:
                    local_use(node, head, scope)
                    target = effect = None
                else:
                    target, effect = resolve(node)
                    if node.definition is not None:
                        # An expansion identifies a binding, not permission to bypass visibility.
                        if effect or (target and (not isinstance(target, Function) or target.span != node.definition)):
                            diagnostics.append(Diagnostic(node.span, 'ambiguous_call_binding', node.name))
                            target = effect = None
                    elif isinstance(target, Variable):
                        variable_use(node, target, caller)
                        target = None
                        dynamic = True
                edges.append(CallSite(caller.name, node, target, dynamic, effect, caller))
                bind_call(node, target or effect)
                for arg in node.args:
                    visit(arg, scope, caller)
                if effect is not None:
                    return environment.fields
            case Sequence():
                for expr in node.items:
                    visit(expr, scope, caller)
            case Record():
                seen = set()
                for key, expr in node.fields:
                    if key.name in seen:
                        diagnostics.append(Diagnostic(key.span, 'duplicate_field', key.name))
                    seen.add(key.name)
                    visit(expr, scope, caller)
                return frozenset(seen)
            case Field(owner=Name(name=head)) if head not in scope and (
                    head in modules or (node.span.source, head) in aliases):
                ref = f'{head}.{node.name}'
                if references is not None:
                    references[ref] = None
                source = aliases.get((node.span.source, head))
                var = functions.get((source, node.name))
                if var is not None and var.private and source != node.span.source:
                    diagnostics.append(Diagnostic(node.span, 'private_name', ref))
                elif isinstance(var, Variable):
                    variable_use(node, var, caller, write)
                else:
                    diagnostics.append(Diagnostic(node.span, 'unresolved_name', ref))
            case Field():
                owner = visit(node.owner, scope, caller)
                if not isinstance(owner, frozenset):
                    deferred_fields.append(node)
                elif node.name not in owner:
                    diagnostics.append(Diagnostic(node.span, 'unresolved_field', node.name))
            case Not():
                visit(node.operand, scope, caller)
            case Binary():
                if node.operator in ('>', '>=', '+', '-'):
                    for operand in (node.left, node.right):
                        if isinstance(operand, Name) and isinstance(origins.get(operand.name), Name):
                            numeric_uses.add(origins[operand.name])
                visit(node.left, scope, caller)
                visit(node.right, scope, caller)
            case Function():
                check_function(node, scope)
            case Readonly():
                if node.initializer is None:
                    visit(node.value, scope, caller)
                else:
                    visit(Assign(node.span, node.value, node.initializer), scope, caller)
            case Assign() | Clone():
                origin = visit(node.value, scope, caller)
                name = node.target.name
                if isinstance(node.target, Field) or (name not in scope and (
                        name in file_names or isinstance(visible.get((node.span.source, name)), Variable))):
                    visit(node.target, scope, caller, write=True)
                    return
                if name in scope:
                    visit(node.target, scope, caller)
                else:
                    scope[name] = node.target
                    if collect_scopes:
                        pending_names.append((len(scope_spans), name))
                if origin is not None:
                    origins[node.target.name] = origin
                else:
                    origins.pop(node.target.name, None)
            case While() | If() | For():
                inner = scope.copy()
                before = origins.copy()
                if isinstance(node, For):
                    visit(node.sequence, scope, caller)
                    inner[node.item.name] = node.item
                    origins.pop(node.item.name, None)
                else:
                    visit(node.condition, scope, caller)
                check_body(node.body, inner, caller, (node.item,) if isinstance(node, For) else ())
                # The body may be skipped. Keep only origins shared by both paths.
                for name in list(origins):
                    if origins[name] != before.get(name):
                        del origins[name]
                if isinstance(node, For) and node.item.name in before:
                    origins[node.item.name] = before[node.item.name]
            case Hole():
                holes[id(caller), id(node)] = HoleSite(node.span, caller.name, owner=caller)
            case Return():
                visit(node.value, scope, caller)
            case StringLiteral():
                diagnostics.append(Diagnostic(node.span, 'unsupported_string', 'string value'))
            case Literal():
                # The seed accepts natural-number counters, not signed integers.
                if type(node.value) is int and node.value < 0:
                    diagnostics.append(Diagnostic(node.span, 'invalid_budget', '须使用非负整数'))
            case _:
                raise TypeError(f'unsupported node: {type(node).__name__}')

    def check_body(body, scope, caller, introduced):
        # Visit indices let nested bodies inherit names without copying a scope per node.
        if collect_scopes:
            mark = len(pending_names)
            pending_names.extend((len(scope_spans), item.name) for item in introduced)
        for statement in body:
            if isinstance(statement, Function):
                if statement.name in scope:
                    diagnostics.append(Diagnostic(statement.span, 'duplicate_definition', statement.name))
                scope[statement.name] = statement
                if collect_scopes:
                    pending_names.append((len(scope_spans), statement.name))
        for statement in body:
            visit(statement, scope, caller)
        if collect_scopes:
            scope_names.extend((start, len(scope_spans), name) for start, name in pending_names[mark:])
            del pending_names[mark:]

    def check_function(fn, outer):
        nonlocal origins
        previous = origins
        origins = previous.copy()
        scope = outer.copy()
        captured = set()
        enclosing.append((outer, captured))
        params = set()
        annotated.update(p for p, t in zip(fn.params, fn.param_types) if t is not None)
        for param in fn.params:
            if param.name in params:
                diagnostics.append(Diagnostic(param.span, 'duplicate_parameter', param.name))
            params.add(param.name)
            scope[param.name] = param
            origins[param.name] = param
        check_body(fn.body, scope, fn, fn.params)
        enclosing.pop()
        if outer:
            captures.append((fn, tuple(sorted(captured))))
        origins = previous

    for var in program.variables:
        visit(var.value, {}, var)
    for fn in program.functions:
        check_function(fn, {})
    # A short-circuited guard must not postpone a counter's input check.
    # A declared entry condition takes precedence over inferred uses on possibly dead paths.
    naturals = frozenset(numeric_uses - annotated)
    by_call = {}
    for edge in edges:
        # The simulator and SDK resolve by Call identity, not structural equality.
        prior = by_call.setdefault(id(edge.call), edge)
        if prior.dynamic != edge.dynamic or prior.target is not edge.target:
            diagnostics.append(Diagnostic(edge.call.span, 'ambiguous_call_binding', edge.call.name))
        target = edge.target
        if target is None:
            continue
        if edge.call.keys:
            params = {param.name: param for param in target.params}
            ordered = (params.get(key.name) for key in edge.call.keys)
        else:
            ordered = target.params
        for arg, param in zip(edge.call.args, ordered):
            if param in naturals and isinstance(arg, Literal) and type(arg.value) is bool:
                diagnostics.append(Diagnostic(arg.span, 'expected_nat', param.name))
    return Analysis(program, environment, tuple(edges), tuple(diagnostics), tuple(bindings), naturals,
                    tuple(function_refs), tuple(captures), tuple(deferred_fields), tuple(holes.values()), type_bindings,
                    tuple(variable_uses), (*visible, *aliases) if collect_scopes else (),
                    tuple(scope_spans), tuple(scope_names))
