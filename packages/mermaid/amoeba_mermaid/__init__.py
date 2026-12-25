"""Source-linked control flow for the seed's loops and internal tail calls."""

from dataclasses import dataclass

from amoeba_sdk import (
    Analysis,
    Artifact,
    Assign,
    Binary,
    Call,
    Expression,
    Field,
    Function,
    Literal,
    Name,
    Not,
    Requirement,
    Return,
    Span,
    Unsupported,
    While,
)
from mermaid_graph import json_to_mermaid


@dataclass(frozen=True)
class Node:
    id: int
    kind: str
    label: str
    operation: Function | Assign | Return | Expression

    @property
    def span(self) -> Span:
        return self.operation.span


@dataclass(frozen=True)
class Edge:
    source: int
    target: int
    condition: bool | None  # None means unconditional


@dataclass(frozen=True)
class Graph:
    nodes: tuple[Node, ...]
    edges: tuple[Edge, ...]
    unchecked: tuple[Requirement, ...] = ()


def _value(expr: Expression) -> str:
    match expr:
        case Name():
            return expr.name
        case Field():
            return f'{_value(expr.owner)}.{expr.name}'
        case Literal():
            return str(expr.value).lower()
        case Not():
            return f'¬{_value(expr.operand)}'
        case Binary(operator='and' | 'or'):
            op = '∧' if expr.operator == 'and' else '∨'
            return f'({_value(expr.left)} {op} {_value(expr.right)})'
        case Binary(operator='+' | '-' | '>'):
            return f'({_value(expr.left)} {expr.operator} {_value(expr.right)})'
        case _:
            raise Unsupported(expr.span, 'expected a pure value or comparison')


def _known_false(test: Expression, constants: dict[str, int | bool]) -> bool:
    match test:
        case Literal(value=False):
            return True
        case Name(name=name):
            return constants.get(name) is False
        case Binary(left=Name(name=name), operator='>', right=Literal(value=limit)):
            return name in constants and constants[name] <= limit
    return False


def graph(analysis: Analysis, entry: str, *, reachable=False, model_only=False) -> Graph:
    """Build from entry (node 0). Reachability prunes guards refuted by literal arguments."""
    if analysis.diagnostics:
        error = analysis.diagnostics[0]
        raise Unsupported(error.span, f'{error.code}: {error.message}')

    unchecked = analysis.program.check_requirements('Mermaid', model_only=model_only)
    nodes = []
    edges = []

    # Pending exits are (source, condition) pairs until the next statement is known.
    def link(exits: list[tuple[int, bool | None]], target: int):
        edges.extend(Edge(source, target, condition) for source, condition in exits)

    def emit(exits, kind, label, operation):
        node = Node(len(nodes), kind, label, operation)
        link(exits, node.id)
        nodes.append(node)
        return node.id

    def guard(test, exits, constants):
        if isinstance(test, Not):
            yes, no = guard(test.operand, exits, constants)
            return no, yes
        if isinstance(test, Binary) and test.operator in ('and', 'or'):
            yes, no = guard(test.left, exits, constants)
            if test.operator == 'and' and yes:
                passed, failed = guard(test.right, yes, constants)
                return passed, no + failed
            if test.operator == 'or' and no:
                passed, failed = guard(test.right, no, constants)
                return yes + passed, failed
            return yes, no
        match test:
            case Name() | Field() | Literal(value=bool()) | Binary(operator='>'):
                node = emit(exits, 'test', _value(test), test)
            case _:
                raise Unsupported(test.span, 'expected a boolean guard')
        yes = [] if reachable and _known_false(test, constants) else [(node, True)]
        no = [] if reachable and isinstance(test, Literal) and test.value is True else [(node, False)]
        return yes, no

    def block(statements, exits, constants, stack):
        for stmt in statements:
            if not exits:
                break
            if isinstance(stmt, While):
                head, first_edge = len(nodes), len(edges)
                passes, failures = guard(stmt.condition, exits, constants)
                if passes:
                    # Entry facts can rule out the entire loop, not later exits from its shared guard.
                    if reachable and constants:
                        del nodes[head:]
                        del edges[first_edge:]
                        constants.clear()
                        passes, failures = guard(stmt.condition, exits, constants)
                    link(block(stmt.body, passes, {}, stack), head)
                exits = failures
                continue

            if not isinstance(stmt, (Assign, Return)):
                raise Unsupported(stmt.span, 'unsupported statement')
            if isinstance(stmt, Assign) and isinstance(stmt.target, Field):
                raise Unsupported(stmt.target.span, 'field writes require the simulator')
            value = stmt.value
            if isinstance(value, Call):
                args = list(map(_value, value.args))
                if value.keys:
                    args = [f'{key.name}={arg}' for key, arg in zip(value.keys, args, strict=True)]
                label = f'{value.name}({", ".join(args)})'
                fn = analysis.callee(value)
                if isinstance(stmt, Return):
                    if fn is None or fn.span in stack:
                        raise Unsupported(value.span, 'expected a non-recursive internal tail call')
                    node = emit(exits, 'tail_call', label, value)
                    arguments = {
                        param.name: arg.value
                        for param, arg in zip(fn.params, value.arguments_for(fn), strict=True)
                        if isinstance(arg, Literal)
                    }
                    if block(fn.body, [(node, None)], arguments, stack + (fn.span,)):
                        raise Unsupported(fn.span, 'control reaches end without return')
                    return []
                if fn is not None:
                    raise Unsupported(value.span, 'internal calls must be in tail position')
                node = emit(exits, 'call', f'{stmt.target.name} = {label}', value)
            elif isinstance(stmt, Return):
                emit(exits, 'return', f'return {_value(value)}', stmt)
                return []
            else:
                node = emit(exits, 'assign', f'{stmt.target.name} = {_value(value)}', stmt)
            if isinstance(value, Name) and value.name in constants:
                constants[stmt.target.name] = constants[value.name]
            else:
                constants.pop(stmt.target.name, None)
            exits = [(node, None)]
        return exits

    fn = analysis.definition(entry)
    start = emit([], 'entry', f'{entry}({", ".join(p.name for p in fn.params)})', fn)
    if block(fn.body, [(start, None)], {}, (fn.span,)):
        raise Unsupported(fn.span, 'control reaches end without return')
    return Graph(tuple(nodes), tuple(edges), unchecked)


def _node(identifier: str, label: str, shape: str = 'rect') -> dict:
    return {'id': identifier, 'label': f'"{label}"', 'shape': shape}


def _link(source: str, target: str, label: str | None, line_type: str = 'solid') -> dict:
    return {'source': source, 'target': target, 'label': label, 'line_type': line_type}


def _serialize(nodes: list[dict], links: list[dict]) -> str:
    lines = json_to_mermaid({'nodes': nodes, 'links': links}).splitlines()
    # Origins require one line per node and link, without the serializer's separator.
    if links and lines.pop(1 + len(nodes)) != '':
        raise ValueError('expected Mermaid separator before links')
    if len(lines) != 1 + len(nodes) + len(links):
        raise ValueError('unexpected Mermaid line count')
    return '\n'.join(lines) + '\n'


def generate(analysis: Analysis, entry: str, *, reachable=False, model_only=False) -> Artifact:
    flow = graph(analysis, entry, reachable=reachable, model_only=model_only)
    nodes = []
    links = []
    spans = [flow.nodes[0].span]
    for node in flow.nodes:
        nodes.append(_node(f'n{node.id}', node.label, 'diamond' if node.kind == 'test' else 'rect'))
        spans.append(node.span)
    for edge in flow.edges:
        label = None if edge.condition is None else str(edge.condition).lower()
        links.append(_link(f'n{edge.source}', f'n{edge.target}', label))
        spans.append(flow.nodes[edge.source].span)
    return Artifact(_serialize(nodes, links), tuple(enumerate(spans, 1)), unchecked=flow.unchecked)
