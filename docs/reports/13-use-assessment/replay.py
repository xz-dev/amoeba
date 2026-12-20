"""Reproduce the finite examples in report 13. No network or external services."""

import argparse
from collections import Counter
from itertools import product
from math import inf
from pathlib import Path
from runpy import run_path

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / '11-trustworthy-rewriting'


def batches(values):
    for size in range(5):
        yield from product(values, repeat=size)


def totals(xs):
    # Independent of the .al expressions: count the chargeable orders.
    return 8 * sum(x < 100 for x in xs), 8 * sum(0 < x < 100 for x in xs)


def charges(check_amoeba):
    old = list(batches([99, 100, 101]))
    full = list(batches([0, 99, 100, 101]))
    assert len(old) == 121 and len(full) == 341
    assert all(a == e for a, e in map(totals, old))
    assert totals(()) == (0, 0) and totals((0,)) == (8, 0)
    for xs in full:
        a, e = totals(xs)
        assert a - e == 8 * xs.count(0)
    print('A vs E: equal 121/121; adding 0 separates 220/341; [0] -> 8, 0')
    if not check_amoeba:
        print('Amoeba: not run (use --amoeba with the local seed)')
        return

    # The seed takes scalar entry arguments. Give each batch a literal caller.
    bind = run_path(str(PREVIOUS / 'bridge.py'))['bind']
    source = (HERE / 'fees.al').read_text(encoding='utf-8')
    cases = [(f'样本{i}{name}', xs, name, expected) for i, xs in enumerate(full)
             for name, expected in zip(('原稿', '免零稿'), totals(xs), strict=True)]
    calls = [f'{entry}() {{ return 整批(金额序列={list(xs)},计费={name}) }}'
             for entry, xs, name, _ in cases]
    run = bind(source + '\n' + '\n'.join(calls), 'fees.al')
    for entry, xs, name, expected in cases:
        actual = run(entry)
        assert actual == expected, (name, xs, expected, actual)
    print(f'Amoeba: {len(cases)} simulated returns match the counting model')


def tables():
    lab = run_path(str(PREVIOUS / 'lab.py'))
    counts = Counter()
    for cells in product(('A', 'E', 'AE'), repeat=4):
        # In row-major order: one decision for each observable group.
        a, b, c, d = map(set, cells)
        shared = bool(a & b & c & d)
        rows = bool(a & b) and bool(c & d)
        columns = bool(a & c) and bool(b & d)
        counts['shared' if shared else (rows, columns)] += 1
        for probes, expected in [([], 0 if shared else inf),
                                 (['0011'], 0 if shared else 1 if rows else inf),
                                 (['0101'], 0 if shared else 1 if columns else inf),
                                 (['0011', '0101'], 0 if shared else 1 if rows or columns else 2)]:
            cost, tree = lab['ask'](cells, probes)
            assert cost == expected, (cells, probes, cost, expected)
            if cost != inf:
                assert lab['check_tree'](cells, probes, tree) == cost
    assert counts == {'shared': 31, (True, False): 14, (False, True): 14,
                      (True, True): 4, (False, False): 18}
    print('81 tables: shared 31; fact only 14; policy only 14; either 4; both needed 18')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run without -O: this experiment requires assertions')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--amoeba', action='store_true', help='also simulate fees.al')
    args = parser.parse_args()
    tables()
    charges(args.amoeba)
