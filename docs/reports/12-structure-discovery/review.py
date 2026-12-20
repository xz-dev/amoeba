"""One read-only review. Print Markdown, not a patch. Detailed candidate ledger: discover.py."""

import argparse
from itertools import chain, combinations, product
from pathlib import Path

from discover import (
    bind,
    constructors,
    discover,
    inputs,
    observe,
    remap,
    walk,
)
from histories import measure


def challenges(info, n):
    from amoeba_sdk import Literal

    # Second pass. Try neighbours of constants not selected by the first pass.
    constants = {
        v.value
        for f in info.program.functions
        for v in walk(f.body)
        if isinstance(v, Literal) and type(v.value) is int
    }
    if len(constants) > 40:
        raise ValueError("too many literals for the extra check")
    seen = set(inputs(n))
    for c in sorted(constants):
        for v in (c - 1, c, c + 1):
            if v < 0:
                continue
            for i, fill in product(range(n), (0, 1, v)):
                x = tuple(v if k == i else fill for k in range(n))
                if x not in seen:
                    seen.add(x)
                    yield x


def contrast(info, left, right, order, xs):
    for x in xs:
        for stream in ("TS", "DD"):
            a = observe(info, left, x, stream)
            b = observe(info, right, remap(x, order), stream)
            if a != b:
                return x, a, b
    return None


def why(diff):
    x, u, v = diff
    if u[0] == v[0]:
        return f"输入 `{x}` 返回相同，事件数 {len(u[1])} / {len(v[1])}；事件或余项不同"
    return f"输入 `{x}`：`{u[0]}` / `{v[0]}`"


def chart(a, b, left, right, sources, calls):
    # Solid lines are possible calls. A dashed line relates two roots, never their children.
    names = list(dict.fromkeys([a, b, *left, *right]))
    ids = {name: f"n{i}" for i, name in enumerate(names)}
    edges = [(x, y) for x, y in calls if x in ids and y in ids]
    if len(names) > 12 or len(edges) > 20:
        return "图超出小卡预算，仍列定义。"
    lines = ["\n```mermaid", "flowchart LR"]
    for name, idx in ids.items():
        lines.append(f'    {idx}["{name} · {sources.get(name, "?")}"]')
    for x, y in edges:
        lines.append(f"    {ids[x]} --> {ids[y]}")
    lines.append(f"    {ids[a]} -.-|有限同答| {ids[b]}")
    return "\n".join([*lines, "```\n"])


def recheck(info, draft, roots):
    """Replay old inputs on both copies, including the known callers of the changed entries."""
    before, after = [
        {(c.caller, c.target.name) for c in model.calls if c.target is not None}
        for model in (info, draft)
    ]
    affected = set(roots)
    while parents := {x for x, y in before | after if y in affected} - affected:
        affected.update(parents)
    signatures = [
        {f.name: tuple(p.name for p in f.params) for f in model.program.functions}
        for model in (info, draft)
    ]
    checked = 0
    for name in sorted(affected):
        keys = signatures[0].get(name, ())
        if not 1 <= len(keys) <= 4 or keys != signatures[1].get(name):
            raise ValueError(f"{name} 未覆盖或入口变更")
        for x in chain(inputs(len(keys)), challenges(info, len(keys))):
            for stream in ("TS", "DD"):
                a = observe(info, name, x, stream)
                b = observe(draft, name, x, stream)
                if a != b:
                    return f"撤回：`{name}`，响应 `{stream}`，{why((x, a, b))}"
            checked += 1
    edges = [
        f"{op}{a} → {b}"
        for op, diff in [("+", after - before), ("−", before - after)]
        for a, b in sorted(diff)
    ]
    delta = "，".join(edges) or "静态直接边未变"
    return (
        f"{delta}。复查 `{sorted(affected)}`，{checked} 组入口输入 × 2 串响应，有限同答"
    )


def review(text):
    info = bind(text)
    results = discover(text)
    rows = []
    add = rows.append
    sources = {
        f.name: text.count("\n", 0, f.span.start) + 1 for f in info.program.functions
    }
    add("### 先看必须保留的区别")
    short = {name: value for name, _, value in measure(text, 2)}
    for name, count, value in measure(text, 3):
        parts = results["splits"][name]
        if value is None or isinstance(parts, str):
            reason = parts if isinstance(parts, str) else count
            add(
                f"- **未决** `{name}:{sources[name]}`：{reason.removeprefix('未决：')}。"
            )
            continue
        groups, witnesses = value
        static = {frozenset(g) for g in parts["parts"]}
        dynamic = {frozenset(g) for g in groups}
        if short[name] and len(short[name][0]) > len(groups):
            title = "撤回短期拆分"
        elif len(groups) > 1 and static != dynamic:
            title = "回复可分，不能据此拆状态"
        elif len(groups) > 1:
            title = "检查独立职责"
        else:
            title = "保留协调"
        add(
            f"- **{title}** `{name}:{sources[name]}`：{count} 条历史。按回复 `{groups}`；按可变槽 `{parts['parts']}`。"
        )
        for (a, b), (word, shorter, u, v) in witnesses.items():
            add(
                f"  - `{a}` 影响 `{b}`：`{word}` 得 {u[1]}，删一步成 `{shorter}` 得 {v[1]}。"
            )
    vetoes = set()
    for a, b, rejected in results["veto"]:
        order, x, u, v = rejected[0]
        sample = (x, u[0], v[0]) if u[0] != v[0] else (x, u[1], v[1])
        key = why(sample)
        if key not in vetoes:
            add(
                f"- **不通用** `{a.label}` / `{b.label}`：{key}；右侧实参 `{remap(x, order)}`。"
            )
            vetoes.add(key)
    if len(vetoes) < len(results["veto"]):
        add(
            f"- 另有 {len(results['veto']) - len(vetoes)} 对的首个分歧显示相同，详见 discover.py。"
        )
    add("\n### 可以共用到哪里")
    for hint in results["legacy"]:
        add("- " + hint)
    for a, b, orders, count, left, right in results["matches"]:
        if a.program_name != a.root or b.program_name != b.root:
            continue
        try:
            extra = list(challenges(info, len(a.params)))
            bad = [contrast(info, a.root, b.root, p, extra) for p in orders]
        except (ValueError, RecursionError) as exc:
            add(f"- **未决** `{a.label}` / `{b.label}`：{exc}。")
            continue
        if all(bad):
            add(
                f"- **撤回同答** `{a.label}` / `{b.label}`：初查 {count} 组；读常量后 {why(bad[0])}。"
            )
            continue
        aligned = [
            dict(zip(b.params, remap(a.params, p), strict=True))
            for p, why_not in zip(orders, bad, strict=True)
            if not why_not
        ]
        add(
            f"- **对照入口** `{a.label}` / `{b.label}`：各 {count + len(extra)} 个输入（追加 {len(extra)}） × 2 串响应。右键取左键 `{aligned}`。"
        )
        add(
            f"  - 可能涉及的定义 `{left}` / `{right}`。不同分解可以同答；不是逐节点相等。"
        )
        if len(left) > 1 and len(right) > 1:
            add(chart(a.root, b.root, left, right, sources, results["edges"]))
    spans = {
        p.label: p.span for a, b, *_ in results["matches"] for p in (a, b) if p.span
    }
    forward = dict(results["forward"])
    for label, expr, call, owner, target in results["trials"]:
        i, j = spans[label]
        if text[i:j] != expr:
            raise ValueError("stale source span")
        try:
            draft = bind(text[:i] + call + text[j:])
            change = recheck(info, draft, (owner, target))
        except (ValueError, RecursionError) as exc:
            change = f"未决：{exc}"
        if target in forward:
            change += f"。绕经 {target} → {forward[target]}，无已知收益"
        add(f"- **副本试改** `{label}`：`{expr}` 换成 `{call}`。{change}。")
    for a, b in results["forward"]:
        add(f"- **核对转交** `{a} → {b}`：先问谁还使用外层的名字、参数和独立政策。")
    for name, area, opaque in results["chains"]:
        if len(area) >= 3:
            add(
                f"- **检查中转** `{name}` 及所见单一直接使用者区域 `{area}`；"
                + ("有未展开边。" if opaque else "新增独立消费者就重查。")
            )
    # Surface an early-screen rejection too, when the two definitions expose identical ordered keys.
    buckets = {}
    classes = constructors(info, text)
    for f in info.program.functions:
        if f.name not in classes and 1 <= len(f.params) <= 4:
            buckets.setdefault(tuple(p.name for p in f.params), []).append(f.name)
    for params, names in buckets.items():
        for a, b in combinations(names, 2):
            try:
                diff = contrast(
                    info,
                    a,
                    b,
                    range(len(params)),
                    product(range(3), repeat=len(params)),
                )
            except (ValueError, RecursionError):
                continue
            if diff:
                add(f"- **同键不同答** `{a}` / `{b}`：{why(diff)}。")
    for name, (bits, count, cuts) in results["trees"].items():
        add(
            f"- **试分工** `{name}`：在 0…2 全表的二叉树中，内部消息共 {bits} 位；{count} 种并列，示例（输入组、标签数）`{cuts}`。"
        )
    for name, gap in results["gaps"]:
        add(f"- **未决** `{name}`：{gap}。")
    return "\n".join(rows)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path, nargs="+")
    args = cli.parse_args()
    print(
        "# 结构复查\n\n每份文件独立分析。只提名，不改文件。入口与事件只查受控样本；试改只沿已知静态边向上复查，不保证覆盖动态或文件外调用；拆分只看指定历史的末次回复。图中实线表示静态调用，虚线表示有限同答。完整假设见[论文](REPORT.md)。"
    )
    for path in args.source:
        print(f"\n## `{path.name}`\n")
        try:
            print(review(path.read_text()))
        except (ValueError, RecursionError) as exc:
            print("未决：", exc)
            raise SystemExit(2) from exc
