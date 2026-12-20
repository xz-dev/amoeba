"""Recover interfaces from study 10's pinned C observations. No kernel or network access."""

import argparse
import contextlib
import io
import runpy
import sys
from itertools import combinations, product
from pathlib import Path

from boundaries import factor


def load(cache):
    study = Path(__file__).resolve().parents[1] / "10-checkable-refactoring"
    sys.path.insert(0, str(study))
    saved = sys.argv
    try:
        sys.argv = ["sources.py", str(cache), "--cc"]
        with contextlib.redirect_stdout(io.StringIO()):
            data = runpy.run_path(str(study / "sources.py"))
    finally:
        sys.argv = saved
        sys.path.pop(0)
    return data


def pages(data):
    rows = dict(
        zip(data["samples"], zip(*data["signatures"], strict=True), strict=True)
    )
    assert len(rows) == 1024
    # Search before interpreting any input coordinates. Retain unused inputs for a fair comparison.
    for size in (1, 2, 3):
        for cols in combinations(range(3), size):
            table = {x: tuple(y[j] for j in cols) for x, y in rows.items()}
            price, count, tree = factor(table)
            cuts = [
                (part, len(set(t.values())))
                for part, (_, _, t) in tree.items()
                if len(part) < 5
            ]
            print("columns", cols, price, "bits;", count, "optima;", cuts)
            if cols in ((0,), (1,), (0, 1)):
                # Detect irrelevant inputs by substitution, not by the names of the columns.
                active = [
                    j
                    for j in range(5)
                    if any(table[x] != table[x[:j] + (0,) + x[j + 1 :]] for x in table)
                ]
                reduced = {tuple(x[j] for j in active): v for x, v in table.items()}
                bits, ways, nodes = factor(reduced)
                assert all(
                    reduced[tuple(x[j] for j in active)] == v for x, v in table.items()
                )
                print(
                    "  active",
                    active,
                    bits,
                    "bits;",
                    ways,
                    "optima;",
                    [p for p in nodes if len(p) < len(active)],
                )
    a, b = rows[0, 0, 1, 0, 0], rows[0, 1, 1, 0, 0]
    assert a == (4096, 4096, 4096) and b == (0, 4096, 0)
    print("same PR5, not PR4:", a, b)
    # Decode numeric tags at each source, then join by wire ID, not by the C identifier.
    specified = set(data["tags"].values())
    for header, driver in [("linux.h", "linux.c"), ("bsd.h", "bsd.c")]:
        ids = data["macros"](header, "S")
        ids.pop("NR")
        emitted = {ids[name] for name in data["writers"](driver)}
        print(
            driver,
            "specified without write site",
            sorted(specified - emitted),
            "additional write IDs",
            sorted(emitted - specified),
        )


def observations(data):
    # Also print the FreeBSD no-tag observation already exercised by the original harness.
    old = 'printf("%u\\n", priq_idx(n,&m));'
    new = 'printf("%u %d\\n", priq_idx(n,&m), pick_freebsd(&m,n,1));'
    assert data["network"].count(old) == 1
    rows = data["execute"](data["network"].replace(old, new))
    table = {}
    for (index, width), row, prior in zip(
        product(range(32), range(1, 33)), rows, data["tx_rows"], strict=True
    ):
        linux, free, openbsd, no_open, no_free = map(int, row.split())
        assert row.split()[:4] == prior.split()
        table[index, width] = (linux, free, openbsd)
        if (None, width) in table:
            assert table[None, width] == (None, no_free, no_open)
        table[None, width] = (None, no_free, no_open)
    return table


def groups(rows, widths, users):
    blocks = {}
    for x in [*range(32), None]:
        key = tuple(rows[x, w][j] for w in widths for j in users)
        if None in key:
            raise ValueError("missing observation, not an extra queue")
        blocks.setdefault(key, []).append(x)
    return list(blocks.values())


def main(cache):
    data = load(cache)
    pages(data)
    t = observations(data)
    for a, b in combinations(range(3), 2):
        assert all(
            t[i, n][a] == t[i, n][b] for i, n in product(range(32), range(1, 33))
        )
    differences = [n for n in range(1, 33) if t[None, n][1] != t[None, n][2]]
    assert differences == list(range(2, 33))
    print("tagged: three aligned; no tag: BSD differences", len(differences), "/32")
    for widths, expected in [
        ([2], 2),
        ([2, 4], 4),
        ([2, 3, 4], 12),
        (range(1, 33), 32),
    ]:
        f, o, joint = (groups(t, widths, users) for users in [(1,), (2,), (1, 2)])
        assert len(f) == len(o) == expected and len(joint) == expected + 1
        assert any(None in g and 1 in g for g in f) and any(
            None in g and 0 in g for g in o
        )
        assert [None] in joint
        print(
            widths,
            "minimum labels: FreeBSD",
            len(f),
            "OpenBSD",
            len(o),
            "both",
            len(joint),
        )
    try:
        groups(t, [2], [0])
    except ValueError:
        print("Linux no-tag: unknown")
    else:
        raise AssertionError("accepted a missing observation")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    main(parser.parse_args().cache)
