"""Two candidate searches. Neither authorizes changing a class or an instance."""
from itertools import product

from amoeba_core import analyze, simulate
from amoeba_frontend import parse
from amoeba_sdk import Assign, Call, Function, Name, Return
from method import Unknown, token


def constructors(info, source):
    return {f.name: f for f in info.program.functions if source[f.span.start:f.span.end].split()[0] == 'class'}


def probes(classes):
    result = {}
    for fn in classes.values():
        methods = [m for m in fn.body if isinstance(m, Function)]
        if len(fn.params) == len(methods) == len(methods[0].params) == 1:
            m = methods[0]
            result[fn.name] = (f'探{fn.name}(额,甲,乙) {{ 账={fn.name}({fn.params[0].name}=额) '
                               f'return [账.{m.name}({m.params[0].name}=甲),账.{m.name}({m.params[0].name}=乙)] }}')
    return result


tests = list(product(product(range(4), repeat=3), product('TSD', repeat=2)))


def signatures(info, names):
    for name in names:
        row = []
        for args, stream in tests:
            r = simulate(info, '探' + name, args, stream, max_steps=2000)
            if r.error or r.pending or r.unchecked:
                raise Unknown(f'{name}: {r.error.code if r.error else "pending"}')
            events = tuple((e.name, tuple(k.name for k in e.keys), e.args, e.response) for e in r.events)
            row.append((tuple(r.result), events, r.remaining))
        yield tuple(row)


def fragments(info, classes):
    # Straight-line, single-use producer/consumer shape, not a general escape analysis.
    targets = {id(s.call): s.target for s in info.calls if s.target}
    for fn in info.program.functions:
        if len(fn.body) != 3:
            continue
        first, second, out = fn.body
        if not (isinstance(first, Assign) and isinstance(second, Assign) and isinstance(out, Return)):
            continue
        a, b = first.target, second.target
        if not (isinstance(a, Name) and isinstance(b, Name) and a.name != b.name):
            continue
        left, right = targets.get(id(first.value)), targets.get(id(second.value))
        if not left or not right or classes.get(left.name) is not left or classes.get(right.name) is not right:
            continue

        def read(expr, obj, ctor):
            return isinstance(expr, Call) and not expr.args and any(
                isinstance(m, Function) and not m.params and expr.name == f'{obj.name}.{m.name}' for m in ctor.body)

        inputs = {p.name for p in fn.params}

        def param(expr):
            return isinstance(expr, Name) and expr.name in inputs

        args = second.value.args
        if ({a.name, b.name}.isdisjoint(inputs) and read(out.value, b, right)
                and all(param(x) for x in first.value.args)
                and sum(read(x, a, left) for x in args) == 1
                and all(param(x) or read(x, a, left) for x in args)
                and all(sum(s.target is ctor for s in info.calls) == 1 for ctor in (left, right))):
            yield fn, left, right


def suggestions(info, source):
    classes = constructors(info, source)

    def where(fn):
        return f'{fn.name}@{1 + source.count(chr(10), 0, fn.span.start)}'

    for chain in fragments(info, classes):
        yield '碎片候选：' + ' → '.join(map(where, chain)) + '；只查到直接单用，未证可删。'
    queries = probes(classes)
    if len(queries) < 2:
        return
    if len(queries) > 8 or any('探' + n in source or n in ('额', '甲', '乙', '账') for n in queries):
        yield '重复类未决：超过八个候选或探针名字冲突。'
        return
    tree, errors = parse(source + '\n' + '\n'.join(queries.values()), 'probes.al')
    if errors:
        yield '重复类未决：探针解析失败。'
        return
    trial = analyze(tree, info.environment)
    if trial.diagnostics:
        yield '重复类未决：探针绑定失败。'
        return
    groups = {}
    for name in queries:
        try:
            signature = token(next(signatures(trial, [name])))
        except Unknown as e:
            yield f'重复类未决：{e}'
            continue
        groups.setdefault(signature, []).append(where(classes[name]))
    for group in groups.values():
        if len(group) > 1:
            yield '同职责候选：' + '、'.join(group) + f'；{len(tests)} 组同答，不能据此合并实例。'
