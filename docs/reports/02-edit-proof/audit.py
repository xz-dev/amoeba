"""Research prototype: test whether an observation survives future edits.
python3 -B audit.py                    # standard library + awk
python3 -B audit.py --amoeba           # from the Amoeba worktree with Lark
No files, services, or actual requests are changed. Finite deterministic models only.
"""
from collections import deque
from itertools import combinations, product
from pathlib import Path
import subprocess
import sys


def buckets(worlds, observe):
    groups = {}
    for w in worlds:
        groups.setdefault(observe(w), set()).add(w)
    return {k: frozenset(v) for k, v in groups.items()}


def common(cell, allowed):
    if not cell:
        raise ValueError('inconsistent evidence')
    return frozenset.intersection(*(allowed[w] for w in cell))


def step(cell, edit):
    return frozenset(edit[w] for w in cell)


def audit(groups, allowed, edits):
    """Multi-source BFS. An edit name is visible; its hidden result is not.
    Return a shortest conflict or the full reachable, successor-closed certificate.
    """
    if not groups:
        raise ValueError('inconsistent evidence')
    queue = deque((obs, cell, ()) for obs, cell in groups.items())
    proof = {}
    while queue:
        obs, cell, path = queue.popleft()
        if cell in proof:
            continue
        answers = common(cell, allowed)
        if not answers:
            return (obs, path, {m: sorted(allowed[m]) for m in sorted(cell)}), None
        proof[cell] = min(answers)
        for name, edit in edits.items():
            queue.append((obs, step(cell, edit), path + (name,)))
    return None, proof


def certified(cover, groups, allowed, edits):
    return (bool(groups) and all(g and any(g <= s for s in cover) for g in groups.values())
            and all(all(a in allowed[m] for m in s) and s and
                    all(any(step(s, e) <= t for t in cover) for e in edits.values())
                    for s, a in cover.items()))


def smallest_cover(groups, allowed, edits, *, partition=False):
    # Exhaustive reference only for the four-model example. Find states, not a score.
    valid = {}
    for n in range(1, len(allowed) + 1):
        for row in combinations(allowed, n):
            cell = frozenset(row)
            ok = common(cell, allowed)
            if ok:
                valid[cell] = min(ok)
    for size in range(1, len(valid) + 1):
        for subset in combinations(valid, size):
            if partition and sum(map(len, subset)) != len(allowed):
                continue
            cover = {s: valid[s] for s in subset}
            if certified(cover, groups, allowed, edits):
                return cover
    return None


def nested(r, c, stream):
    i = 0
    for k in range(1, r + 2):
        for _ in range(c + 1):
            y = stream[i]
            i += 1
            if y != 'T':
                return y, k, i
    return 'T', k, i


def experiment(B):
    h = B // 2
    worlds = range(B)
    edits = {'-': {c: max(0, c - 1) for c in worlds},
             '+': {c: min(B - 1, c + 1) for c in worlds}}
    # Derive actions from the loop, not from the proposed formula.
    allowed = {c: frozenset(r for r in worlds if nested(r, c, 'T' * (B * B))[2] <= B
                            and nested(r, c, 'TS')[0] == 'S') for c in worlds}
    for c in worlds:
        assert allowed[c] == {r for r in worlds if 2 <= (r + 1) * (c + 1) <= B}
    def probe(n, *, final=False, end='S'):
        return buckets(worlds, lambda c: nested(B - 1, c, 'T' * (n - 1) + end)[:1 if final else 2])
    def shortest(changes, final):
        # The suffix after the first non-timeout is never consumed. All-T is constant.
        for n in range(1, B * B + 1):
            gs = probe(n, final=final)
            assert set(gs.values()) == set(probe(n, final=final, end='D').values())
            failure, proof = audit(gs, allowed, changes)
            if failure is None:
                assert certified(proof, gs, allowed, changes)
                return n
    lengths = [shortest(e, f) for e, f in [({}, False), (edits, False), ({}, True), (edits, True)]]
    assert lengths == [2, h + 1, B + 1, B * h + 1], (B, lengths)
    windows = {frozenset(range(i, i + h)): int(i == 0) for i in range(h + 1)}
    for final, n in [(False, h + 1), (True, B * h + 1)]:
        assert certified(windows, probe(n, final=final), allowed, edits)
    for i in range(h + 1):
        row = list(windows)[i]
        for name, dst in [('-', max(0, i - 1)), ('+', min(h, i + 1))]:
            assert step(row, edits[name]) <= list(windows)[dst]
    if B == 4:
        failed, _ = audit(probe(2), allowed, edits)
        assert failed == (('S', 1), ('-',), {0: [1, 2, 3], 1: [0, 1], 2: [0]})
        print('TS conflict: observation, shortest edits, current model -> actions:', failed)
        assert smallest_cover(probe(3), allowed, edits) == windows
        assert smallest_cover(probe(3), allowed, edits, partition=True) is None
        exact = buckets(worlds, lambda c: c)
        assert len(smallest_cover(exact, allowed, edits, partition=True)) == 4
        print('TTS smallest certified memory:', [(sorted(s), a) for s, a in windows.items()])
        reset = dict(edits, reset={c: (3 if c else 0) for c in worlds})
        assert audit(probe(3), allowed, reset)[0] is not None
    print(f'{B=:2d}  (result,count) now/edits: {lengths[:2]}  result only: {lengths[2:]}  certified states: {len(windows)}')


def awk_case():
    models = list(product(('>=', '>'), ('next', 'exit')))
    def run(m, rows):
        op, control = m
        code = f'$1 {op} 100 {{ {control} }} {{ fee += 8 }} END {{ print fee + 0 }}'
        return int(subprocess.check_output(['awk', code], input=''.join(f'{r}\n' for r in rows), text=True, timeout=5))
    fee = {m: run(m, [100, 99]) for m in models}
    allowed = {m: frozenset([fee[m]]) for m in models}
    edits = {'toggle comparison': {(op, control): ('>' if op == '>=' else '>=', control) for op, control in models}}
    initial = buckets(models, fee.get)
    assert not audit(initial, allowed, {})[0]
    failure, _ = audit(initial, allowed, edits)
    assert failure[0:2] == (16, ('toggle comparison',))
    print('AWK conflict: observation, shortest edits, current model -> answers:', failure)
    extra = buckets(models, lambda m: (fee[m], run(m, [101, 99])))
    assert audit(extra, allowed, edits)[0] is None


def actual_amoeba():
    root = Path.cwd()
    sys.path[:0] = [str(root / 'packages' / m) for m in ('core', 'sdk', 'frontend')]
    from amoeba_frontend import parse
    from amoeba_core import analyze, simulate
    from amoeba_sdk import Environment
    text = (root / 'examples/retry/cases/orders.al').read_text()
    inner = text[text.index('查询订单(月份, 超时最多重试) {'):].replace('查询订单', '内层').replace('客户端.查询', '网络.发送')
    env = Environment('demo', frozenset({'网络.发送'}), fields=frozenset({'超时'}))
    count = 0
    for c in range(8):
        src = text.replace('客户端.查询(月份=月份)', f'内层(月份=月份, 超时最多重试={c})') + '\n' + inner
        parsed, errors = parse(src, 'memory.al')
        assert not errors, errors
        a = analyze(parsed, env)
        assert not a.diagnostics
        for r in range(8):
            cap = (r + 1) * (c + 1)
            streams = ['T' * n + last for n in range(cap) for last in 'SD'] + ['T' * cap]
            for s in streams:
                result = simulate(a, '查询订单', [6, r], s)
                assert not result.error, result.error
                y, k, used = nested(r, c, s)
                assert (result.result, len(result.events)) == (y, used)
                assert used == min(len(s), cap) and k == (used + c) // (c + 1)
                count += 1
    print('Amoeba actual nested calls: checked final result and send count for', count, 'terminal prefixes')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run without -O')
    for B in range(2, 18, 2):
        experiment(B)
    awk_case()
    if '--amoeba' in sys.argv:
        actual_amoeba()
