"""Look for boundaries, without giving the analyser a target pair. Research seed, single .al file."""

import argparse
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, fields, is_dataclass
from hashlib import sha256
from itertools import combinations, permutations, product
from pathlib import Path

from boundaries import factor

HERE = Path(__file__).resolve().parent
sys.path[:0] = [
    str(HERE.parents[2] / "packages" / p) for p in ("sdk", "core", "frontend")
]
sys.path.insert(0, str(HERE.parent / "10-checkable-refactoring"))
from amoeba_core import analyze, simulate
from amoeba_frontend import parse
from amoeba_sdk import (
    Assign,
    Binary,
    Call,
    Clone,
    Environment,
    Field,
    Function,
    Hole,
    Name,
    Return,
)
from probes import constructors, suggestions


def bind(text):
    tree, errors = parse(text, "input.al")
    if errors or tree.imports or tree.requirements:
        raise ValueError(errors or "imports or unsupported obligations")
    info = analyze(
        tree,
        Environment(
            sha256(text.encode()).hexdigest(),
            frozenset({"审计.记", "客户端.查询"}),
            frozenset({"超时"}),
        ),
    )
    if info.diagnostics or not tree.functions:
        raise ValueError(info.diagnostics or "no definitions")
    return info


def walk(node):
    yield node
    if isinstance(node, tuple):
        for v in node:
            yield from walk(v)
    elif is_dataclass(node):
        for f in fields(node):
            if f.name not in ("span", "keys"):
                yield from walk(getattr(node, f.name))


def split_class(fn):
    """R/W components, not an escape or transactional independence proof."""
    methods = [m for m in fn.body if isinstance(m, Function)]
    if len(methods) < 2:
        return None
    rw = {}
    for method in methods:
        items = list(walk(method.body))
        if any(isinstance(x, (Function, Hole, Call, Clone)) for x in items):
            return "未决：调用、洞、复制或嵌套定义"
        writes = [
            x.target
            for x in items
            if isinstance(x, Assign) and isinstance(x.target, Field)
        ]
        access = [x for x in items if isinstance(x, Field)]
        if any(not isinstance(x.owner, Name) or x.owner.name != "this" for x in access):
            return "未决：非直接字段"
        if sum(isinstance(x, Name) and x.name == "this" for x in items) != len(access):
            return "未决：接收者别名或逃逸"
        read = {x.name for x in access if not any(x is w for w in writes)}
        rw[method.name] = (read, {x.name for x in writes})
    components = [{m} for m in rw]
    edges = []
    for a, b in combinations(rw, 2):
        ar, aw = rw[a]
        br, bw = rw[b]
        conflict = (aw & (br | bw)) | (bw & ar)
        if conflict:
            edges.append((a, b, sorted(conflict)))
            join = [g for g in components if a in g or b in g]
            components = [g for g in components if g not in join] + [set.union(*join)]
    active = [sorted(g) for g in components if any(rw[m][1] for m in g)]
    return {
        "parts": sorted(active),
        "edges": edges,
        "rw": rw,
        "other": sorted(set(rw).difference(*active)),
    }


def freeze(v):
    if type(v) in (bool, int, str):
        return type(v).__name__, v
    if isinstance(v, list):
        return "list", tuple(map(freeze, v))
    if isinstance(v, dict):
        return "record", tuple((k, freeze(x)) for k, x in v.items())
    raise ValueError("unsupported result")


def observe(info, name, args, stream):
    r = simulate(info, name, args, stream, max_steps=600)
    if r.error or r.pending or r.unchecked or r.supplements:
        raise ValueError(r.error.code if r.error else "unfinished")
    events = tuple(
        (e.name, tuple(k.name for k in e.keys), tuple(map(freeze, e.args)), e.response)
        for e in r.events
    )
    return freeze(r.result), events, r.remaining


def inputs(n):
    # Screen and challenge are disjoint. Include one high input in each position.
    yield from product(range(3), repeat=n)
    for v in (3, 4, 5, 7, 8, 9, 16, 31, 32, 33, 99, 100, 101, 199, 200, 201):
        yield (v,) * n
        if n > 1:
            for i in range(n):
                for base in (0, 1, v - 1):
                    yield tuple(v if j == i else base for j in range(n))


def grid(info, name, n):
    return {
        x: tuple(observe(info, name, x, stream) for stream in ("TS", "DD"))
        for x in inputs(n)
    }


@dataclass(frozen=True)
class Part:
    root: str
    params: tuple
    label: str
    program_name: str
    span: tuple | None = None


def expressions(fn, text):
    # Only expressions of outer straight-line statements. Treat earlier locals as dependencies.
    params = tuple(p.name for p in fn.params)
    local = {}
    for stmt in fn.body:
        if not isinstance(stmt, (Assign, Return)):
            break
        for expr in walk(stmt.value):
            if not isinstance(expr, (Binary, Call)) or (
                isinstance(stmt, Return) and expr is stmt.value
            ):
                continue
            needed, lines = set(), []
            for name in (x.name for x in walk(expr) if isinstance(x, Name)):
                needed.add(name)
            for name, line in reversed(local.items()):
                if name in needed:
                    needed.remove(name)
                    lines.append(text[line.span.start : line.span.end])
                    needed.update(
                        x.name for x in walk(line.value) if isinstance(x, Name)
                    )
            if not needed or not needed.issubset(params):
                continue
            used = tuple(x for x in params if x in needed)
            span = expr.span.start, expr.span.end
            body = "\n".join([*reversed(lines), "return " + text[slice(*span)]])
            yield used, span, body, not lines
        if (
            isinstance(stmt, Return)
            or not isinstance(stmt.target, Name)
            or stmt.target.name in params
            or stmt.target.name in local
        ):
            break
        local[stmt.target.name] = stmt


def remap(x, order):
    return tuple(x[j] for j in order)


def discover(text):
    info = bind(text)
    classes = constructors(info, text)
    functions = {fn.name: fn for fn in info.program.functions if fn.name not in classes}
    if len(info.program.functions) > 48:
        raise ValueError("study budget: at most 48 definitions")
    result = {
        "matches": [],
        "veto": [],
        "gaps": [],
        "splits": {},
        "chains": [],
        "trees": {},
        "trials": [],
        "legacy": list(suggestions(info, text)),
        "edges": [],
        "forward": [],
    }
    pos = lambda start: 1 + text.count("\n", 0, start)
    for name, fn in classes.items():
        parts = split_class(fn)
        if parts is not None:
            result["splits"][name] = parts
    graph = defaultdict(set)
    parents = defaultdict(set)
    blocked = set()
    calls = {}
    for c in info.calls:
        if c.target is None:
            blocked.add(c.caller)
            continue
        a, b = c.caller, c.target.name
        graph[a].add(b)
        parents[b].add(a)
        calls[id(c.call)] = b
        result["edges"].append((a, b))

    def region(root, private=False):
        seen, todo = set(), [root]
        while todo:
            name = todo.pop()
            if name not in seen:
                seen.add(name)
                todo.extend(
                    b for b in graph[name] if not private or len(parents[b]) == 1
                )
        return tuple(sorted(seen))

    for name, fn in functions.items():
        area = region(name, True)
        if len(area) > 1 and not (parents[name] & set(area)):
            result["chains"].append((name, area, bool(blocked.intersection(area))))
        if len(fn.body) == 1 and isinstance(fn.body[0], Return):
            e = fn.body[0].value
            if (
                isinstance(e, Call)
                and id(e) in calls
                and all(isinstance(x, Name) for x in e.args)
                and Counter(x.name for x in e.args)
                == Counter(x.name for x in fn.params)
            ):
                result["forward"].append((name, calls[id(e)]))

    parts = []
    snippets = []
    for name, fn in functions.items():
        params = tuple(p.name for p in fn.params)
        if not 1 <= len(params) <= 4:
            result["gaps"].append((name, "arity"))
            continue
        parts.append(Part(name, params, f"{name}@{pos(fn.span.start)}", name))
        if set(region(name)) & (blocked | set(classes)):
            continue
        for used, span, body, simple in expressions(fn, text):
            if len(snippets) >= 60:
                result["gaps"].append((name, "slice limit"))
                break
            tag = f"局部观察{len(snippets)}"
            if tag in text:
                raise ValueError("probe name collision")
            snippets.append(f"{tag}({','.join(used)}) {{\n{body}\n}}")
            parts.append(
                Part(
                    name,
                    used,
                    f"{name}:{pos(span[0])}[{span[0]}:{span[1]}]",
                    tag,
                    span if simple else None,
                )
            )
    trial = bind(text + "\n" + "\n".join(snippets)) if snippets else info
    tables = {}
    for part in parts:
        n = len(part.params)
        try:
            tab = grid(trial, part.program_name, n)
        except (ValueError, RecursionError) as e:
            result["gaps"].append((part.label, str(e)))
            continue
        tables[part] = tab
        if n >= 3 and part.root == part.program_name:
            values = {x: tab[x] for x in product(range(3), repeat=n)}
            if len(set(values.values())) > 1:
                cost, count, nodes = factor(values)
                result["trees"][part.label] = (
                    cost,
                    count,
                    [
                        (tuple(part.params[i] for i in axes), len(set(t.values())))
                        for axes, (_, _, t) in nodes.items()
                        if len(axes) < n
                    ],
                )

    # Each proposal is applied alone to the original source. Never write a user's file.
    def replay(piece, target, order):
        if piece.span is None or target.root != target.program_name:
            return
        if set(region(target.root)) & (blocked | set(classes)):
            return
        params = tuple(p.name for p in functions[piece.root].params)
        entry = next(p for p in parts if p.program_name == piece.root)
        if entry not in tables or target not in tables:
            return
        if len(params) < len(piece.params) or len(result["trials"]) >= 12:
            result["gaps"].append((piece.label, "substitution budget"))
            return
        args = ",".join(
            f"{k}={v}"
            for k, v in zip(target.params, remap(piece.params, order), strict=True)
        )
        call = f"{target.root}({args})"
        i, j = piece.span
        if text[i:j] == call:
            return
        try:
            patched = bind(text[:i] + call + text[j:])
            for p in (entry, target):
                checked = grid(patched, p.root, len(p.params))
                if checked != tables[p]:
                    x = next(x for x in checked if checked[x] != tables[p][x])
                    result["gaps"].append((piece.label, f"改稿反例 {p.root} {x}"))
                    return
        except (ValueError, RecursionError) as e:
            result["gaps"].append((piece.label, str(e)))
            return
        result["trials"].append((piece.label, text[i:j], call, entry.root, target.root))

    for a, b in combinations(tables, 2):
        if a.root == b.root or len(a.params) != len(b.params):
            continue
        if a.root in region(b.root) or b.root in region(a.root):
            continue
        n = len(a.params)
        ta, tb = tables[a], tables[b]
        screen = tuple(product(range(3), repeat=n))
        # An uninformative sample must not create a giant group of constants.
        if len({ta[x][0][0] for x in screen}) < 2:
            continue
        orders, rejected = [], []
        for order in permutations(range(n)):
            if any(ta[x][0][0] != tb[remap(x, order)][0][0] for x in screen):
                continue
            diff = next((x for x in ta if ta[x] != tb[remap(x, order)]), None)
            if diff is None:
                orders.append(order)
            else:
                rejected.append((order, diff, ta[diff], tb[remap(diff, order)]))
        if orders:
            result["matches"].append(
                (a, b, orders, len(ta), region(a.root), region(b.root))
            )
            if len(orders) == 1:
                order = orders[0]
                replay(a, b, order)
                replay(b, a, tuple(order.index(j) for j in range(n)))
        elif rejected:
            result["veto"].append((a, b, rejected))
    return result


def report(r):
    yield from r["legacy"]
    for label, expr, call, owner, other in r["trials"]:
        yield f"副本试改 {label}：{expr} → {call}；复查 {owner} 和 {other}，有限同答"
    for name, parts in r["splits"].items():
        if isinstance(parts, str):
            yield f"{name} {parts}"
        else:
            label = "可拆候选" if len(parts["parts"]) > 1 else "未分开"
            yield f"{label} {name}: {parts['parts']}，涉及写入的联系 {parts['edges']}，另查 {parts['other']}"
    for a, b in r["forward"]:
        yield f"纯转交形状 {a} → {b}；公开适配仍可能必要"
    for name, area, blocked in r["chains"]:
        yield f"单用区域 {name}: {area}；" + (
            "动态或外部边界" if blocked else "仅见静态直接调用"
        )
    for a, b, orders, n, left, right in r["matches"]:
        maps = [dict(zip(b.params, remap(a.params, p), strict=True)) for p in orders]
        area = (
            f"{left} / {right}"
            if a.root == a.program_name and b.root == b.program_name
            else "只比片段"
        )
        yield f"候选 {a.label} ≈ {b.label}：右键←左键 {maps}；{n} 输入 × 2 响应；{area}"
    for a, b, rejects in r["veto"]:
        order, x, u, v = rejects[0]
        yield f"撤回 {a.label} ≠ {b.label}：{len(rejects)} 种对齐都失败；例 {x} / {remap(x, order)} → {u} / {v}"
    for name, (cost, count, cuts) in r["trees"].items():
        yield f"有限分工 {name}：内部共 {cost} 位，{count} 种最优，示例 {cuts}"
    for name, why in r["gaps"]:
        yield f"未决 {name}: {why}"


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    args = cli.parse_args()
    print(
        "有限候选，不是合并许可。输入 0..2 及固定挑战，响应 TS/DD；未报告不代表安全。"
    )
    print(*report(discover(args.source.read_text())), sep="\n")
