"""Exhaustive small-model oracle. No Amoeba seed, compiler or external files required."""

from collections import Counter
from itertools import combinations, product

from boundaries import factor
from histories import separate

if not __debug__:
    raise SystemExit("run without -O")


def trees(forest):
    # Grow trees by joining any two subtrees, independent of the top-down recurrence.
    if len(forest) == 1:
        yield frozenset()
        return
    for a, b in combinations(forest, 2):
        rest = forest - {a, b}
        for tree in trees(rest | {a | b}):
            yield tree | {a | b}


def oracle(table):
    n = len(next(iter(table)))
    axes = frozenset(range(n))
    options = set(trees({frozenset([i]) for i in axes}))
    weights = {}
    for cut in set.union(set(), *options) - {axes}:
        # Count incompatible rows by explicit substitution of all outside coordinates.
        signatures = set()
        for x in table:
            signatures.add(
                tuple(
                    table[tuple(x[j] if j in cut else y[j] for j in range(n))]
                    for y in table
                )
            )
        weights[cut] = (len(signatures) - 1).bit_length()
    costs = [sum(weights[c] for c in t if c != axes) for t in options]
    return min(costs), costs.count(min(costs))


def cuts():
    rows = list(product((0, 1), repeat=3))
    for outputs in product((0, 1), repeat=8):
        table = dict(zip(rows, outputs, strict=True))
        assert factor(table)[:2] == oracle(table)
    print("all 256 Boolean functions of three arguments: same minimum and tie count")
    for bad in [{}, {(0, 0): 1, (1, 1): 2}]:
        try:
            factor(bad)
        except ValueError:
            continue
        raise AssertionError("empty or partial Cartesian domain accepted")

    def head(a, b, c, d):
        return max(0, a - b) + max(0, c - d)

    rows = list(product(range(3), repeat=4))
    first = {x: head(*x) for x in rows}
    crossed = {(a, b, c, d): head(a, c, b, d) for a, b, c, d in rows}
    both = {x: (first[x], crossed[x]) for x in rows}
    audit = {x: (first[x], x[0] + x[2]) for x in rows}
    for t, expected in [
        (first, (4, 1)),
        (crossed, (4, 1)),
        (both, (8, 3)),
        (audit, (6, 1)),
    ]:
        price, count, nodes = factor(t)
        assert (price, count) == expected == oracle(t)
        print(
            "ports:",
            price,
            "bits,",
            count,
            "optima;",
            [(q, len(set(v.values()))) for q, (_, _, v) in nodes.items() if len(q) < 4],
        )
    assert set(factor(first)[2]) != set(factor(crossed)[2])


def machines():
    # The candidate groups are not used to build the oracle's set of acceptable partitions.
    letters = [(name, 1) for name in "ABC"]
    parts = [
        tuple(sorted(tuple(m for m in "ABC" if m in g) for g in groups))
        for groups in [("ABC",), ("A", "BC"), ("B", "AC"), ("C", "AB"), ("A", "B", "C")]
    ]
    words = [w for k in range(1, 4) for w in product(letters, repeat=k)]
    projections = {
        p: [
            (w, tuple(m for m in w if m[0] in g))
            for g in p
            for w in words
            if w[-1][0] in g
        ]
        for p in parts
    }
    distribution = Counter()
    for desc in product(range(4), repeat=6):
        delta = dict(
            zip(product((0, 1), letters), (divmod(c, 2) for c in desc), strict=True)
        )
        table = {}
        for word in words:
            state = 0
            for m in word:
                state, answer = delta[state, m]
            table[word] = answer
        actual, _ = separate(letters, 3, table)
        valid = [
            p
            for p, pairs in projections.items()
            if all(table[a] == table[b] for a, b in pairs)
        ]
        assert actual in valid and all(
            all(any(set(g) <= set(h) for h in p) for g in actual) for p in valid
        )
        distribution[len(actual)] += 1
    print("4096 machines, finest partitions:", sorted(distribution.items()))
    try:
        separate(letters, 3, dict(list(table.items())[1:]))
    except ValueError:
        return
    raise AssertionError("accepted missing history")


if __name__ == "__main__":
    cuts()
    machines()
