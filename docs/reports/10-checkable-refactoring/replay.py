"""Finite experiments, not a C frontend or a whole-program class merger."""
from collections import defaultdict
from itertools import product
from pathlib import Path
import sys

if not __debug__:
    raise SystemExit('Run without -O')

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here.parents[2] / 'packages' / p) for p in ('sdk', 'core', 'frontend')]
from amoeba_core import analyze, simulate
from amoeba_frontend import parse
from amoeba_sdk import Environment
from method import distinguish, solve, verify
from probes import constructors, fragments, probes as make_probes, signatures, tests

source = (here / 'cases.al').read_text(encoding='utf-8')
env = Environment('slice', frozenset({'审计.记'}), frozenset({'超时'}))


def bind(text):
    tree, errors = parse(text, 'cases.al')
    assert not errors, errors
    analysis = analyze(tree, env)
    assert not analysis.diagnostics and not analysis.holes, analysis.diagnostics
    return analysis


original = bind(source)
classes = constructors(original, source)
assert len(classes) == 6


def where(fn):
    return f'{fn.name}@{1 + source.count(chr(10), 0, fn.span.start)}'


def observe(entry, args, stream=(), expected_error=None):
    r = simulate(analysis, entry, args, stream)
    assert not r.pending and not r.unchecked
    assert (r.error.code if r.error else None) == expected_error, (entry, args, r)
    events = tuple((e.name, tuple(k.name for k in e.keys), e.args, e.response) for e in r.events)
    return r.result, events, r.remaining


def pure(entry, *args):
    value, events, rest = observe(entry, args)
    assert not events and not rest
    return value


# Hypothesis: one constructor parameter and one unary operation play the same roles.
# Adapt the public keys explicitly, not by silently dropping them in observations.
probes = make_probes(classes)
consumers = '''
错键(额) { 账=余额账(额度=额) return 账.扣(数量=1) }
错读(额) { 账=用量账(额度=额) return 账.剩余 }
'''
analysis = bind(source + consumers + '\n'.join(probes.values()))


fingerprints = list(signatures(analysis, probes))
indices, key = distinguish(fingerprints)
groups = [[tuple(probes)[i] for i in group] for group in indices]
assert sorted(map(sorted, groups)) == sorted([sorted(['余额账', '用量账']), ['留底账'], ['审计账']])
for group in groups:
    if len(group) > 1:
        print('同职责候选', *(where(classes[n]) for n in group), len(tests), '条配对观察；保留两份状态')
print('最少辨别试验 类', [tests[j] for j in key])
assert len(key) == 1
returns_only, _ = distinguish([[r[0] for r in row] for row in fingerprints])
assert (0, 1, 3) in returns_only  # falsely include the auditing ledger
for cap, a, b in product(range(4), repeat=3):
    left = cap - a if a <= cap else cap
    expected = [left, left - b if b <= left else left]
    for name in ('余额账', '用量账'):
        assert pure('探' + name, cap, a, b) == expected
    values, events, rest = observe('探审计账', [cap, a, b], 'SD')
    assert values == expected and events == (('审计.记', ('量',), (a,), 'S'), ('审计.记', ('量',), (b,), 'D')) and not rest
assert pure('探留底账', 1, 1, 0) == [1, 1] != pure('探余额账', 1, 1, 0)
for cap, a in product(range(4), repeat=2):
    assert pure('双账', cap, a) == pure('同类', cap, a) == [cap - a if a <= cap else cap, cap]
assert pure('同物', 1, 1) == [0, 0] != pure('双账', 1, 1)
observe('错键', [1], expected_error='unknown_argument')
observe('错读', [1], expected_error='unresolved_field')
print('阻断', '留底账: 额=量=1；审计账: 多事件；同物: (1,1) 时第二账 1→0；错键、旧字段均失败')


chain, = fragments(original, classes)
assert tuple(f.name for f in chain) == ('拆开的核准', '算余', '截顶')
extra_text = source + '\n另用(x){ 物=算余(总=x,已用=0) return 物.读() }'
extra = bind(extra_text)
assert not list(fragments(extra, constructors(extra, extra_text)))
for args in product(range(6), repeat=3):
    total, used, asked = args
    assert pure(chain[0].name, *args) == pure('核准', *args) == min(asked, max(total - used, 0))
print('碎片候选', *(where(f) for f in chain), '216 组；加入独立入口后撤回')


def check_key(title, rows, goals, columns, expected):
    answer = solve(rows, goals)
    assert verify(rows, goals, answer) and answer.key == expected, answer
    names = None if answer.key is None else [columns[j] for j in answer.key]
    print('最少保留', title, names, '冲突行', answer.conflicts)


# Editing just the second account: choose one policy per observed key, not per test replay.
roles = [(1, 1, '甲'), (1, 1, '乙')]
options = [[name for name in ('余额账', '留底账') if pure('探'+name, 1, 1, 0)[0] == wanted]
           for wanted in (0, 1)]
check_key('只改乙', roles, options, ('额度', '量', '角色'), (2,))
check_key('只有统一开关', [r[:2] for r in roles], options, ('额度', '量'), None)


# Ordered execution vs simultaneous obligations on the same decision.
gaps = []
for x in range(202):
    r = simulate(analysis, '漏项', [x], [])
    if r.error:
        assert r.error.code == 'missing_return' and not r.pending and not r.unchecked
        gaps.append(x)
    else:
        assert pure('漏项', x) == int(x > 100)
    assert pure('分段', x) == pure('简化', x) == int(x >= 100)
assert gaps == [100]
for response in 'TSD':
    old = observe('多问', [100], response)
    new = observe('不问', [100], response)
    assert old[0] == new[0] == 0 and old[1:] == ((('审计.记', ('量',), (100,), response),), ())
    assert new[1:] == ((), (response,))
observe('多问', [100], expected_error='responses_exhausted')


def conflicts(rules):
    return [x for x in range(202) if not set.intersection({0, 1, 2}, *(allowed(x) for allowed in rules))]


sell = lambda x: {1} if x >= 100 else {0, 1, 2}
block = lambda x: {2} if x >= 200 else {0, 1, 2}
assert conflicts([sell, block]) == [200, 201]
assert all(not conflicts([r]) for r in (sell, block))
# Two independent decisions under one reduced key: the allowed sets must intersect.
contexts = [(99, '普通', 0), (99, '会员', 1)]
assert not any(all(v == wanted for _, _, wanted in contexts) for v in (0, 1))
assert all(int(kind == '会员') == wanted for _, kind, wanted in contexts)
check_key('99 元', [r[:2] for r in contexts], [[r[2]] for r in contexts], ('金额', '资格'), (1,))
# A real cross-policy contradiction under one identity, not just a missing input.
forbidden = lambda frozen: {0} if frozen else {0, 1}
assert [(amount, frozen) for amount, frozen in product((99, 100), (False, True))
        if not sell(amount) & forbidden(frozen)] == [(100, True)]
print('规则 金额 0..201：漏 100；同时要求首次冲突 200；跨规则 (100,冻结)；只传 99 不能兼顾两人；删审计 3/3 改观察')


# A hypothesis can fit every old example and still disagree off the diagonal.
models = {'逐项截零': lambda f, t, i, u: max(0, f-t) + max(0, i-u),
          'PR 第四版': lambda f, t, i, u: max(0, f-t + max(0, i-u)),
          '汇总截零': lambda f, t, i, u: max(0, f+i-t-u), '只看空闲': lambda f, t, i, u: max(0, f-t)}
cases = list(product(range(4), repeat=4))
measured = {x: pure('可用页', *x) for x in cases}
assert all(measured[x] == models['逐项截零'](*x) for x in cases)
for key, fn in list(models.items())[1:]:
    witnesses = [x for x in cases if measured[x] != fn(*x)]
    witness = min(witnesses, key=lambda x: (sum(x), x))
    print('反驳', key, len(witnesses), '/256', witness, measured[witness], '!=', fn(*witness))
assert measured[0, 1, 1, 0] == 1
# Generate a family, not a handpicked winner. One bit per counter controls early clamping.
def clamp(x, early):
    return max(0, x) if early else x


policies = list(product((False, True), repeat=2))
values = [[max(0, clamp(f-t, a) + clamp(i-j, b)) for f, t, i, j in cases] for a, b in policies]
parts, key = distinguish(values)
assert len(parts) == 4 and len(key) == 2
matched = [p for p, row in zip(policies, values) if all(row[j] == measured[cases[j]] for j in key)]
assert matched == [(True, True)] and values[-1] == list(measured.values())
print('最少辨别试验 截零位置', [cases[j] for j in key], '保留', matched)
assert (10 * 8) % 6 == 2 and all((10*n) % 6 != 0 for n in (4, 14, 16))


# A finite trace monitor for one negotiated stats queue. Length is checked separately.
def stats(trace):
    outstanding = False
    tags = None
    for event in trace:
        if event == 'used':
            if not outstanding:
                return 'unexpected completion'
            outstanding = False
        else:
            if outstanding:
                return 'double post'
            if tags is not None and tags != set(event):
                return 'changed subset'
            tags = set(event)
            outstanding = True
    return 'posted' if outstanding else 'obligation open'


assert stats([(4, 5, 6), 'used', (6, 4, 5)]) == 'posted'
assert stats([(4, 5, 6), 'used', (4, 5, 7)]) == 'changed subset'
assert stats([(4,), (4,)]) == 'double post'
assert stats([(4,), 'used']) == 'obligation open'
assert stats(['used']) == 'unexpected completion'
print('statsq: 换序可，等长换标签、双投和无投递完成被区分；仅回收仍欠补投')


# Scope: valid MQ, control queue present, no RSS/ALTQ, identical usable CPUs, default caps.
counts = defaultdict(int)
configs, decisions = [], []
for device, cpus, vectors in product((1, 2, 3, 4, 8, 9, 32, 33), (1, 2, 3, 4, 8, 9, 32, 33), (1, 3, 4, 5, 6, 10, 11, 35)):
    l = pure('Linux选队', device, cpus)
    f = pure('FreeBSD选队', device, cpus, 32)
    o = pure('OpenBSD选队', device, cpus, vectors)
    assert l == min(device, cpus) and f == min(device, cpus, 32)
    feasible = [1] + [q for q in range(2, 9) if q <= device and q <= cpus and q + 2 <= vectors]
    assert o == max(feasible)
    assert (l == f == o) == (l == 1 or (l <= 8 and l + 2 <= vectors))
    counts[l == f, f == o] += 1
    configs.append((device, cpus, vectors))
    decisions.append((l, f, o))
print('选队 512 组 (L=F,F=O)', dict(counts))
parts, key = distinguish(list(zip(*decisions)))
assert len(parts) == 3 and len(key) == 1
print('最少辨别试验 选队', [(configs[j], decisions[j]) for j in key])
# Pin all but one dimension to get interpretable contrasts, not just a classifier.
for name, i, expected in [('Linux', 0, (0, 1)), ('FreeBSD', 1, (0, 1)), ('OpenBSD', 2, (0, 1, 2))]:
    check_key(name, configs, [[v[i]] for v in decisions], ('设备', '核', '向量'), expected)
check_key('当前两队', [(0, 0), (0, 2)], [[0], [0]], ('旧出口', '原序号'), ())
check_key('扩到四队', [(0, 0), (0, 2)], [[0], [2]], ('旧出口', '原序号'), (1,))
assert pure('FreeBSD选队', 4, 4, 2) == pure('OpenBSD选队', 4, 4, 4) == 2
assert pure('FreeBSD选队', 4, 4, 2) != pure('OpenBSD选队', 4, 4, 6) == 4
for length, batch in product((6143, 6144, 6145, 10239, 10240, 10241), (1, 2, 32)):
    after, lost, signal = pure('输入批', length, batch)
    assert after + lost == length + batch and lost == (batch if length > 10240 else 0)
    assert signal == int(length > 6144)
print('ifiq 旧长 10240 来 2:', pure('输入批', 10240, 2), '旧长 10241 来 2:', pure('输入批', 10241, 2))

# Same queue index, three encodings. No traffic classes, cached TX choice or XPS hit.
for index, size in product(range(32), range(1, 33)):
    recorded = index + 1
    linux = recorded - 1
    while linux >= size:
        linux -= size
    assert linux == index % size
assert 0 % 2 == 2 % 2 and 0 % 4 != 2 % 4
print('RX→TX: 1024 组有标记时同答；0 与 2 在两队同答，四队时分开')

# Counterfactual at the OpenBSD priq selector, not an OS benchmark.
for flows, bins, expected in [([0, 1, 2, 3] * 2, 4, [2, 2, 2, 2]),
                              ([0, 1, 2, 3] * 2, 2, [4, 4]), ([0] * 8, 4, [8, 0, 0, 0])]:
    hist = [[sum((flow if tagged else 0) % bins == j for flow in flows) for j in range(bins)]
            for tagged in (False, True)]
    assert hist == [[8] + [0] * (bins - 1), expected]
    print('TX 选择 无标记 / 带 RX 序号', hist)

# Toy hypotheses about concentration, not measured rates. Each stage can collapse all IDs.
stages = ('RX集中', '标识丢失', '单TX', '单执行者')
interventions = [()] + [(j,) for j in range(4)]


def predict(faults, fix):
    ids = [0, 1, 2, 3]
    for stage in range(4):
        if stage in faults and stage not in fix:
            ids = [0] * len(ids)
    return len(set(ids))


faults = [{i} for i in range(4)] + [{0, 1}, {1, 2}]
pred = [[predict(f, fix) for fix in interventions] for f in faults]
assert distinguish([r[:1] for r in pred])[1] == ()
assert len(distinguish(pred[:4])[1]) == 3
groups, key = distinguish(pred)
assert len(key) == 4 and (4, 5) in groups
extra = [(0, 1), (1, 2), (0, 2)]
_, next_key = distinguish([[predict(f, fix) for fix in extra] for f in faults[-2:]])
assert len(next_key) == 1
print('集中假说: 基线全同；四种单因需 3 次；加双因后四次单独干预仍有一组不分，补试',
      [stages[i] for i in extra[next_key[0]]])
