"""Infer the finest independent histories of a deterministic service, one deletion at a time."""

from itertools import product


def partition(names, edges):
    groups = [{m} for m in names]
    for edge in edges:
        join = [g for g in groups if not g.isdisjoint(edge)]
        groups = [g for g in groups if g not in join] + [set.union(*join)]
    return tuple(sorted(tuple(sorted(g)) for g in groups))


def separate(commands, depth, replies):
    """A command is (method, argument). Each nonempty word maps to the final typed reply."""
    if not commands or depth < 1 or len(set(commands)) != len(commands):
        raise ValueError("empty or duplicate alphabet, or missing horizon")
    edges = {}
    total = 0
    for n in range(1, depth + 1):
        for word in product(commands, repeat=n):
            if word not in replies or replies[word] is None:
                raise ValueError(("missing history", word))
            total += 1
            last = word[-1][0]
            for i, (source, _) in enumerate(word[:-1]):
                if source == last:
                    continue
                shorter = word[:i] + word[i + 1 :]
                if replies[word] != replies[shorter]:
                    edges.setdefault(
                        (source, last), (word, shorter, replies[word], replies[shorter])
                    )
    if total != len(replies):
        raise ValueError("unexpected rows")
    groups = partition({x[0] for x in commands}, edges)
    for group in groups:
        for word, answer in replies.items():
            if word[-1][0] in group:
                local = tuple(c for c in word if c[0] in group)
                if answer != replies[local]:
                    raise ValueError("projection failed")
    return groups, edges


def measure(text, depth=3):
    # No seed needed for the mathematical operation above.
    from discover import Function, bind, constructors, freeze, simulate

    if not 1 <= depth <= 5:
        raise ValueError("study depth must be 1..5")
    info = bind(text)
    for name, cls in constructors(info, text).items():
        methods = [m for m in cls.body if isinstance(m, Function)]
        if len(methods) < 2:
            continue
        if (
            len(cls.params) > 1
            or any(len(m.params) != 1 for m in methods)
            or (2 * len(methods)) ** depth > 5000
            or "逐步探" in text
        ):
            yield name, "未决：签名、名字冲突或预算", None
            continue
        init = f"{cls.params[0].name}=1" if cls.params else ""
        alphabet = [(m.name, x) for m in methods for x in (1, 2)]
        tests = []
        for n in range(1, depth + 1):
            for ops in product(methods, repeat=n):
                key = f"逐步探{len(tests)}"
                args = [f"数{j}" for j in range(n)]
                body = [f"对象 = {name}({init})"]
                for j, m in enumerate(ops):
                    lhs = "return" if j == n - 1 else f"留{j} ="
                    body.append(f"{lhs} 对象.{m.name}({m.params[0].name}={args[j]})")
                snippet = f"{key}({','.join(args)}) {{\n" + "\n".join(body) + "\n}"
                tests.append((key, ops, snippet))
        replies = {}
        try:
            trial = bind(text + "\n" + "\n".join(s for _, _, s in tests))
            for key, ops, _ in tests:
                for xs in product((1, 2), repeat=len(ops)):
                    r = simulate(trial, key, xs, (), max_steps=600)
                    if (
                        r.error
                        or r.pending
                        or r.unchecked
                        or r.events
                        or type(r.result) not in (int, bool)
                    ):
                        raise ValueError(
                            r.error.code if r.error else "incomplete or non-scalar"
                        )
                    word = tuple((op.name, x) for op, x in zip(ops, xs, strict=True))
                    replies[word] = freeze(r.result)
        except (ValueError, RecursionError) as exc:
            yield name, f"未决：{exc}", None
            continue
        yield name, len(replies), separate(alphabet, depth, replies)


if __name__ == "__main__":
    import argparse
    from pathlib import Path

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("--depth", type=int, default=3)
    args = cli.parse_args()
    for name, n, result in measure(args.source.read_text(), args.depth):
        print(name, n)
        if result:
            print("  按末次回复可分为", result[0])
            for (a, b), (word, short, u, v) in result[1].items():
                print(f"  {a} 影响 {b}: {word} / {short} 得 {u} / {v}")
