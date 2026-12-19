"""Reproduce the paper examples. Standard library; --amoeba also uses a local seed."""
from itertools import combinations, product
from pathlib import Path
import sys

if not __debug__:
    raise SystemExit('Run with assertions enabled')


def refer(monthly, instances):
    # Original instance, current provider for the role, all instances of this definition.
    return {'original': {'A'}, 'role': {monthly}, 'definition': set(instances)}


assert all(s == {'A'} for s in refer('A', ['A']).values())
after = refer('B', ['A', 'B'])
assert list(after.values()) == [{'A'}, {'B'}, {'A', 'B'}]
print('after split:', {rule: sorted(ids) for rule, ids in after.items()})


def signatures(base, edits):
    return [tuple(t[i] - b for t in edits) for i, b in enumerate(base)]


assert signatures([3, 3], [[3, 3], [3, 1]]) == [(0, 0), (0, -2)]
assert signatures([2, 3], [[2, 3], [1, 2]]) == [(0, -1), (0, -1)]
# Check the two-site, two-edit criterion against independent candidate offsets.
trials = 0
for base, first, second in product(product(range(3), repeat=2), repeat=3):
    edits = [first, second]
    can_share = all(any(tuple(b + z for b in base) == goal for z in range(-2, 3)) for goal in edits)
    assert can_share == (len(set(signatures(base, edits))) == 1)
    trials += 1
print('two-site offset tables:', trials)


# Check every target and every set of marked identities. Pair swaps generate all
# permutations of the unmarked items; each marked identity must stay fixed.
pairs = 0
for n in range(1, 8):
    universe = set(range(n))
    subsets = [set(s) for k in range(n + 1) for s in combinations(universe, k)]
    for target in subsets:
        minimum = n
        for marks in subsets:
            stable = all((i in target) == (j in target)
                         for i, j in combinations(universe - marks, 2))
            assert stable == (target <= marks or universe - target <= marks)
            if stable:
                minimum = min(minimum, len(marks))
            pairs += 1
        assert minimum == min(len(target), n - len(target))
print('target/mark pairs, n=1..7:', pairs)


def run_seed():
    root = Path(__file__).resolve().parents[3]
    sys.path[:0] = [str(root / 'packages' / p) for p in ('sdk', 'frontend', 'core')]
    from amoeba_core import analyze, simulate
    from amoeba_frontend import parse
    from amoeba_sdk import Environment

    text = (root / 'examples/retry/cases/orders.al').read_text(encoding='utf-8')
    loop = text[text.index('查询订单(月份, 超时最多重试) {'):]
    entries = ('日报', '月报')

    def program(shared, daily, monthly):
        lines = []
        if shared:
            assert daily == monthly
            lines.append(f'共享(当前月份) {{ return 查询订单(月份=当前月份, 超时最多重试={daily}) }}')
        for entry, budget in zip(entries, (daily, monthly)):
            expr = ('共享(当前月份=当前月份)' if shared else
                    f'查询订单(月份=当前月份, 超时最多重试={budget})')
            lines.append(f'{entry}(当前月份) {{ return {expr} }}')
        source = '\n'.join(lines + [loop])
        tree, errors = parse(source, 'in-memory.al')
        env = Environment(f'{shared}-{daily}-{monthly}', frozenset({'客户端.查询'}), frozenset({'超时'}))
        analysis = analyze(tree, env)
        assert not errors and not analysis.diagnostics, (errors, analysis.diagnostics)
        return analysis

    def observe(analysis, entry, stream):
        run = simulate(analysis, entry, [6], list(stream))
        assert run.error is None, run.error
        return run.result, tuple((e.name, e.args, e.response) for e in run.events), run.remaining

    separate, shared = program(False, 3, 3), program(True, 3, 3)
    compared = 0
    for entry in entries:
        for stream in product('TSD', repeat=4):
            assert observe(separate, entry, stream) == observe(shared, entry, stream)
            compared += 1
    print('before: equal paired observations:', compared)

    def outcomes(analysis):
        return tuple(observe(analysis, entry, 'TTS')[0] for entry in entries)

    required = ('S', 'T')
    assert outcomes(program(False, 3, 1)) == required
    assert outcomes(program(True, 1, 1)) == ('T', 'T')
    for r in range(4):
        assert outcomes(program(True, r, r)) != required
    print('after TTS (daily, monthly): separate = (S, T); shared at 1 = (T, T)')

    # The original request fixes both entries and their limits, not the candidate.
    def mismatches(candidate):
        failed = []
        for entry, limit in [('日报', 4), ('月报', 2)]:
            for stream in product('TSD', repeat=4):
                count = next((i for i, r in enumerate(stream[:limit], 1) if r != 'T'), limit)
                events = tuple(('客户端.查询', (6,), r) for r in stream[:count])
                expected = stream[count - 1], events, stream[count:]
                if observe(candidate, entry, stream) != expected:
                    failed.append((entry, stream))
        return failed

    wrong = mismatches(program(False, 1, 1))
    assert wrong == [('日报', ('T', 'T', a, b)) for a, b in product('TSD', repeat=2)]
    assert not mismatches(program(False, 3, 1))
    print('both lowered: 0/81 monthly mismatches, 9/81 daily; monthly only: 0/162')


if '--amoeba' in sys.argv:
    run_seed()
