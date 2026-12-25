"""Public, immutable program values. Offsets count Unicode code points."""

from __future__ import annotations

from dataclasses import dataclass, fields, is_dataclass


@dataclass(frozen=True)
class Span:
    source: str
    start: int
    end: int  # exclusive

    def __post_init__(self):
        if not 0 <= self.start <= self.end:
            raise ValueError('invalid source range')


@dataclass(frozen=True)
class Diagnostic:
    span: Span
    code: str
    message: str


@dataclass(frozen=True)
class Requirement:
    """A requested implementation choice or an external protocol obligation."""
    span: Span
    kind: str
    value: str
    origin: str = 'author'

    def __post_init__(self):
        if self.origin not in ('author', 'protocol'):
            raise ValueError('expected author or protocol')
        if not all(isinstance(field, str) and field.strip() for field in (self.kind, self.value)):
            raise ValueError('a requirement needs a kind and value')


@dataclass(frozen=True)
class Artifact:
    text: str
    origins: tuple[tuple[int, Span], ...]  # one-based output line, original source
    counted: str | None = None
    unchecked: tuple[Requirement, ...] = ()


class Unsupported(ValueError):
    def __init__(self, span: Span, reason: str):
        super().__init__(reason)
        self.span = span


@dataclass(frozen=True)
class LayoutToken:
    """Ordered source ranges. Only operator tokens permit a change of spelling."""
    span: Span
    role: str  # open, close, protected, operator; zero-width push/pop for implicit blocks
    key: str = ''


def same_structure(before: Program, after: Program) -> bool:
    """Ignore offsets, but retain source identities, node types and ordered operands."""
    stack = [(before, after)]
    while stack:
        a, b = stack.pop()
        if type(a) is not type(b):
            return False
        if isinstance(a, Span):
            if a.source != b.source:
                return False
        elif is_dataclass(a):
            stack.extend((getattr(a, f.name), getattr(b, f.name)) for f in fields(a))
        elif isinstance(a, tuple):
            if len(a) != len(b):
                return False
            stack.extend(zip(a, b))
        elif a != b:
            return False
    return True


def format_source(text: str, source: str, read_layout, spellings, *, indent='\t') -> str:
    """Apply a selected dialect's local rules without following imports or writing files."""
    def render(raw):
        program, tokens, errors = read_layout(raw, source)
        if errors:
            raise Unsupported(errors[0].span, errors[0].message)
        out = []
        roles = []
        end = depth = 0
        for token in tokens:
            span = token.span
            if token.role in ('push', 'pop'):
                # Implicit block boundaries do not consume a gap or authorize a text edit.
                if span != Span(source, end, end) or token.key:
                    raise Unsupported(span, '隐式块边界须紧跟已读符号')
                depth += 1 if token.role == 'push' else -1
                if depth < 0:
                    raise Unsupported(span, '缩进层次不匹配')
                roles.append((token.role, '', ''))
                continue
            if span.source != source or not end <= span.start < span.end <= len(raw):
                raise Unsupported(Span(source, end, end), '排印范围越界或重叠')
            gap = raw[end:span.start]
            if gap.strip():
                raise Unsupported(Span(source, end, span.start), '存在未识别的原文')
            if token.role == 'close':
                depth -= 1
                if depth < 0:
                    raise Unsupported(span, '缩进层次不匹配')
            line = max(gap.rfind('\n'), gap.rfind('\r')) + 1
            if line or not end:
                gap = gap[:line] + indent * depth
            value = raw[span.start:span.end]
            if token.role == 'operator':
                if not token.key or not spellings.get(token.key):
                    raise Unsupported(span, '缺少方言排印规则')
                value = spellings[token.key]
            elif token.role == 'open':
                depth += 1
            elif token.role not in ('close', 'protected'):
                raise Unsupported(span, '无法识别的排印角色')
            roles.append((token.role, token.key, value))
            out.extend((gap, value))
            end = span.end
        if depth or raw[end:].strip():
            raise Unsupported(Span(source, end, len(raw)), '排印范围不完整')
        out.append(raw[end:])
        return program, roles, ''.join(out)

    if indent.strip(' \t'):
        raise ValueError('indent must be whitespace')
    before, roles, result = render(text)
    after, checked, second = render(result)
    if roles != checked or second != result or not same_structure(before, after):
        raise Unsupported(Span(source, 0, 0), '排印后结构、次序或原文不一致')
    return result


@dataclass(frozen=True)
class Effect:
    """An external operation, not permission to perform it. None means unknown arity."""
    name: str
    params: tuple[Name, ...] | None = None
    span: Span | None = None
    private: bool = False

    def __post_init__(self):
        if self.params and len({p.name for p in self.params}) != len(self.params):
            raise ValueError(f'duplicate effect parameter: {self.name}')


@dataclass(frozen=True)
class Environment:
    version: str
    externals: frozenset[str] = frozenset()
    fields: frozenset[str] = frozenset()
    effects: tuple[Effect, ...] = ()

    def __post_init__(self):
        if len({e.name for e in self.effects}) != len(self.effects):
            raise ValueError('duplicate effect declaration')


@dataclass(frozen=True)
class Literal:
    span: Span
    value: int | bool


@dataclass(frozen=True)
class StringLiteral:
    """Decoded source text, distinct from a simulated external response code."""
    span: Span
    value: str


@dataclass(frozen=True)
class Name:
    span: Span
    name: str


@dataclass(frozen=True)
class Field:
    span: Span
    owner: Expression
    name: str


@dataclass(frozen=True)
class Binary:
    span: Span
    left: Expression
    operator: str
    right: Expression


@dataclass(frozen=True)
class Not:
    span: Span
    operand: Expression


@dataclass(frozen=True)
class Call:
    span: Span
    name: str
    args: tuple[Expression, ...]
    keys: tuple[Name, ...] = ()  # empty for positional SDK calls from other frontends
    definition: Span | None = None  # expansion requires this visible file definition

    def arguments_for(self, function: Function) -> tuple[Expression, ...]:
        """Inspect a bound call in parameter order, never for evaluation."""
        if not self.keys:
            return self.args
        by_name = {key.name: arg for key, arg in zip(self.keys, self.args, strict=True)}
        return tuple(by_name[param.name] for param in function.params)


@dataclass(frozen=True)
class Record:
    span: Span
    fields: tuple[tuple[Name, Expression], ...]
    private_members: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Sequence:
    span: Span
    items: tuple[Expression, ...]


type Expression = Literal | StringLiteral | Name | Field | Binary | Not | Call | Record | Sequence


def _natural(value: object) -> bool:
    return type(value) is int and value >= 0


def _check_origins(origins: tuple[int, ...]) -> None:
    if not isinstance(origins, tuple) or not origins or any(not _natural(i) for i in origins):
        raise ValueError('origins must be a non-empty tuple of natural numbers')


def _check_attributes(attributes: tuple[tuple[str, int | bool], ...]) -> None:
    if not isinstance(attributes, tuple):
        raise TypeError('attributes must be a tuple')
    names = set()
    for item in attributes:
        if not isinstance(item, tuple) or len(item) != 2:
            raise TypeError('attributes must contain name/value pairs')
        name, value = item
        if not isinstance(name, str) or not name or name in names:
            raise ValueError('attribute names must be non-empty and unique')
        if not (type(value) is bool or _natural(value)):
            raise ValueError('attribute values must be natural numbers or booleans')
        names.add(name)


@dataclass(frozen=True)
class Vertex:
    id: int
    origins: tuple[int, ...]
    attributes: tuple[tuple[str, int | bool], ...] = ()

    def __post_init__(self):
        if not _natural(self.id):
            raise ValueError('vertex id must be a natural number')
        _check_origins(self.origins)
        _check_attributes(self.attributes)


@dataclass(frozen=True)
class Edge:
    id: int
    source: int
    target: int
    condition: int
    origins: tuple[int, ...]
    attributes: tuple[tuple[str, int | bool], ...] = ()

    def __post_init__(self):
        if any(not _natural(value) for value in (self.id, self.source, self.target, self.condition)):
            raise ValueError('edge id, endpoints, and condition must be natural numbers')
        _check_origins(self.origins)
        _check_attributes(self.attributes)


@dataclass(frozen=True)
class Graph:
    vertices: tuple[Vertex, ...]
    edges: tuple[Edge, ...]
    sources: tuple[Span, ...]

    def __post_init__(self):
        if not all(isinstance(values, tuple) for values in (self.vertices, self.edges, self.sources)):
            raise ValueError('graph collections must be tuples')
        if any(not isinstance(vertex, Vertex) for vertex in self.vertices):
            raise ValueError('vertices must contain Vertex values')
        if any(not isinstance(edge, Edge) for edge in self.edges):
            raise ValueError('edges must contain Edge values')
        if any(not isinstance(source, Span) for source in self.sources):
            raise ValueError('sources must contain Span values')
        if any(not isinstance(source.source, str) or not _natural(source.start) or not _natural(source.end)
               or source.start > source.end for source in self.sources):
            raise ValueError('sources must contain immutable valid spans')
        vertex_ids = {vertex.id for vertex in self.vertices}
        if len(vertex_ids) != len(self.vertices):
            raise ValueError('vertex ids must be unique')
        if len({edge.id for edge in self.edges}) != len(self.edges):
            raise ValueError('edge ids must be unique')
        for item in (*self.vertices, *self.edges):
            if any(origin >= len(self.sources) for origin in item.origins):
                raise ValueError('origin index is outside sources')
        if any(edge.source not in vertex_ids or edge.target not in vertex_ids for edge in self.edges):
            raise ValueError('edge endpoint does not identify a vertex')

    def expression(self, span: Span) -> Record:
        def named(name: str, value: Expression) -> tuple[Name, Expression]:
            return Name(span, name), value

        def literal(value: int | bool) -> Literal:
            return Literal(span, value)

        def sequence(values: tuple[Expression, ...]) -> Sequence:
            return Sequence(span, values)

        def attributes(values: tuple[tuple[str, int | bool], ...]) -> Record:
            return Record(span, tuple(named(key, literal(value)) for key, value in values))

        vertices = Sequence(span, tuple(Record(span, (
            named('编号', literal(vertex.id)),
            named('来源', sequence(tuple(literal(i) for i in vertex.origins))),
            named('属性', attributes(vertex.attributes)),
        )) for vertex in self.vertices))
        edges = Sequence(span, tuple(Record(span, (
            named('编号', literal(edge.id)),
            named('起点', literal(edge.source)),
            named('终点', literal(edge.target)),
            named('条件', literal(edge.condition)),
            named('来源', sequence(tuple(literal(i) for i in edge.origins))),
            named('属性', attributes(edge.attributes)),
        )) for edge in self.edges))
        return Record(span, (named('顶点', vertices), named('边', edges)))


def align_sources(*graphs: Graph) -> tuple[Graph, ...]:
    """Share one ordered source table, distinguishing tables and graphs by identity."""
    from dataclasses import replace

    if all(graph.sources is graphs[0].sources for graph in graphs):
        return graphs

    offsets: dict[int, int] = {}
    spans: list[Span] = []
    for graph in graphs:
        table = id(graph.sources)
        if table not in offsets:
            offsets[table] = len(spans)
            spans.extend(graph.sources)

    sources = tuple(spans)
    aligned: dict[int, Graph] = {}
    for graph in graphs:
        if id(graph) in aligned:
            continue
        offset = offsets[id(graph.sources)]
        vertices, edges = graph.vertices, graph.edges
        if offset:
            vertices = tuple(replace(v, origins=tuple(i + offset for i in v.origins)) for v in vertices)
            edges = tuple(replace(e, origins=tuple(i + offset for i in e.origins)) for e in edges)
        aligned[id(graph)] = Graph(vertices, edges, sources)
    return tuple(aligned[id(graph)] for graph in graphs)


@dataclass(frozen=True)
class Assign:
    span: Span
    target: Name | Field
    value: Expression


@dataclass(frozen=True)
class Readonly:
    span: Span
    value: Name
    initializer: Expression | None = None


@dataclass(frozen=True)
class Clone:
    span: Span
    target: Name
    value: Name


@dataclass(frozen=True)
class While:
    span: Span
    condition: Expression
    body: tuple[Statement, ...]


@dataclass(frozen=True)
class If:
    span: Span
    condition: Expression
    body: tuple[Statement, ...]


@dataclass(frozen=True)
class For:
    span: Span
    item: Name
    sequence: Expression
    body: tuple[Statement, ...]


@dataclass(frozen=True)
class Return:
    span: Span
    value: Expression


@dataclass(frozen=True)
class Hole:
    span: Span


@dataclass(frozen=True)
class HoleSite:
    span: Span
    function: str
    code: str = 'explicit_hole'
    effects: str = 'unknown'
    owner: Function | None = None


type Statement = Assign | While | If | For | Return | Function | Readonly | Clone | Hole


@dataclass(frozen=True)
class TypeRef:
    span: Span
    name: str


@dataclass(frozen=True)
class RecordType:
    span: Span
    fields: tuple[tuple[Name, TypeExpr], ...]

    def __post_init__(self):
        if len({key.name for key, _ in self.fields}) != len(self.fields):
            raise ValueError('duplicate field in record type')


@dataclass(frozen=True)
class TypeBinary:
    span: Span
    left: TypeExpr
    operator: str
    right: TypeExpr

    def __post_init__(self):
        if self.operator not in ('∩', '∪'):
            raise ValueError('expected ∩ or ∪ in a type expression')


type TypeExpr = TypeRef | RecordType | TypeBinary


@dataclass(frozen=True)
class TypeAlias:
    span: Span
    name: Name
    value: TypeExpr
    private: bool = False


@dataclass(frozen=True)
class Function:
    span: Span
    name: str
    params: tuple[Name, ...]
    body: tuple[Statement, ...]
    param_types: tuple[TypeExpr | None, ...] = ()
    result_type: TypeExpr | None = None
    private: bool = False

    def __post_init__(self):
        if self.param_types and len(self.param_types) != len(self.params):
            raise ValueError('parameter annotations must align with their parameters')


@dataclass(frozen=True)
class Import:
    span: Span
    path: str
    name: Name  # imported definition, or the file alias when qualified
    qualified: bool = False
    target: str | None = None  # source identity resolved by the host


@dataclass(frozen=True)
class Variable:
    """One file binding. Its initializer is an expression, not a precomputed value."""
    span: Span
    name: str
    value: Expression
    private: bool = False


@dataclass(frozen=True)
class Program:
    functions: tuple[Function, ...]
    imports: tuple[Import, ...] = ()
    root: str | None = None
    effects: tuple[Effect, ...] = ()
    requirements: tuple[Requirement, ...] = ()
    type_aliases: tuple[TypeAlias, ...] = ()
    variables: tuple[Variable, ...] = ()
    # A selected slice can omit an imported function body but must still enter its file.
    initialization_only: tuple[Import, ...] = ()

    def initializers(self, source: str):
        """Yield file variables and the import path of their first visit, without evaluation."""
        if not self.variables:
            return
        by_source = {}
        for item in (*self.imports, *self.initialization_only, *self.variables):
            by_source.setdefault(item.span.source, []).append(item)
        seen = set()
        pending = [(source, ())]
        while pending:
            item, path = pending.pop()
            if isinstance(item, Variable):
                yield item, path
                continue
            if isinstance(item, Import):
                path = (*path, item.span)
                item = item.target
            if item not in seen:
                seen.add(item)
                pending.extend((child, path) for child in sorted(
                    by_source.get(item, ()), key=lambda node: node.span.start, reverse=True))

    def __post_init__(self):
        if any(e.span is None or e.params is None for e in self.effects):
            raise ValueError('source effect requires a location and parameter list')

    def annotated_functions(self):
        """Include methods and local definitions without evaluating their bodies."""
        pending = list(reversed(self.functions))
        while pending:
            item = pending.pop()
            if isinstance(item, Function) and (any(item.param_types) or item.result_type is not None):
                yield item
            if isinstance(item, (Function, If, While, For)):
                pending.extend(reversed(item.body))

    def check_requirements(self, target: str, *, supported=(), model_only=False, supports_types=False,
                           supports_variables=False, supports_private=False) -> tuple[Requirement, ...]:
        """Targets must account for each requirement or explicitly return a partial model."""
        if not supports_private:
            for decl in (*self.functions, *self.type_aliases, *self.variables, *self.effects):
                if decl.private:
                    raise Unsupported(decl.span, f'{target} cannot preserve private names')
            for fn in self.functions:
                for stmt in fn.body:
                    if isinstance(stmt, Assign) and isinstance(stmt.value, Record) and stmt.value.private_members:
                        raise Unsupported(stmt.span, f'{target} cannot preserve private members')
        if self.variables and not supports_variables:
            raise Unsupported(self.variables[0].span, f'{target} cannot preserve module variables')
        if not supports_types:
            for fn in self.annotated_functions():
                annotation = next(t for t in (*fn.param_types, fn.result_type) if t is not None)
                raise Unsupported(annotation.span, f'{target} cannot preserve type checks')
        gaps = tuple(req for req in self.requirements if req not in supported)
        if gaps and model_only is not True:
            req = gaps[0]
            raise Unsupported(req.span, f'{target} cannot preserve {req.origin} {req.kind}={req.value}')
        return gaps


@dataclass(frozen=True)
class ContractCheck:
    """A boundary observation, not an invariant of a mutable object."""
    function: str
    phase: str
    annotation: TypeExpr
    path: tuple[Span, ...]
    passed: bool


@dataclass(frozen=True)
class CallSite:
    caller: str
    call: Call
    target: Function | None = None
    dynamic: bool = False
    effect: Effect | None = None
    owner: Function | Variable | None = None


@dataclass(frozen=True)
class VariableUse:
    owner: Function | Variable
    reference: Name | Field | Call
    target: Variable
    write: bool


@dataclass(frozen=True)
class EffectPath:
    """One static witness to a possible interaction or an unknown boundary."""
    calls: tuple[CallSite, ...]
    span: Span
    reason: str
    effect: Effect | None = None


@dataclass(frozen=True)
class Analysis:
    program: Program
    environment: Environment
    calls: tuple[CallSite, ...]
    diagnostics: tuple[Diagnostic, ...]
    bindings: tuple[tuple[Span, Span], ...] = ()  # reference, definition
    natural_parameters: frozenset[Name] = frozenset()
    function_uses: tuple[tuple[Name, Function], ...] = ()
    closure_bindings: tuple[tuple[Function, tuple[str, ...]], ...] = ()
    deferred_fields: tuple[Field, ...] = ()
    holes: tuple[HoleSite, ...] = ()
    type_bindings: tuple[tuple[TypeRef, TypeAlias], ...] = ()
    variable_uses: tuple[VariableUse, ...] = ()
    file_names: tuple[tuple[str, str], ...] = ()
    scope_spans: tuple[Span, ...] = ()  # binder preorder, including expressions
    scope_names: tuple[tuple[int, int, str], ...] = ()  # [first visit, past last visit), name

    def completions_at(self, source: str, offset: int) -> tuple[str, ...]:
        """Known names at the innermost visited node, in Unicode code points."""
        for index in reversed(range(len(self.scope_spans))):
            span = self.scope_spans[index]
            if span.source == source and span.start <= offset < span.end:
                names = {name for file, name in self.file_names if file == source}
                names.update(name for start, end, name in self.scope_names if start <= index < end)
                return tuple(sorted(names))
        return ()

    @property
    def function_refs(self) -> tuple[tuple[Span, Function], ...]:
        return tuple((node.span, target) for node, target in self.function_uses)

    @property
    def captures(self) -> tuple[tuple[Span, tuple[str, ...]], ...]:
        return tuple((fn.span, names) for fn, names in self.closure_bindings)

    def uses_of(self, definition: Span) -> tuple[Span, ...]:
        return tuple(ref for ref, target in self.bindings if target == definition)

    def definition(self, name: str, *, source: str | None = None) -> Function:
        if source is None:
            source = self.program.root
        matches = [fn for fn in self.program.functions
                   if fn.name == name and (source is None or fn.span.source == source)]
        if len(matches) != 1:
            raise LookupError(name)
        return matches[0]

    def callee(self, call: Call) -> Function | None:
        """Resolve a call from this analysis, never by its spelling alone."""
        for site in self.calls:
            if site.call is call:
                if site.dynamic:
                    raise Unsupported(call.span, 'requires runtime method or callable resolution')
                return site.target
        raise LookupError(call.span)

    def direct_effects(self, name: str, *, source: str | None = None) -> frozenset[str]:
        """Known direct external calls only. An empty set does not establish purity."""
        fn = self.definition(name, source=source)
        return frozenset(edge.call.name for edge in self.calls
                         if edge.owner is fn and edge.effect is not None)
