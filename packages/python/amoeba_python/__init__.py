"""Translate analyzed program values to a standalone Python simulation."""

from unicodedata import normalize

from amoeba_sdk import (
    Analysis, Artifact, Assign, Binary, Call, Expression, Field, If, Literal, Name, Not,
    Return, Unsupported, While,
)


_RUNTIME = '''class Exhausted(Exception):
    pass


def nat(value):
    if type(value) is not int or value < 0:
        raise ValueError('expected a natural number')
    return value


def boolean(value):
    if type(value) is not bool:
        raise ValueError('expected a boolean')
    return value


def timeout(response):
    if response not in ('T', 'S', 'D'):
        raise ValueError('expected a response')
    return response == 'T'


def run(args, responses):
    if any(response not in ('T', 'S', 'D') for response in responses):
        raise ValueError('expected a response')
    for arg in args:
        if type(arg) in (int, float):
            nat(arg)
    events = []

    def request(operation, start, end, *arguments, source=None):
        location = [start, end] if source is None else [source, start, end]
        if len(events) == len(responses):
            raise Exhausted(*location)
        response = responses[len(events)]
        events.append([operation, *location, response])
        return response
'''

_MAIN = '''    except Exhausted as missing:
        report.update(error='responses_exhausted', next_request=len(events) + 1,
                      span=list(missing.args))
    report.update(consumed=responses[:len(events)], remaining=responses[len(events):])
    return report


if __name__ == '__main__':
    import json
    import sys

    inputs = json.load(sys.stdin)
    print(json.dumps(run(inputs['args'], inputs['responses'])))
'''


def _identifier(node):
    # Python normalizes identifiers; distinct source names must not alias.
    if not node.name.isidentifier() or normalize('NFKC', node.name) != node.name:
        raise Unsupported(node.span, 'unsupported Python identifier')
    return node.name


def generate(analysis: Analysis, entry: str, *, model_only=False) -> Artifact:
    if analysis.diagnostics:
        error = analysis.diagnostics[0]
        raise Unsupported(error.span, error.code)
    target = analysis.definition(entry)
    unchecked = analysis.program.check_requirements('Python', model_only=model_only)
    if analysis.function_refs:
        raise Unsupported(analysis.function_refs[0][0], 'first-class operations require the simulator')
    env = analysis.environment
    lines = _RUNTIME.splitlines()
    origins = []
    sources = dict.fromkeys(fn.span.source for fn in analysis.program.functions)
    prefixes = {source: f'{i}_' if len(sources) > 1 else '' for i, source in enumerate(sources)}

    def function_name(fn):
        return f'fn_{prefixes[fn.span.source]}{_identifier(fn)}'

    def origin(node):
        origins.append((len(lines) + 1, node.span))

    def condition(node: Expression) -> str:
        value = expression(node)
        match node:
            case Field() | Not() | Binary(operator='and' | 'or' | '>' | '>='):
                return value
        return f'boolean({value})'

    def expression(node: Expression) -> str:
        origin(node)
        match node:
            case Literal() if type(node.value) is bool or (type(node.value) is int and node.value >= 0):
                return repr(node.value)
            case Name():
                return f'v_{_identifier(node)}'
            case Field() if env.fields == {node.name}:
                return f'timeout({expression(node.owner)})'
            case Not():
                return f'(not {condition(node.operand)})'
            case Binary(operator='and' | 'or'):
                return f'({condition(node.left)} {node.operator} {condition(node.right)})'
            case Binary(operator=op) if op in ('+', '-', '>', '>='):
                value = f'(nat({expression(node.left)}) {op} nat({expression(node.right)}))'
                return f'nat{value}' if op == '-' else value
            case Call():
                args = [expression(arg) for arg in node.args]
                fn = analysis.callee(node)
                if fn is None:
                    args[:0] = [repr(node.name), repr(node.span.start), repr(node.span.end)]
                    if analysis.program.imports:
                        args.append(f'source={node.span.source!r}')
                    return f"request({', '.join(args)})"
                if node.keys:
                    args = [f'v_{_identifier(key)}={arg}' for key, arg in zip(node.keys, args, strict=True)]
                return f"{function_name(fn)}({', '.join(args)})"
        raise Unsupported(node.span, 'unsupported Python expression')

    def block(statements, indent):
        if not statements:
            lines.append(indent + 'pass')
        for statement in statements:
            origin(statement)
            match statement:
                case Assign(target=Name()):
                    lines.append(f'{indent}{expression(statement.target)} = {expression(statement.value)}')
                case Return():
                    lines.append(f'{indent}return {expression(statement.value)}')
                case If():
                    lines.append(f'{indent}if {condition(statement.condition)}:')
                    block(statement.body, indent + '    ')
                case While():
                    lines.append(f'{indent}while {condition(statement.condition)}:')
                    block(statement.body, indent + '    ')
                case _:
                    raise Unsupported(statement.span, 'unsupported Python statement')

    for fn in analysis.program.functions:
        lines.append('')
        origin(fn)
        params = ', '.join(expression(param) for param in fn.params)
        lines.append(f'    def {function_name(fn)}({params}):')
        for param in fn.params:
            if param in analysis.natural_parameters:
                origin(param)
                lines.append(f'        nat(v_{_identifier(param)})')
        block(fn.body, '        ')
        if not fn.body or not isinstance(fn.body[-1], Return):
            origin(fn)
            lines.append("        raise ValueError('missing_return')")

    lines.extend(['', '    report = dict(result=None, error=None, events=events)', '    try:'])
    origin(target)
    lines.append(f"        report['result'] = {function_name(target)}(*args)")
    lines.append(_MAIN)
    return Artifact('\n'.join(lines), tuple(dict.fromkeys(origins)), counted='completed_calls',
                    unchecked=unchecked)
