"""Finite counterexamples and independent cross-checks. Standard library only."""

from functools import cache
from itertools import combinations, permutations, product
from math import inf

if not __debug__:
    raise SystemExit("Run without -O")


def ask(actions, tests):
    """Unit-cost binary probes. Each cell is a nonempty set of possible replies."""
    if (
        not actions
        or not all(actions)
        or any(
            len(t) != len(actions)
            or any(not cell or not set(cell) <= {"0", "1"} for cell in t)
            for t in tests
        )
    ):
        raise ValueError("missing row, empty contract, or incomplete predictions")

    @cache
    def plan(worlds):
        common = set.intersection(*(set(actions[w]) for w in worlds))
        if common:
            return 0, min(common)
        best = inf, None
        for j, probe in enumerate(tests):
            cells = [tuple(w for w in worlds if r in probe[w]) for r in "01"]
            # An adversary can keep us here. Repeated readings need not resolve ambiguity.
            if worlds in cells:
                continue
            (a, left), (b, right) = map(plan, cells)
            cost = 1 + max(a, b)
            if cost < best[0]:
                best = cost, (j, left, right)
        return best

    return plan(tuple(range(len(actions))))


def check_tree(actions, tests, tree):
    def depth(w, node):
        if isinstance(node, str):
            assert node in actions[w]
            return 0
        j, left, right = node
        return 1 + max(depth(w, left if bit == "0" else right) for bit in tests[j][w])

    return max(depth(w, tree) for w in range(len(actions)))


def fixed(actions, tests):
    # No search tree here: enumerate all fixed subsets and all complete joint readings.
    for k in range(len(tests) + 1):
        for js in combinations(range(len(tests)), k):
            buckets = {}
            for w, choices in enumerate(actions):
                for bits in product(*(tests[j][w] for j in js)):
                    buckets.setdefault(bits, set(choices)).intersection_update(choices)
            if all(buckets.values()):
                return k
    return inf


def questions():
    # Two actual histories look like the same timeout. No further effect is allowed during diagnosis.
    required = (
        "R",
        "S",
    )  # resend / stop; a deliberately stronger local business requirement
    assert ask(required, ["00"])[0] == inf
    assert ask(required, [("01", "1")])[0] == inf
    assert ask(required, ["01"]) == (1, (0, "R", "S"))
    assert ask(("RS", "S"), [])[0] == 0
    worlds = list(product("01", repeat=3))
    probes = list(zip(*worlds))
    actions = [x if group == "0" else y for group, x, y in worlds]
    cost, tree = ask(actions, probes)
    assert cost == check_tree(actions, probes, tree) == 2
    assert fixed(actions, probes) == 3 and ask(list("abcdefgh"), probes)[0] == 3
    assert ask(["AB", "BC", "AC"], [])[0] == inf
    for a, t in [([], []), (["A", ""], []), (["A"], [("0", "1")]), (["A"], [("",)])]:
        try:
            ask(a, t)
        except ValueError:
            continue
        raise AssertionError("invalid evidence accepted")
    # With just two probes no adaptive plan can beat testing both if depth one is insufficient.
    count = 0
    for a in product(("A", "B", "AB"), repeat=3):
        for tests in product(product(("0", "1", "01"), repeat=3), repeat=2):
            d, t = ask(a, tests)
            assert d == fixed(a, tests)
            if d < inf:
                assert check_tree(a, tests, t) == d
            count += 1
    print(
        "questions:",
        count,
        "tables; fixed 3, adaptive",
        cost,
        tree,
        "; indistinguishable timeout: no safe total action",
    )


def lens():
    def write(a, b, v):
        return (a, b) if a == v else (v, v)

    bad = 0
    for a, b, v in product(range(3), repeat=3):
        assert write(a, b, a) == (a, b) and write(a, b, v)[0] == v
        bad += write(a, b, v)[1] != b
    assert bad == 12
    print("lens: both round trips hold; hidden-field failures", bad, "/27")


def accounts():
    # Reference: two distinct balances. Proposal: one indexed service with two usage counters.
    def ref(state, key, amount):
        ok = state[key] >= amount
        after = list(state)
        if ok:
            after[key] -= amount
        return tuple(after), ok if amount else state[key]

    def service(limit, used, key, amount):
        if not amount:
            return limit[key] - used[key]
        if used[key] + amount > limit[key]:
            return False
        used[key] += amount
        return True

    ops = list(product((0, 1), range(3)))
    count = 0
    for limits in product(range(3), repeat=2):
        for n in range(5):
            for trace in product(ops, repeat=n):
                balance, used = limits, [0, 0]
                for k, amount in trace:
                    balance, expected = ref(balance, k, amount)
                    result = service(limits, used, k, amount)
                    assert type(result) is type(expected) and result == expected
                    assert balance == tuple(service(limits, used, j, 0) for j in (0, 1))
                count += 1
    assert count == 13995
    used = [0, 0]
    assert service((5, 5), used, 0, 3)
    assert service((5, 5), used, 0, 0) == 2 != service((5, 5), used, 1, 0)

    # Each operation calls at its read and responds at its write. There is no atomic check+update.
    keys = (0, 0, 1)
    total = failed = 0
    for order in permutations(range(6)):
        if not all(order.index(i) < order.index(i + 3) for i in range(3)):
            continue
        total += 1
        shared, seen, replies = [5, 5], {}, {}
        for event in order:
            i = event % 3
            k = keys[i]
            if event < 3:
                seen[i] = shared[k]
            else:
                replies[i] = seen[i] >= 4
                if replies[i]:
                    shared[k] = seen[i] - 4
        assert shared == [1, 1]
        prior = [
            (i, j)
            for i in range(3)
            for j in range(3)
            if order.index(i + 3) < order.index(j)
        ]
        for seq in permutations(range(3)):
            if any(seq.index(i) > seq.index(j) for i, j in prior):
                continue
            serial, expected = (5, 5), {}
            for i in seq:
                serial, expected[i] = ref(serial, keys[i], 4)
            if expected == replies and tuple(shared) == serial:
                break
        else:
            failed += 1
    assert (total, failed) == (90, 60)
    print(
        "accounts:",
        count,
        "sequential; concurrent final state 90/90; non-linearizable",
        failed,
        "/90",
    )


def edits():
    # A slot chosen during this edit limits the *next* permitted edit. Outputs are A/B.
    def moves(slot, key, flexible):
        if slot in ("*", key):
            return ("*",) if flexible else ("A", "B")
        return ()

    for n in range(7):
        for script in product("AB", repeat=n):
            possible = {"*"}
            for key in script:
                possible = {q for s in possible for q in moves(s, key, False)}
            assert possible

    def winning(flexible):
        live = {"*", "A", "B"}
        levels = [len(live)]
        while True:
            kept = {
                s
                for s in live
                if all(live.intersection(moves(s, key, flexible)) for key in "AB")
            }
            if kept == live:
                return live, levels
            live = kept
            levels.append(len(live))

    assert winning(False) == (set(), [3, 1, 0])
    assert "*" in winning(True)[0]
    print(
        "edits: 127 offline scripts fit; online winning states 3 -> 1 -> 0; flexible slot wins"
    )


def evidence():
    # Each rule has positive premises. A cache must agree with recomputing from live roots.
    rules = [
        ("u", {"edition", "sample"}),
        ("v", {"second"}),
        ("extra", {"other"}),
        ("notA", {"u"}),
        ("notA", {"extra"}),
        ("notC", {"v"}),
        ("onlyB", {"closed", "notA", "notC"}),
        ("loop", {"onlyB"}),
        ("onlyB", {"loop"}),
    ]

    def derive(roots):
        live = set(roots)
        while True:
            more = {name for name, needs in rules if needs <= live} - live
            if not more:
                return live
            live |= more

    def hypotheses(live):
        return {h for h in "ABC" if "not" + h not in live}

    start = {"edition", "sample", "second", "closed"}
    assert derive(start) >= {"onlyB", "loop"}
    assert hypotheses(derive(start - {"edition"})) == {"A", "B"}
    assert "loop" not in derive(start - {"edition"})
    assert "onlyB" in derive(start - {"edition"} | {"other"})
    assert "onlyB" not in derive(start - {"closed"})
    assert "onlyB" not in derive(set())
    print(
        "evidence: B -> AB on lost edition; independent support -> B; open family or cycle: no uniqueness"
    )


def queues():
    # Eight jobs ready at t=0; each nonempty queue has a unit-rate worker. A second bottleneck can mask it.
    for preserve, width in product((False, True), (1, 4)):
        routes = [(i if preserve else 0) % width for i in range(8)]
        time = max(routes.count(k) for k in range(width))
        assert time == (2 if preserve and width == 4 else 8)
        assert max(time, 8) == 8
    assert 0 % 2 == 2 % 2 and 0 % 4 != 2 % 4
    print(
        "ideal parallel stage: times 8,8,8,2; with parallel critical path of length 8: 8,8,8,8"
    )


if __name__ == "__main__":
    questions()
    lens()
    accounts()
    edits()
    evidence()
    queues()
