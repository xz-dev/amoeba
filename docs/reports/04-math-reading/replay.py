"""Check the pinned snippet from §8.1.2, not arbitrary Markdown code blocks."""
from itertools import product
from pathlib import Path
from subprocess import check_output

if not __debug__:
    raise SystemExit('Run with assertions enabled')

awk = '''$1 >= 100 { next }

{
    fee += 8
}

END {
    print fee + 0
}'''
design = Path(__file__).resolve().parents[2] / 'amoeba-v1-design.md'
section = design.read_text(encoding='utf-8').split('#### 8.1.2 ', 1)[1].split('\n### ', 1)[0]
assert f'```awk\n{awk}\n```' in section, 'Check the source and observation boundary again'


def required(xs):
    return sum(0 if x >= 100 else 8 for x in xs)


def refund(xs, free):
    return 8 * len(xs) - sum(8 for x in xs if free(x))


def batch(xs):
    return 0 if sum(xs) >= 100 else 8 * len(xs)


cases = [xs for n in range(4) for xs in product((60, 99, 100, 101), repeat=n)]
assert len(cases) == 85
for xs in cases:
    rows = ''.join(f'{x}\n' for x in xs)
    output = check_output(['awk', awk], input=rows, text=True, timeout=5)
    assert int(output) == refund(xs, lambda x: x >= 100) == required(xs), (xs, output)
print('AWK, refund and independent rule agree:', len(cases))

for name, calc, count, first in [
    ('strict', lambda xs: refund(xs, lambda x: x > 100), 45, (100,)),
    ('batch', batch, 68, (60, 60)),
]:
    bad = [xs for xs in cases if calc(xs) != required(xs)]
    assert len(bad) == count and bad[0] == first, bad[:3]
    print(name, len(bad), 'mismatches; first:', first, calc(first), 'expected', required(first))

assert all(batch([x]) == required([x]) for x in range(201))
# A shared error passes a two-way comparison but fails the human example 100 -> 0.
assert refund([100], lambda x: x > 100) == sum(8 for x in [100] if x <= 100) == 8
assert required([100]) == 0
