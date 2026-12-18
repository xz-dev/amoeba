"""Reproduce the call-site examples. No network or writes; --amoeba needs the seed packages."""
from pathlib import Path
import sys

if not __debug__:
    raise SystemExit('Run with assertions enabled')


# A reader sees the two values, but not which declaration the positional call uses.
orders = [('month', 'retries'), ('retries', 'month')]
positions = [labels.index('retries') for labels in orders]
assert positions == [1, 0]


def interval(*, start, end):
    return start, end


# Rearranging expressions can change which parameter receives the first response.
stream = iter((7, 9))
assert interval(end=next(stream), start=next(stream)) == (9, 7)
stream = iter((7, 9))
assert interval(start=next(stream), end=next(stream)) == (7, 9)
print('positional budget indices:', positions, '; named evaluation order checked')


# Independent expectation for both calls: query month 6. Values alone cannot check it.
expected = [('月份', 6), ('月份', 6)]
wrong_key = [('天数', 6), ('天数', 6)]
wrong_value = [('月份', 6), ('月份', 12)]
assert [x for _, x in expected] == [x for _, x in wrong_key]
assert expected != wrong_key and expected != wrong_value


def check_seed():
    root = Path(__file__).resolve().parents[3]
    sys.path[:0] = [str(root / 'packages' / part)
                    for part in ('sdk', 'frontend', 'core', 'python', 'lean', 'mermaid')]
    from amoeba_core import analyze, simulate
    from amoeba_frontend import parse
    from amoeba_sdk import Environment
    from amoeba_python import generate as python
    from amoeba_lean import generate as lean
    from amoeba_mermaid import generate as mermaid

    source = (root / 'examples/retry/cases/orders.al').read_text(encoding='utf-8')
    call = '客户端.查询(月份=月份)'
    assert source.count(call) == 2, 'Recheck the two call sites against the new source'
    prefix, _, suffix = source.rpartition(call)
    variants = [source, source.replace(call, '客户端.查询(天数=月份)'),
                prefix + '客户端.查询(月份=12)' + suffix]
    texts = []
    for i, (text, wanted) in enumerate(zip(variants, (expected, wrong_key, wrong_value), strict=True)):
        program, errors = parse(text, 'orders.al')
        env = Environment(f'variant-{i}', frozenset({'客户端.查询'}), frozenset({'超时'}))
        analysis = analyze(program, env)
        assert not errors and not analysis.diagnostics, (errors, analysis.diagnostics)
        run = simulate(analysis, '本月订单', [6], ['T', 'S', 'D'])
        assert run.error is None and (run.result, run.remaining) == ('S', ('D',))
        assert [e.response for e in run.events] == ['T', 'S']
        keys = {site.call.span: site.call.keys for site in analysis.calls}
        observed = []
        for event in run.events:
            assert event.name == '客户端.查询' and len(keys[event.span]) == len(event.args) == 1
            observed.append((keys[event.span][0].name, event.args[0]))
        assert observed == wanted
        print('variant', i, observed, 'matches independent contract:', observed == expected)
        if i < 2:
            texts.append([generate(analysis, '本月订单').text for generate in (python, lean, mermaid)])
    # Report this version's projection; more precise backends need not reproduce past losses.
    print('same text after both key changes (Python, Lean, Mermaid):',
          [a == b for a, b in zip(*texts, strict=True)])


if '--amoeba' in sys.argv:
    check_seed()
