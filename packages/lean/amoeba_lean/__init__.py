"""Translate a forwarding entry and a single decrementing retry loop to Lean 4.

The request argument is fixed across calls, so a total response function indexed
from zero replaces the external operation. The only response field tests for T.
Amoeba.run budget responses and Amoeba.entry responses return (result, count),
where count is the number of completed calls, not the number of retries.
"""

from amoeba_sdk import (
    Analysis, Artifact, Assign, Binary, Call, Expression, Field, Literal, Name,
    Return, Unsupported, While,
)


def _natural(node: Expression) -> int:
    if not isinstance(node, Literal) or type(node.value) is not int or node.value < 0:
        raise Unsupported(node.span, 'expected a natural number literal')
    return node.value


def _request(node: Expression, argument: str) -> Call:
    match node:
        case Call(args=(Name(name=arg),)) if arg == argument:
            return node
    raise Unsupported(node.span, 'expected a request with the unchanged argument')


def generate(analysis: Analysis, entry: str, *, model_only=False) -> Artifact:
    """Emit definitions only; callers supply independent propositions."""
    if analysis.diagnostics:
        error = analysis.diagnostics[0]
        raise Unsupported(error.span, error.code)

    start = analysis.definition(entry)
    unchecked = analysis.program.check_requirements('Lean', model_only=model_only)
    match start.params, start.body:
        case (param,), (Return(value=Call() as call),):
            pass
        case _:
            raise Unsupported(start.span, 'expected a forwarding entry with a budget')
    fn = analysis.callee(call)
    if fn is None:
        raise Unsupported(call.span, 'expected a local function')
    match call.arguments_for(fn):
        case (Name(name=arg), actual) if arg == param.name:
            budget = _natural(actual)
        case _:
            raise Unsupported(call.span, 'expected a forwarding entry with a budget')
    argument, maximum = fn.params
    counter = maximum
    body = fn.body
    if any(isinstance(stmt, Assign) and isinstance(stmt.target, Field) for stmt in body):
        raise Unsupported(fn.span, 'expected local variables, not field writes')
    if len(body) == 4 and isinstance(body[0], Assign):
        copy = body[0]
        if (not isinstance(copy.value, Name) or copy.value.name != maximum.name
                or copy.target.name in (argument.name, maximum.name)):
            raise Unsupported(copy.span, 'expected a local copy of the budget')
        counter = copy.target
        body = body[1:]
    match body:
        case (Assign() as initial, While() as loop, Return() as exit_):
            result = initial.target.name
        case _:
            raise Unsupported(fn.span, 'expected an initial request, loop and return')
    if result in (argument.name, maximum.name, counter.name):
        raise Unsupported(initial.target.span, 'expected a fresh response variable')
    first = _request(initial.value, argument.name)
    if analysis.callee(first) is not None:
        raise Unsupported(first.span, 'expected an external request')
    if not isinstance(exit_.value, Name) or exit_.value.name != result:
        raise Unsupported(exit_.value.span, 'expected the last response')

    match loop.condition:
        case Binary(left=Field(owner=Name(name=owner), name=field), operator='and',
                    right=Binary(left=Name(name=test), operator='>', right=limit)) if (
            owner == result and analysis.environment.fields == {field} and test == counter.name
        ):
            threshold = _natural(limit)
        case _:
            raise Unsupported(loop.condition.span, 'expected timeout and a budget threshold')

    match loop.body:
        case (
            Assign(target=Name(), value=Binary(left=Name(name=old), operator='-', right=amount)) as step,
            Assign(target=Name()) as update,
        ) if old == counter.name == step.target.name:
            if _natural(amount) != 1:
                raise Unsupported(step.span, 'expected a unit budget decrement')
            retry = _request(update.value, argument.name)
        case _:
            raise Unsupported(loop.span, 'expected a budget decrement followed by a request')
    if (analysis.callee(retry) is not None or retry.name != first.name or update.target.name != result
            or [k.name for k in retry.keys] != [k.name for k in first.keys]):
        raise Unsupported(update.span, 'expected the same request and response variable')

    lines = [
        ('namespace Amoeba', start.span),
        ('inductive Response where', first.span),
        ('  | T | S | D', first.span),
        ('  deriving DecidableEq, Repr', first.span),
        ('', None),
        ('def loop (responses : Nat → Response) (current : Response) (count : Nat) :', loop.span),
        ('    Nat → Response × Nat', loop.span),
        ('  | 0 => (current, count)', exit_.span),
        ('  | r + 1 =>', loop.span),
        (f'    if current = .T ∧ r + 1 > {threshold} then  -- {field!r}', loop.condition.span),
        (f'      let next := responses count  -- {retry.name!r}', retry.span),
        ('      loop responses next (count + 1) r', step.span),
        ('    else (current, count)', exit_.span),
        ('', None),
        (f'-- {fn.name!r}', fn.span),
        ('def run (budget : Nat) (responses : Nat → Response) : Response × Nat :=', fn.span),
        (f'  loop responses (responses 0) 1 budget  -- {first.name!r}', first.span),
        ('', None),
        (f'-- {start.name!r}', start.span),
        ('def entry (responses : Nat → Response) : Response × Nat :=', call.span),
        (f'  run {budget} responses', actual.span),
        ('end Amoeba', start.span),
    ]
    return Artifact(
        ''.join(line + '\n' for line, _ in lines),
        tuple((i, span) for i, (_, span) in enumerate(lines, 1) if span is not None),
        counted='completed_calls', unchecked=unchecked,
    )
