"""Resolve transparent aliases in file scope. Check one value at one boundary."""

from graphlib import CycleError, TopologicalSorter

from amoeba_sdk import (
    Diagnostic,
    For,
    Function,
    If,
    RecordType,
    TypeAlias,
    TypeBinary,
    TypeRef,
    While,
)

_BUILTINS = {'自然数', '布尔'}


def type_references(declaration):
    """Traverse file-resolved type names only, including signatures of local functions."""
    stack = [declaration]
    while stack:
        item = stack.pop()
        if isinstance(item, TypeRef):
            if item.name not in _BUILTINS:
                yield item
        elif isinstance(item, TypeAlias):
            stack.append(item.value)
        elif isinstance(item, TypeBinary):
            stack.extend((item.right, item.left))
        elif isinstance(item, RecordType):
            stack.extend(t for _, t in reversed(item.fields))
        elif isinstance(item, (Function, For, If, While)):
            stack.extend(reversed(item.body))
            if isinstance(item, Function):
                stack.append(item.result_type)
                stack.extend(reversed(item.param_types))


def bind_types(program, names, externals, diagnostics, bindings):
    """Only an explicit import can expose an alias from another source."""
    declared = {}
    for alias in program.type_aliases:
        name = alias.name.name
        key = alias.span.source, name
        if key in declared or key in names or name in _BUILTINS or name in externals:
            diagnostics.append(Diagnostic(alias.name.span, 'duplicate_definition', name))
        else:
            declared[key] = alias

    visible = declared.copy()
    modules = {}
    imported = set()
    for imp in program.imports:
        key = imp.span.source, imp.name.name
        if key in declared:
            diagnostics.append(Diagnostic(imp.name.span, 'duplicate_definition', imp.name.name))
        if imp.qualified:
            modules[key] = imp.target
        elif (imp.target, imp.name.name) in declared:
            if key in visible or key in names or imp.name.name in externals:
                diagnostics.append(Diagnostic(imp.name.span, 'duplicate_definition', imp.name.name))
            imported.add(imp)
            alias = declared[imp.target, imp.name.name]
            if alias.private and imp.target != imp.span.source:
                diagnostics.append(Diagnostic(imp.name.span, 'private_name', imp.name.name))
                continue
            visible[key] = alias
            bindings.append((imp.name.span, alias.name.span))
    resolved = []
    graph = TopologicalSorter()
    for item in (*program.type_aliases, *program.functions):
        for ref in type_references(item):
            head, dot, name = ref.name.partition('.')
            key = ref.span.source, head
            target = declared.get((modules.get(key), name)) if dot else visible.get(key)
            if target is None:
                diagnostics.append(Diagnostic(ref.span, 'unknown_type', ref.name))
                continue
            if target.private and ref.span.source != target.span.source:
                diagnostics.append(Diagnostic(ref.span, 'private_name', ref.name))
                continue
            resolved.append((ref, target))
            bindings.append((ref.span, target.name.span))
            if isinstance(item, TypeAlias):
                graph.add((item.span.source, item.name.name), (target.span.source, target.name.name))
    try:
        graph.prepare()
    except CycleError as exc:
        cycle = exc.args[1]
        diagnostics.append(Diagnostic(declared[cycle[0]].name.span, 'cyclic_type',
                                      ' → '.join(name for _, name in cycle)))
    return tuple(resolved), imported


def expand(expr, aliases):
    while isinstance(expr, TypeRef) and expr.name not in _BUILTINS:
        expr = aliases[expr].value
    return expr


def accepts(expr, obj, aliases, owner=None):
    """Inspect only required fields. Unrelated data can contain cycles or operations."""
    expr = expand(expr, aliases)
    if isinstance(expr, TypeRef):
        if expr.name == '自然数':
            return type(obj.data) is int and obj.data >= 0
        return type(obj.data) is bool
    if isinstance(expr, RecordType):
        return (obj.operation is None and isinstance(obj.data, dict)
                and all(name.name in obj.data and obj.visible(name.name, owner)
                        and accepts(t, obj.data[name.name], aliases, owner) for name, t in expr.fields))
    if expr.operator == '∩':
        return accepts(expr.left, obj, aliases, owner) and accepts(expr.right, obj, aliases, owner)
    return accepts(expr.left, obj, aliases, owner) or accepts(expr.right, obj, aliases, owner)
