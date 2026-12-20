"""Compare pinned C snapshots, hand-editable .al and Rust. No VM or network access."""

import argparse
import json
import re
import subprocess
import sys
from hashlib import sha256
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
if not __debug__:
    raise SystemExit("Checks require assertions; run without -O")


def source(file, digest):
    data = file.read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError(f"Wrong snapshot: {file}")
    return data.decode()


def bind(text, name):
    if str(HERE.parents[2] / "packages" / "sdk") not in sys.path:
        sys.path[:0] = [
            str(HERE.parents[2] / "packages" / p) for p in ("sdk", "core", "frontend")
        ]
    from amoeba_core import analyze, simulate
    from amoeba_frontend import parse
    from amoeba_sdk import Environment

    tree, issues = parse(text, name)
    if issues or tree.imports or tree.requirements:
        raise ValueError((name, issues or "unexpected dependency"))
    info = analyze(tree, Environment("11"))
    if info.diagnostics or info.holes:
        raise ValueError((name, info.diagnostics or info.holes))

    def call(entry, **args):
        if tuple(p.name for p in info.definition(entry).params) != tuple(args):
            raise ValueError((entry, "changed interface"))
        r = simulate(info, entry, tuple(args.values()), (), max_steps=300)
        if (
            r.pending
            or r.error
            or r.unchecked
            or r.events
            or r.supplements
            or type(r.result) is not int
            or r.result < 0
        ):
            raise ValueError((entry, r))
        return r.result

    return call


# Independent review table. U = unknown semantics to caller, not unknown to the test fixture.
# name, non-idempotent method, non-idempotent request, caller knows idempotent semantics
CASES = [
    ("PUT", 0, 0, 1),
    ("POST-known", 1, 0, 1),
    ("POST-U", 1, 0, 0),
    ("POST-once", 1, 1, 0),
]
# The binding table belongs to the reviewer, not to the translated program.
CLAUSES = {
    "方法不宜": ("client", "SHOULD NOT"),
    "代理禁止": ("proxy", "MUST NOT"),
    "再次不宜": ("client", "SHOULD NOT"),
}


def inventory(text):
    section = text.rsplit("9.2.2.  Idempotent Methods", 1)[1].split(
        "9.2.3.  Methods and Caching"
    )[0]
    clean = " ".join(section.split())
    items = re.findall(
        r"A (client|proxy) (MUST NOT|SHOULD NOT) automatically retry ([^.]+)\.", clean
    )
    modals = re.findall(
        r"\b(?:MUST|SHALL|SHOULD|MAY|REQUIRED|RECOMMENDED|OPTIONAL)\b", clean
    )
    if len(items) != len(modals) or not items:
        raise ValueError("unmapped normative text")
    return items


def labels(items):
    return [(who, modal) for who, modal, _ in items]


def relocation(items):
    first, middle, last = items
    moved = [last, middle, first]
    copied = [first, middle, first]
    changed = [(*first[:2], first[2].replace("never applied", "applied")), middle, last]
    assert all(labels(case) == labels(items) for case in (moved, copied, changed))
    # Even a unique textual hit only proposes a location, not a new authorization.
    hits = [
        [i for i, item in enumerate(case) if item == first]
        for case in (moved, copied, changed)
    ]
    assert hits == [[2], [0, 2], []] and last not in copied
    print("RFC relocation: same labels; old first sentence now at (0-based)", hits)


def protocol(path):
    text = source(
        path, "21c1cdce6ab0e5509b04d84a28000836c7a087cf786efe6f04877ebfff47232a"
    )
    items = inventory(text)
    clauses = labels(items)
    assert clauses == list(CLAUSES.values())
    relocation(items)
    raw = (HERE / "retry.al").read_text()

    # Mutate copies, never the RFC or a submitted file.
    def results(program):
        call = bind(program, "retry.al")
        ans = []
        for (name, method, request, known), proxy, detectable, again in product(
            CASES, (0, 1), (0, 1), (0, 1)
        ):
            expected = (
                int(name in ("POST-U", "POST-once") and not detectable),
                int(proxy and name == "POST-once"),
                again,
            )
            actual = (
                call(
                    "方法不宜",
                    方法非幂等=method,
                    已知语义幂等=known,
                    可辨未生效=detectable,
                ),
                call("代理禁止", 作为代理=proxy, 请求非幂等=request),
                call("再次不宜", 自动重试失败=again),
            )
            ans.append((expected, actual))
        return ans

    rows = results(raw)
    assert all(e == a for e, a in rows)
    miss = results(raw.replace("return 请求非幂等", "return 0"))
    assert all((e[0], e[2]) == (a[0], a[2]) for e, a in miss)
    # Both the candidate and its own checklist omit the middle rule. Check against the upstream census.
    shared = {name: rule for name, rule in CLAUSES.items() if name != "代理禁止"}
    assert set(clauses) - set(shared.values()) == {("proxy", "MUST NOT")}
    assert len(clauses) - len(shared) == 1
    assert sum(e != a for e, a in miss) == 4
    # A separate, deliberately strict policy suppresses on either warning or prohibition.
    assert sum(any(e) != any(a) for e, a in miss) == 1
    weak = labels(
        inventory(
            text.replace(
                "A proxy MUST NOT automatically retry",
                "A proxy SHOULD NOT automatically retry",
            )
        )
    )
    assert weak[1] == ("proxy", "SHOULD NOT") and weak != clauses

    def severity(flags, kinds):
        return {kind for flag, (_, kind) in zip(flags, kinds, strict=True) if flag}

    assert sum(severity(e, clauses) != severity(a, weak) for e, a in rows) == 4
    assert all(bool(severity(e, clauses)) == bool(severity(a, weak)) for e, a in rows)
    lost = results(raw.replace("if 可辨未生效 > 0 { return 0 }", ""))
    assert sum(e != a for e, a in lost) == 8
    print(
        "RFC: 3 anchors; 32 cases; omit proxy: blind 0 / policy 1 / clause 4; weaken: policy 0 / strength 4; exception 8"
    )
    # Keep clause triggers separate from the host policy. The caller supplies the review question.
    return [
        (kinds, [actual for _, actual in observations])
        for kinds, observations in (
            (clauses, rows),
            (clauses, miss),
            (weak, rows),
            (clauses, lost),
        )
    ]


HEADER = r"""
#include <stdio.h>
#include <stdint.h>
typedef unsigned long u_long;
typedef unsigned int u_int;
_Static_assert(sizeof(long)==8 && sizeof(u_int)==4, "LP64 required");
#define __unused
struct vtballoon_softc;
struct { u_int v_free_target, v_inactive_target; } vm_cnt;
static u_int f, i;
static unsigned reads;
static u_int vm_free_count(void) { reads++; return f; }
static u_int vm_inactive_count(void) { reads++; return i; }
#define PAGE_SIZE (1 << 12)
#define ptoa(x) ((x) << 12)
"""
DRIVER = r"""
int main(void) {
  while (scanf("%u%u%u%u", &f, &vm_cnt.v_free_target, &i, &vm_cnt.v_inactive_target)==4) {
    reads = 0;
    u_long answer = CALL;
    printf("%lu %u\n", answer, reads);
  }
}
"""


def invoke(args, data, tmp):
    return subprocess.run(
        args,
        input=data,
        cwd=tmp,
        text=True,
        check=True,
        capture_output=True,
        timeout=20,
    ).stdout


def compile_c(body, call, data, tmp):
    name = "vtballoon_mem_available"
    unit = HEADER + body + DRIVER.replace("CALL", name + call)
    clang = ["clang", "-std=c11", "-x", "c", "-"]
    ast = json.loads(
        invoke(
            clang
            + [
                "-fsyntax-only",
                "-Xclang",
                "-ast-dump=json",
                "-Xclang",
                "-ast-dump-filter=" + name,
            ],
            unit,
            tmp,
        )
    )

    def nodes(node):
        yield node
        for child in node.get("inner", ()):
            yield from nodes(child)

    counts = [
        sum(n["kind"] == kind for n in nodes(ast))
        for kind in ("IfStmt", "CallExpr", "ReturnStmt")
    ]
    invoke(clang + ["-O2", "-o", "run"], unit, tmp)
    return counts, numbers(invoke(["./run"], data, tmp))


def numbers(output):
    rows = [tuple(map(int, line.split())) for line in output.splitlines()]
    assert all(len(row) == 2 for row in rows)
    return rows


def arithmetic(cache, amoeba):
    maximum = 2**32 - 1
    inputs = list(product(range(4), repeat=4)) + [
        (maximum, 0, 1, 0),
        (0, maximum, maximum, 0),
        (maximum, 0, maximum, 0),
        (0, maximum, 0, maximum),
    ]
    data = "".join(f"{f} {t} {i} {j}\n" for f, t, i, j in inputs)

    def body(file, digest):
        text = source(cache / file, digest)
        start = text.index("static uint64_t\nvtballoon_mem_available(")
        return text[start : text.index("\n}", start) + 2]

    old = body(
        "pre.c", "6d7d5c84e5949054dbe720d034ee167b482acf3e732fa0ca33fbe96c51845c57"
    )
    new = body(
        "bsd.c", "a0f7bb73b1b490304de01c4f247ef6cc2c846b5f66639193807c054399058287"
    )
    with TemporaryDirectory(dir="/var/tmp") as tmp:
        invoke(
            [
                "rustc",
                "--edition",
                "2024",
                "-Dwarnings",
                HERE / "pages.rs",
                "-o",
                "rust",
            ],
            "",
            tmp,
        )
        rust = numbers(invoke(["./rust"], data, tmp))
        before, c4 = compile_c(old, "(NULL)", data, tmp)
        after, c5 = compile_c(new, "()", data, tmp)
        duplicate, more = compile_c(
            new.replace("available = 0;", "available = 0; (void)vm_free_count();"),
            "()",
            data,
            tmp,
        )
        _, equal = compile_c(
            new.replace("count > target", "count >= target"), "()", data, tmp
        )
        _, bad = compile_c(
            new.replace("vm_cnt.v_inactive_target", "vm_cnt.v_free_target"),
            "()",
            data,
            tmp,
        )
    assert before == after == [2, 2, 1] and duplicate == [2, 3, 1]
    assert equal == c5 and all(r == 2 for _, r in c4 + c5)
    assert [(a, n - 1) for a, n in more] == c5
    wrong = sum(x != y for x, y in zip(c5, bad, strict=True))
    assert wrong == 113
    call = bind((HERE / "pages.al").read_text(), "pages.al") if amoeba else None
    for args, (b4, _), (b5, _), pair in zip(inputs, c4, c5, rust, strict=True):
        f, t, i, j = args
        assert (b4, b5) == tuple(p * 4096 for p in pair), args
        if call:
            assert pair == tuple(
                call(v, 空闲=f, 空闲标=t, 非活跃=i, 非活跃标=j)
                for v in ("第四版", "第五版")
            ), args
    index = dict(zip(inputs, rust, strict=True))
    small = inputs[:256]
    delta = sum(index[x][0] != index[x][1] for x in small)
    swap = [sum(index[x][k] != index[x[2:] + x[:2]][k] for x in small) for k in (0, 1)]
    assert delta == 36 and swap == [72, 0]
    print(
        "C/Rust" + ("/Amoeba" if call else ""),
        "260 x 2; versions:",
        delta,
        "/256; swap:",
        swap,
        "wrong target:",
        wrong,
        "/260; repeated read: value 0 / count 260; >=: 0",
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--c", type=Path, help="directory with pre.c and bsd.c; also builds Rust"
    )
    cli.add_argument(
        "--rfc", type=Path, help="RFC 9110 txt; requires local Amoeba seed"
    )
    cli.add_argument(
        "--amoeba",
        action="store_true",
        help="also evaluate both .al arithmetic entries",
    )
    args = cli.parse_args()
    if not (args.c or args.rfc) or (args.amoeba and not args.c):
        cli.error("provide --c DIR [--amoeba] and/or --rfc FILE")
    if args.rfc:
        protocol(args.rfc)
    if args.c:
        arithmetic(args.c, args.amoeba)
