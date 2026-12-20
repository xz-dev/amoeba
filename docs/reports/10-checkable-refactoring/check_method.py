"""Independent small-table oracle and an out-of-domain transfer from report 08."""
from itertools import combinations, product
from pathlib import Path
from runpy import run_path

from method import Result, Unknown, distinguish, solve, verify

if not __debug__:
    raise SystemExit('Run without -O')


def brute(rows, allowed):
    # Explicitly enumerate per-row action assignments. No conflict extraction or mask search.
    for size in range(3):
        for key in combinations(range(2), size):
            for actions in product(*allowed):
                if all(actions[a] == actions[b] or any(rows[a][j] != rows[b][j] for j in key)
                       for a, b in combinations(range(3), 2)):
                    return key
    return None


subsets = [x for k in range(4) for x in combinations(range(3), k)]
count = 0
for inputs in product(product(range(2), repeat=2), repeat=3):
    for actions in product(subsets, repeat=3):
        proof = solve(inputs, actions)
        assert verify(inputs, actions, proof)
        assert proof.key == brute(inputs, actions), (inputs, actions, proof)
        count += 1
print('independent finite oracle:', count)

rows = [(0, 0), (0, 1), (1, 0)]
actions = [(1, 2), (2, 3), (1, 3)]
assert all(set(a) & set(b) for a, b in combinations(actions, 2))
proof = solve(rows, actions)
assert proof == Result((0,), ((0, 1, 2),))
assert not verify(rows, actions, Result((), proof.conflicts))  # erase the distinction
assert not verify(rows, actions, Result((0, 1), proof.conflicts))  # not minimum
assert not verify(rows, actions, Result((0,), ((0, 1),)))  # invented conflict
assert not verify(rows, actions, Result(None, proof.conflicts))  # spurious impossibility
assert not verify(rows, actions, Result((0,), ()))  # no lower bound
assert solve([(), (), ()], actions).key is None
assert distinguish([[1], [True]])[1] == (0,)
assert distinguish([[2, 2], [2, 2]]) == (((0, 1),), ())
for inputs, goals in [([], []), ([(0,), (1,)], [[0]]), ([(0,), ()], [[0], [1]]),
                      ([(None,)], [[1]]), ([(0,)], [None])]:
    try:
        solve(inputs, goals)
    except Unknown:
        continue
    raise AssertionError('missing evidence was accepted')
try:
    distinguish([(), ()])
except Unknown:
    pass
else:
    raise AssertionError('no experiments')
print('three-way conflict, five forged certificates, five incomplete inputs and empty experiment checked')

# A fourth task: can callers tell whether the read timed out after close failed?
old = run_path(str(Path(__file__).resolve().parents[1] / '08-type-judgments' / 'replay.py'))
rows, wanted = [], []
for stream in ('SS', 'TS', 'ST', 'TT'):
    events = []
    result = old['source'](stream, events)
    assert events == [('读取', stream[0]), ('关闭', stream[1])]
    rows.append((result, events[0][1], events[1][1]))
    wanted.append([stream[0] == 'T'])
only_result = [(r[0],) for r in rows]
loss = solve(only_result, wanted)
assert loss.key is None and verify(only_result, wanted, loss)
assert loss.conflicts[-1] == (2, 3)  # Earlier cuts can exclude the constant strategy.
repair = solve(rows, wanted)
assert repair.key == (1,) and verify(rows, wanted, repair)
print('report 08: ST and TT both return 2; retain the read outcome:', repair.key)
