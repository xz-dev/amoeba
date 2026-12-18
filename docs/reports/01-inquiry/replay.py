"""Run from the Amoeba repository root: python3 -B docs/reports/01-inquiry/replay.py.
No network calls, no worktree edits. Use the local frontend, binder, and simulator.
"""
from itertools import product, combinations
from pathlib import Path
from subprocess import check_output
import sys

if not __debug__:
    raise SystemExit('Run with assertions enabled')
root = Path.cwd()
sys.path[:0] = [str(root / 'packages' / p) for p in ('sdk', 'core', 'frontend')]
from amoeba_sdk import Environment
from amoeba_frontend import parse
from amoeba_core import analyze, simulate

source = (root / 'examples/retry/cases/orders.al').read_text(encoding='utf-8')
entry = '本月订单'

def compile_case(text, external='客户端.查询'):
    program, errors = parse(text, 'in-memory.al')
    assert not errors, errors
    analysis = analyze(program, Environment('demo', frozenset({external}), fields=frozenset({'超时'})))
    assert not analysis.diagnostics, analysis.diagnostics
    return analysis


def run(analysis, stream, *, budget=None):
    name, args = (entry, [6]) if budget is None else ('查询订单', [6, budget])
    result = simulate(analysis, name, args, stream)
    assert result.error is None, result.error
    assert tuple(e.response for e in result.events) == tuple(stream[:len(result.events)])
    return result.result, len(result.events)


def decide(models, actions, ok):
    if not models:
        return None
    return [a for a in actions if all(ok(m, a) for m in models)]


def groups(models, view):
    buckets = {}
    for m in models:
        buckets.setdefault(view(m), []).append(m)
    return buckets


def shortest_probes(models, actions, ok, inputs, observe):
    good = [x for x in inputs if all(decide(cell, actions, ok)
             for cell in groups(models, lambda m: observe(m, x)).values())]
    if not good:
        return []
    n = min(map(len, good))
    return [x for x in good if len(x) == n]


def test_retry():
    base = compile_case(source)
    mutant = compile_case(source.replace('> 0', '> 1'))
    for r in (0, 3):
        diff = {}
        for seq in product('TSD', repeat=4):
            a, b = (run(p, seq, budget=r) for p in (base, mutant))
            if a != b:
                diff[''.join(seq)] = (a, b)
        assert set(diff) == (set() if r == 0 else {'TTTS', 'TTTD', 'TTTT'})
        print('guard >0 vs >1, r =', r, 'different (result, calls):', diff)

    # Instantiate two independent copies of the actual loop, with a fresh inner budget.
    # Physical sends are simulated boundary calls. No packets are captured or sent.
    inner = source[source.index('查询订单(月份, 超时最多重试) {'):].replace('查询订单', '内层').replace('客户端.查询', '网络.发送')
    budgets = range(4)
    streams = ['T' * t + final for t in range(16) for final in 'SD'] + ['T' * 16]
    traces = {}
    outer = {}
    for c in budgets:
        program = compile_case(source.replace('客户端.查询(月份=月份)', f'内层(月份=月份, 超时最多重试={c})') + '\n' + inner, '网络.发送')
        for r, s in product(budgets, streams):
            trace = run(program, s, budget=r)
            cap = (r + 1) * (c + 1)
            used = min(len(s), cap)
            assert trace == (s[used - 1], used), (r, c, s, trace)
            # Independently compose the actual one-loop simulator at both boundaries.
            results, offset = [], 0
            for _ in range(r + 1):
                y, n = run(base, s[offset:], budget=c)
                offset += n
                results.append(y)
                if y != 'T':
                    break
            out = run(base, results, budget=r)
            assert out == (trace[0], len(results)) and offset == trace[1]
            traces[c, r, s] = trace
            outer[c, r, s] = out
    assert len(traces) == 528
    print('nested loop vs formula vs two single loops:', len(traces), 'cases')
    timeout = 'T' * 16
    def cap_ok(c, r):
        return traces[c, r, timeout][1] <= 4
    def good(c, r):
        return cap_ok(c, r) and traces[c, r, 'TS'][0] == 'S'
    assert decide([], budgets, good) is None
    assert decide(budgets, budgets, cap_ok) == [0]
    assert decide(budgets, budgets, good) == []
    assert [decide([c], budgets, good) for c in budgets] == [[1, 2, 3], [0, 1], [0], [0]]
    # Same input family and same observation. Change only what counts as an answer.
    def obs(c, s):
        return outer[c, 3, s]
    choose = shortest_probes(budgets, budgets, good, streams, obs)
    identify = shortest_probes(budgets, budgets, lambda c, a: c == a, streams, obs)
    final_only = shortest_probes(budgets, budgets, good, streams, lambda c, s: obs(c, s)[0])
    assert choose == ['TS', 'TD'] and identify == ['TTTTTTS', 'TTTTTTD']
    assert final_only == ['TTTTS', 'TTTTD']
    print('shortest single streams: act', choose, 'identify', identify, 'act, final only', final_only)
    for s in (timeout, 'TS', 'TTTTS'):
        bins = groups(budgets, lambda c: outer[c, 3, s])
        choices = {k: (v, decide(v, budgets, good)) for k, v in bins.items()}
        print('physical stream', s, '(result, outer calls): (possible c, acceptable r)', choices)
    assert {outer[c, 3, timeout] for c in budgets} == {('T', 4)}
    assert [traces[c, 3, timeout][1] for c in budgets] == [4, 8, 12, 16]
    assert [outer[c, 3, 'TS'] for c in budgets] == [('S', 2)] + [('S', 1)] * 3
    assert all(good(c, outer[c, 3, 'TS'][1] - 1) for c in budgets)
    assert [outer[c, 3, 'TTTTS'][0] for c in budgets] == ['T', 'S', 'S', 'S']


def test_awk():
    # The only comparisons are >=100 and >100. Exactly three row classes suffice.
    programs = [f'$1 {op} 100 {{ {statement} }} {{ fee += 8 }} END {{ print fee + 0 }}'
                for op, statement in product(('>=', '>'), ('next', 'exit'))]
    table = {}
    for n in range(5):
        for rows in product((99, 100, 101), repeat=n):
            data = ''.join(f'{v}\n' for v in rows)
            table[rows] = tuple(int(check_output(['awk', p], text=True, input=data, timeout=5)) for p in programs)
    winners = [x for x, ys in table.items() if len(set(ys)) == 4]
    assert len(table) == 121 and min(map(len, winners)) == 4
    assert table[100, 99] == (8, 0, 16, 16)
    assert table[100, 101, 99, 99] == (16, 0, 24, 8)
    pair = list(zip(table[100,], table[101, 99]))
    assert len(set(pair)) == 4
    assert not any(len(a) + len(b) < 3 and len(set(zip(table[a], table[b]))) == 4
                   for a, b in combinations(table, 2))
    print('AWK:', len(table), 'row sequences x 4; shortest single full probes:', winners)
    for x in [(100, 99), (100, 101, 99, 99)]:
        print(x, table[x])
    print('two original probes:', pair)


def test_failures():
    bits = list(product(range(2), repeat=2))
    def parity(m):
        return m[0] ^ m[1]
    for i in (0, 1):
        assert all(sorted(map(parity, group)) == [0, 1] for group in groups(bits, lambda m: m[i]).values())
    assert all(len(set(map(parity, group))) == 1 for group in groups(bits, lambda m: m).values())
    acts = range(3)
    for pair in combinations(acts, 2):
        assert decide(pair, acts, lambda m, a: m != a)
    assert decide(acts, acts, lambda m, a: m != a) == []
    # In §3.5, changing the destination removes a visible edge to reject.
    good = {('entry', 'start', 'check'), ('check', 'success', 'pay'), ('check', 'fail', 'reject')}
    bypass = ('check', 'fail', 'pay')
    moved = good - {('check', 'fail', 'reject')} | {bypass}
    def view(edges):
        return {(s, d) for s, _, d in edges}
    assert view(good) != view(moved)
    assert view(good) == view(good | {bypass})
    print('XOR, three-way conflict, and graph projection counterexamples: OK')


if __name__ == '__main__':
    test_retry()
    test_awk()
    test_failures()
