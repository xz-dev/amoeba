"""Small, exact finite decision tables. Inputs and actions are typed, immutable tokens."""
from dataclasses import dataclass
from itertools import combinations


class Unknown(ValueError):
    """No conclusion, not a negative result."""


def token(x):
    if type(x) is tuple:
        return tuple(map(token, x))
    if type(x) not in (str, int, bool):
        raise Unknown('missing, mutable or unsupported observation')
    return (type(x), x)


def table(rows, allowed):
    data = [tuple(token(x) for x in row) for row in rows]
    if not data or len(data) != len(allowed) or len({len(row) for row in data}) != 1:
        raise Unknown('empty, missing or ragged table')
    if any(not isinstance(s, (tuple, list)) for s in allowed):
        raise Unknown('supply a list of admitted actions per row; [] means explicitly impossible')
    return data, [set(map(token, s)) for s in allowed]


@dataclass(frozen=True)
class Result:
    key: tuple[int, ...] | None  # None: impossible even with every column. () is a valid key.
    conflicts: tuple[tuple[int, ...], ...]


def common(acts, indices):
    return set.intersection(*(acts[i] for i in indices))


def varies(data, core):
    return {j for j in range(len(data[0])) if len({data[i][j] for i in core}) > 1}


def shortest(clauses):
    # A column's effect on the known conflicts is a bit mask. Keep the cheapest path per mask.
    best = {0: ()}
    for j in sorted(set().union(*clauses)):
        hits = sum(1 << k for k, clause in enumerate(clauses) if j in clause)
        for mask, path in list(best.items()):
            key = path + (j,)
            old = best.get(mask | hits)
            if old is None or (len(key), key) < (len(old), old):
                best[mask | hits] = key
    return best[(1 << len(clauses)) - 1]


def solve(rows, allowed):
    """Retain the fewest columns that admit one common action per projected input."""
    data, acts = table(rows, allowed)
    conflicts, clauses = [], []
    while True:
        key = shortest(clauses)
        groups = {}
        for i, row in enumerate(data):
            groups.setdefault(tuple(row[j] for j in key), []).append(i)
        core = next((g for g in groups.values() if not common(acts, g)), None)
        if core is None:
            return Result(key, tuple(conflicts))
        for i in reversed(core.copy()):
            smaller = [h for h in core if h != i]
            if smaller and not common(acts, smaller):
                core = smaller
        conflicts.append(tuple(core))
        clause = varies(data, core)
        if not clause:
            return Result(None, tuple(conflicts))
        clauses.append(clause)


def verify(rows, allowed, answer):
    """Check feasibility from the original rows. Check a lower bound without calling shortest."""
    data, acts = table(rows, allowed)
    columns = range(len(data[0]))
    clauses = []
    for core in answer.conflicts:
        if not core or len(set(core)) != len(core) or any(i not in range(len(data)) for i in core):
            return False
        if any(all(a in acts[i] for i in core) for a in acts[core[0]]):
            return False
        clauses.append({j for j in columns if any(data[i][j] != data[core[0]][j] for i in core)})
    if answer.key is None:
        return set() in clauses
    key = answer.key
    if len(set(key)) != len(key) or any(j not in columns for j in key):
        return False
    choices = {}
    for row, options in zip(data, acts, strict=True):
        k = tuple(row[j] for j in key)
        choices[k] = choices.get(k, options) & options
        if not choices[k]:
            return False
    if not key:
        return True
    # If a smaller key works, it can be enlarged to |key|-1. Such a set must hit every clause.
    return not any(all(clause.intersection(s) for clause in clauses)
                   for s in combinations(columns, len(key) - 1))


def distinguish(predictions):
    """Rows are competing mechanisms. Columns are available experiments, not observed truths."""
    if not predictions or not predictions[0]:
        raise Unknown('no mechanisms or no experiments')
    groups = {}
    labels = []
    for i, row in enumerate(predictions):
        signature = token(tuple(row))
        group = groups.setdefault(signature, [])
        group.append(i)
        labels.append([group[0]])
    proof = solve(predictions, labels)
    if not verify(predictions, labels, proof) or proof.key is None:
        raise ValueError('invalid experiment certificate')
    for a, b in combinations(range(len(predictions)), 2):
        x, y = predictions[a], predictions[b]
        if (token(tuple(x)) == token(tuple(y))) != all(token(x[j]) == token(y[j]) for j in proof.key):
            raise ValueError('distinguishable pair lost')
    return tuple(map(tuple, groups.values())), proof.key
