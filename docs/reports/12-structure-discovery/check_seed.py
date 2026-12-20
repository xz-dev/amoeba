"""Acceptance examples are here, not in the candidate enumerator. Run with the local seed."""

from itertools import product
from pathlib import Path

from discover import bind, discover, observe, report
from histories import measure
from review import recheck, review

if not __debug__:
    raise SystemExit("run without -O")
HERE = Path(__file__).resolve().parent


def value(info, root, args):
    (kind, v), events, remaining = observe(info, root, args, "")
    assert kind == "int" and not events and not remaining
    return v


def holdout():
    folder = HERE / "holdout"
    text = (folder / "blind.al").read_text()
    first = discover(text)
    assert (
        "\n".join(report(first))
        == (folder / "first.txt").read_text().split("\n", 1)[1].rstrip()
    )
    pairs = {
        (a.root, b.root)
        for a, b, *_ in first["matches"]
        if a.root == a.program_name and b.root == b.program_name
    }
    assert pairs == {("Pick", "Dispatch")}
    assert first["splits"]["YardLog"]["parts"] == [
        ["CheckIn", "PlanVisit"],
        ["PlanUnload", "Unload"],
    ]
    assert len(first["splits"]["Bin"]["parts"]) == 1
    obs = {name: (n, v) for name, n, v in measure(text)}
    assert obs["YardLog"][0] == 584 and len(obs["YardLog"][1][0]) == 2
    assert obs["Bin"][0] == 84 and len(obs["Bin"][1][0]) == 1
    info = bind(text)
    mismatches = 0
    for d, s, r in product(range(9), repeat=3):
        picked, sent, released = [
            value(info, name, (d, s, r)) for name in ("Pick", "Dispatch", "Release")
        ]
        assert picked == sent == min(max(0, d - s), r)
        assert (picked != released) == (d > s + r and r > 0)
        mismatches += picked != released
    print("sealed first pass reproduced; 729 rows; third policy differs on", mismatches)


def workshop():
    text = (HERE / "workshop.al").read_text()
    r = discover(text)
    assert ["x + y + y", "拼接(v=y,w=x)"] in [list(t[1:3]) for t in r["trials"]]
    assert ("打包", ("合计", "打包", "收尾"), False) in r["chains"]
    shared = discover(text + "\n独立使用(值) { return 收尾(数=值) }")
    assert all("收尾" not in area for _, area, _ in shared["chains"])
    assert any(b.root == "看似相同" for _, b, _ in r["veto"])
    assert any(b.root == "会记一笔" for _, b, _ in r["veto"])
    assert isinstance(r["splits"]["外表"], str)
    assert len(r["splits"]["双表"]["parts"]) == 2
    assert len(r["splits"]["联表"]["parts"]) == 1
    # Verify the enclosing functions, not only the standalone expression.
    draft = text.replace("x + y + y", "拼接(v=y,w=x)", 1)
    old, new = bind(text), bind(draft)
    for args in product(range(7), repeat=3):
        a, b = (value(old, k, args) for k in ("原来", "另一侧"))
        assert (value(new, "原来", args), value(new, "另一侧", args)) == (
            a,
            b,
        ) and a + 1 == b
    card = review(text)
    assert "+另一侧 → 转交，−另一侧 → 拼接" in card and "无已知收益" in card
    # Only the operator of 倍 can change its rule. The caller of 原来 insists on the old rule.
    change = lambda t: bind(t.replace("return u + u", "return u + u + 1"))
    isolated, shared_edit = change(text), change(draft)
    affected = 0
    for args in product(range(7), repeat=3):
        assert value(isolated, "另一侧", args) == value(shared_edit, "另一侧", args)
        assert value(isolated, "原来", args) == value(old, "原来", args)
        affected += value(isolated, "原来", args) != value(shared_edit, "原来", args)
    assert affected == 343
    assert "撤回" in recheck(isolated, shared_edit, ("原来", "拼接"))
    # Rename the two roles and reorder the parameter declaration, but keep the actual key bindings.
    renamed = (
        text.replace("拼接(v,w)", "朔(w,v)")
        .replace("拼接(", "朔(")
        .replace("原来", "暮")
    )
    rr = discover(renamed)
    assert any(t[2] == "朔(w=x,v=y)" and t[3] == "暮" for t in rr["trials"])
    print(
        "independent edit: shared draft changes the protected entry in",
        affected,
        "/343 rows",
    )
    print(
        "local substitution: 343 x 2 root checks; second caller, event, threshold, key order and renaming checked"
    )


def counterexamples():
    text = (HERE / "limits.al").read_text()
    r = discover(text)
    assert any(a.root == "保留" and b.root == "特殊" for a, b, *_ in r["matches"])
    assert not any(
        a.root == "先选" and b.root == "固定取前" for a, b, *_ in r["matches"]
    )
    card = review(text)
    assert "撤回同答" in card and "(6,)" in card
    two, three = [{name: v for name, _, v in measure(text, d)} for d in (2, 3)]
    assert len(two["延后"][0]) == 2 and len(three["延后"][0]) == 1
    assert len(three["共用计数"][0]) == 2 and len(three["消费计数"][0]) == 1
    assert "回复可分，不能据此拆状态" in card
    # This defect survives both passes: the missing value is computed, not a literal neighbour.
    trap = "原(x) { return x }\n伪(x) { if x > 4 + 1 { if 4 + 3 > x { return 0 } } return x }"
    assert "对照入口" in review(trap)
    info = bind(trap)
    assert value(info, "原", (6,)) == 6 and value(info, "伪", (6,)) == 0
    local = (HERE / "caller.al").read_text()
    assert len(discover(local)["trials"]) == 2
    first, second = [s for s in review(local).splitlines() if "副本试改" in s]
    assert "`本:2" in first and "撤回：`上游`" in first and "(3,)" in first
    assert "`上游:13" in second and "撤回：`上游`" in second and "(6,)" in second
    try:
        discover("\n".join(f"题{i}(x) {{ return x }}" for i in range(49)))
    except ValueError as exc:
        assert "budget" in str(exc)
    else:
        raise AssertionError("ignored definition budget")
    unknown = discover("未完(x) { omit }\n可用(x) { return x }")
    assert unknown["gaps"] and not unknown["matches"]
    print(
        "two-pass false agreement retained as a negative result; hidden value 6; holes unresolved"
    )


if __name__ == "__main__":
    holdout()
    workshop()
    counterexamples()
