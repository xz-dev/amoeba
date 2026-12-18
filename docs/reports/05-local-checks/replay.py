"""Finite experiments for §4.6 and §8.6–8.7. Python standard library only."""
from collections import deque
from itertools import product

if not __debug__:
    raise SystemExit('Run with assertions enabled')

# Initial control 0 and balance 0. A machine is (step, final adjustment).
def value(machine, xs):
    step, end = machine
    q = balance = 0
    for x in xs:
        q, amount = step(q, x)
        balance += amount
    return balance + end(q)


def edge(machine, q, x):
    step, end = machine
    next_q, amount = step(q, x)
    return next_q, amount + end(next_q) - end(q)


def compare(left, right, alphabet):
    if value(left, ()) != value(right, ()):
        return ()
    queue = deque([(0, 0, ())])
    seen = {(0, 0)}
    while queue:
        p, q, prefix = queue.popleft()
        for x in alphabet:
            a, first = edge(left, p, x)
            b, second = edge(right, q, x)
            if first != second:
                return prefix + (x,)
            if (a, b) not in seen:
                seen.add((a, b))
                queue.append((a, b, prefix + (x,)))
    return None


def fee(x):
    return 8 if x < 100 else 0


# Each comparison and transition is constant within <100, =100, >100.
amounts = (99, 100, 101)
direct = (lambda q, x: (0, fee(x)), lambda q: 0)
refund = (lambda q, x: (0, 8 - (8 if x >= 100 else 0)), lambda q: 0)
deferred = (lambda q, x: (fee(x), q), lambda q: q)
strict = (lambda q, x: (0, 0 if x > 100 else 8), lambda q: 0)
stop = (lambda q, x: (q or x >= 100, 0 if q else fee(x)), lambda q: 0)
for name, other, expected in [('refund', refund, None), ('deferred', deferred, None),
                              ('strict', strict, (100,)), ('exit', stop, (100, 99))]:
    witness = compare(direct, other, amounts)
    assert witness == expected
    if witness is not None:
        assert value(direct, witness) != value(other, witness)
    print(name, 'equal' if witness is None else f'shortest mismatch: {witness}')

# Compare a two-state machine with its forced one-state candidate. A shortest
# witness has length at most two: a shortest path to one of two states + one edge.
letters = (0, 1)
short_words = [xs for n in range(3) for xs in product(letters, repeat=n)]
counts = {None: 0, 2: 0}
for table in product(letters, repeat=10):
    def step(q, x):
        i = 2 * q + x
        return table[i], table[i + 4]

    machine = (step, lambda q: table[8 + q])
    base = value(machine, ())
    single = [value(machine, (x,)) - base for x in letters]
    candidate = (lambda q, x: (0, single[x]), lambda q: base)
    witness = compare(machine, candidate, letters)
    assert witness == next((w for w in short_words if value(machine, w) != value(candidate, w)), None)
    counts[None if witness is None else len(witness)] += 1
assert counts == {None: 366, 2: 658}
print('two-state tables by shortest mismatch length (None = additive):', counts)

# Independent design: members and orders at/above the threshold are free.
# 99, 100, 119, 120 are boundary samples; the full interval follows algebraically.
keys = (99, 100, 119, 120)
contexts = tuple(product(keys, (False, True)))


def allowed(threshold, caller):
    answers = {z: {False, True} for z in keys}
    for amount, member in contexts:
        wanted = member or amount >= threshold
        answers[amount] &= {b for b in (False, True) if caller(member, b) == wanted}
    return answers


def by_value(caller, amount, member, h):
    # Python reads h[amount] before calling the predicate, even for a member.
    return caller(member, h[amount])


def forward(threshold, caller, h):
    return all(by_value(caller, a, member, h) == (member or a >= threshold) for a, member in contexts)


def delegate(member, answer):
    return answer


def handle_member(member, answer):
    return member or answer


old, new = [allowed(t, handle_member) for t in (100, 120)]
changed = {z for z in keys if old[z] - new[z]}
assert changed == {100, 119}
assert not allowed(100, delegate)[99]
for caller in (delegate, handle_member):
    for t in (100, 120):
        permits = allowed(t, caller)
        for bits in product((False, True), repeat=len(keys)):
            h = dict(zip(keys, bits))
            assert forward(t, caller, h) == all(h[z] in permits[z] for z in keys)
            if caller is handle_member and forward(100, caller, h):
                assert forward(120, caller, h) == all(h[z] in new[z] for z in changed)
# Changing the implementation invalidates the old pointwise guarantee at 120.
mutant = {z: z > 120 for z in keys}
assert all(mutant[z] in new[z] for z in changed)
assert not forward(120, handle_member, mutant) and mutant[120] not in new[120]
print('port checks: 2 callers × 2 rules × 16 tables; changed samples:', sorted(changed))


# §4.3.1: use the same eight inputs, but also observe every lookup.
class PriceTable:
    def __init__(self):
        self.calls = []

    def __getitem__(self, amount):
        self.calls.append(amount)
        return amount >= 100


eager = PriceTable()
assert forward(100, handle_member, eager)
assert eager.calls == [99, 99, 100, 100, 119, 119, 120, 120]


def guarded(amount, member, h):
    if member:
        return True
    return h[amount]


short = PriceTable()
for amount, member in contexts:
    before = len(short.calls)
    assert guarded(amount, member, short) == (member or amount >= 100)
    assert short.calls[before:] == ([] if member else [amount])
assert short.calls == [99, 100, 119, 120]
print('same results; lookups before/after guarding:', len(eager.calls), len(short.calls))

# Missing price data must not affect a member. Eager evaluation still fails.
assert guarded(99, True, {}) is True
try:
    by_value(handle_member, 99, True, {})
except KeyError as exc:
    assert exc.args == (99,)
else:
    raise AssertionError('expected a lookup before the call')
