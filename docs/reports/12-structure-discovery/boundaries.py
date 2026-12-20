"""Find the smallest messages for every cut of a small, complete finite table."""

from functools import cache
from itertools import combinations, product


def project(row, axes):
    return tuple(row[j] for j in axes)


def splits(axes):
    # Unordered nonempty bipartitions, each once.
    for size in range(len(axes) - 1):
        for rest in combinations(axes[1:], size):
            left = axes[:1] + rest
            yield left, tuple(i for i in axes if i not in left)


def factor(table):
    """Outputs are frozen observations, not executable programs. Input coordinates are integers."""
    if not table:
        raise ValueError("empty domain")
    axes = tuple(range(len(next(iter(table)))))
    if not 2 <= len(axes) <= 8 or any(len(x) != len(axes) for x in table):
        raise ValueError("need 2..8 coordinates")
    domains = [sorted({x[i] for x in table}) for i in axes]
    if any(x not in table for x in product(*domains)):
        raise ValueError("missing joint inputs")

    @cache
    def codes(part):
        # Iterating the full product gives the same order of external contexts for each row.
        rows = {}
        for x in product(*domains):
            rows.setdefault(project(x, part), []).append(table[x])
        seen = {}
        return {
            key: seen.setdefault(tuple(values), len(seen))
            for key, values in rows.items()
        }

    @cache
    def best(part):
        if len(part) == 1:
            return 0, 1, ()
        width = 0 if part == axes else (len(set(codes(part).values())) - 1).bit_length()
        options = []
        for left, right in splits(part):
            a, n, _ = best(left)
            b, m, _ = best(right)
            options.append((width + a + b, n * m, (left, right)))
        cost = min(row[0] for row in options)
        choices = [(count, pair) for price, count, pair in options if price == cost]
        return cost, sum(count for count, _ in choices), choices[0][1]

    cost, count, _ = best(axes)
    nodes = {}

    def build(part):
        if len(part) == 1:
            return
        left, right = best(part)[2]
        build(left)
        build(right)
        transitions = {}
        for x, out in table.items():
            key = tuple(
                x[q[0]] if len(q) == 1 else codes(q)[project(x, q)]
                for q in (left, right)
            )
            value = out if part == axes else codes(part)[project(x, part)]
            if transitions.setdefault(key, value) != value:
                raise ValueError("inconsistent join")
        nodes[part] = (left, right, transitions)

    build(axes)
    for x, out in table.items():
        values = {(i,): x[i] for i in axes}
        for part, (left, right, transitions) in nodes.items():
            values[part] = transitions[values[left], values[right]]
        if values[axes] != out:
            raise ValueError("reconstructed output differs")
    return cost, count, nodes
