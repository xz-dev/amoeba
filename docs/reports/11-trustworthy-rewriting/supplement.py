"""What must we add to the observations already available? Tiny finite instances only."""

import argparse
import sys
from itertools import combinations, product
from pathlib import Path

from lab import fixed

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "10-checkable-refactoring")
)
from method import solve, verify


def minimum(clauses, names):
    # A set of probes hits every clause iff it separates the zero row from each incidence row.
    rows = [(False,) * len(names)] + [
        tuple(name in clause for name in names) for clause in clauses
    ]
    actions = [["reference"]] + [["different"]] * len(clauses)
    answer = solve(rows, actions)
    if not verify(rows, actions, answer):
        raise ValueError("invalid minimum certificate")
    return None if answer.key is None else tuple(names[j] for j in answer.key)


def supplement(actions, probes, given=()):
    """Actions: nonempty strings of one-character choices. Each probe gives 0, 1 or ? per row."""
    if not actions or not all(type(a) is str and a for a in actions):
        raise ValueError("need a nonempty, settled action set per world")
    if not set(given) <= probes.keys() or any(
        type(bits) is not str or len(bits) != len(actions) or set(bits) - set("01?")
        for bits in probes.values()
    ):
        raise ValueError("bad observations")
    available = tuple(name for name in probes if name not in given)
    choices = list(map(set, actions))
    cores, certain, possible = [], [], []
    for size in range(2, min(len(actions), len(set.union(*choices))) + 1):
        for group in combinations(range(len(actions)), size):
            if any(core.issubset(group) for core in cores):
                continue
            if set.intersection(*(choices[i] for i in group)):
                continue
            cores.append(set(group))
            answers = {q: {bits[i] for i in group} for q, bits in probes.items()}
            must = {q for q, values in answers.items() if {"0", "1"} <= values}
            may = must | {q for q, values in answers.items() if "?" in values}
            if not may:
                return None, None, group
            if not may.intersection(given):
                possible.append(may)
            if not must.intersection(given):
                certain.append(must)
    return minimum(possible, available), minimum(certain, available), None


def examples():
    fees = ["收", "免", "免", "免"]
    table = {"满百": "0011", "会员": "0101"}
    lo, hi, _ = supplement(fees, table, ["满百"])
    assert lo == hi == ("会员",)
    assert supplement(fees, {"满百": "0011"}, ["满百"])[2] == (0, 1)
    assert supplement(fees, {"满百": "0011", "会员": "0?01"}, ["满百"]) == (
        ("会员",),
        None,
        None,
    )
    assert supplement(["甲乙", "乙丙", "甲丙"], {})[2] == (0, 1, 2)
    # One hypothetical bit can split each pair separately, but not three distinct labels at once.
    assert supplement(["A", "B", "C"], {"q": "???"}) == (("q",), None, None)
    assert supplement(["A", "A"], {}) == ((), (), None)
    for bad in [([], {}), ([""], {}), (["A"], {"q": ""}), (["A"], {"q": "X"})]:
        try:
            supplement(*bad)
        except ValueError:
            continue
        raise AssertionError("unknown treated as a value")
    print(
        "fee: retain 满百, add",
        hi,
        "; absent: conflict (0,1); missing prediction: unresolved",
    )


def audit():
    # A second algorithm enumerates every joint reading instead of using conflict sets.
    count = 0
    for actions in product(("A", "B", "AB"), repeat=3):
        for bits in product("01?", repeat=6):
            tests = ["".join(bits[:3]), "".join(bits[3:])]
            low, high, witness = supplement(actions, dict(enumerate(tests)))
            readings = [[v if v != "?" else "01" for v in t] for t in tests]
            best = fixed(actions, readings)
            assert (len(high) if high is not None else float("inf")) == best
            if high is not None:
                assert fixed(actions, [readings[j] for j in high]) == len(high)
            # Different predictions for missing cells may give different true minima.
            completed = [list(product(*r)) for r in readings]
            optimistic = min(fixed(actions, t) for t in product(*completed))
            assert (len(low) if low is not None else float("inf")) <= optimistic
            if witness is not None:
                assert optimistic == float("inf")
            count += 1
    print("verified robust minimum and optimistic lower bound:", count, "tables")


def http(path):
    from bridge import CASES, protocol

    variants = protocol(path)
    cases = list(product(CASES, (0, 1), (0, 1), (0, 1)))

    # Order from bridge: reference / omit proxy / weaken proxy / omit exception.
    # Each observation is one binary question in one context, not one execution.
    def column(j, read):
        return "".join(str(int(read(flags[j], kinds))) for kinds, flags in variants)

    policy, reasons = {}, {}
    for j, ((name, *_), proxy, detectable, again) in enumerate(cases):
        scene = (name, proxy, detectable, again)
        policy["拦截", scene] = column(j, lambda f, _: any(f))
        reasons["方法不宜", scene] = column(j, lambda f, _: f[0])
        reasons["代理禁止", scene] = column(
            j, lambda f, k: f[1] and k[1][1] == "MUST NOT"
        )
        reasons["再次不宜", scene] = column(j, lambda f, _: f[2])
    faithful = ["留", "退", "退", "退"]
    assert supplement(faithful, policy, policy)[2] == (0, 2)
    assert supplement(["留", "退", "留", "退"], policy, policy)[:2] == ((), ())
    all_probes = policy | reasons
    _, bare, _ = supplement(faithful, all_probes)
    _, added, _ = supplement(faithful, all_probes, policy)
    assert len(bare) == 2 and added == (("代理禁止", ("POST-once", 1, 0, 0)),)
    assert all_probes[added[0]] == "1001"
    assert (
        supplement(faithful, policy | {q: "????" for q in reasons}, policy)[1] is None
    )
    # A fifth draft weakens the prohibition only after a failed automatic retry.
    # Its final policy is unchanged. Keep the original observations, including the added one.
    retained = (*policy, *added)
    extended = {
        key: bits + bits[2 if key[0] == "代理禁止" and key[1][-1] else 0]
        for key, bits in all_probes.items()
    }
    assert all(extended[q][4] == extended[q][0] for q in retained)
    assert sum(bits[4] != bits[0] for bits in extended.values()) == 2
    _, extra, _ = supplement([*faithful, "退"], extended, retained)
    assert extra == (("代理禁止", ("POST-once", 1, 0, 1)),)
    for i, verdict in enumerate([*faithful, "退"]):
        assert all(extended[q][i] == extended[q][0] for q in (*retained, *extra)) == (
            verdict == "留"
        )
    print("held-out draft survives old plan; after extending the question, add:", extra)
    print(
        "RFC: policy-only witness (0,2); from scratch:",
        bare,
        "; add:",
        added,
        "answers: 1001",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--rfc", type=Path, help="also test the pinned text and local Amoeba seed"
    )
    args = parser.parse_args()
    examples()
    audit()
    if args.rfc:
        http(args.rfc)
