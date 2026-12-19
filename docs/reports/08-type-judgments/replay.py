"""Check the four exits in the report. --amoeba also checks a local implementation."""
import sys
from pathlib import Path

if not __debug__:
    raise SystemExit('Run with assertions enabled')

# S = normal, T = timeout. A timeout in close supersedes the pending return.
CASES = {'SS': 0, 'TS': 1, 'ST': 2, 'TT': 2}


def source(stream, events):
    def call(name):
        response = stream[len(events)]
        events.append((name, response))
        if response == 'T':
            raise TimeoutError(name)

    try:
        try:
            call('读取')
            return 0
        except TimeoutError:
            return 1
        finally:
            call('关闭')
    except TimeoutError:
        return 2


EXPLICIT = '''
effect 读取()
effect 关闭()
处理() {
    结果 = 读取()
    出口 = 0
    if 结果.超时 { 出口 = 1 }
    收尾 = 关闭()
    if 收尾.超时 { return 2 }
    return 出口
}
'''


def run_seed():
    root = Path(__file__).resolve().parents[3]
    sys.path[:0] = [str(root / 'packages' / p) for p in ('sdk', 'frontend', 'core')]
    from amoeba_core import analyze, check_positive, simulate
    from amoeba_frontend import parse
    from amoeba_sdk import Environment

    def checked(text, fields=()):
        tree, errors = parse(text, 'in-memory.al')
        assert not errors, errors
        info = analyze(tree, Environment('report-08', fields=frozenset(fields)))
        assert not info.diagnostics, info.diagnostics
        return info

    for text, expected in [(EXPLICIT, []), (EXPLICIT.replace('出口 = 1', 'return 1'), ['TS', 'TT'])]:
        info = checked(text, ('超时',))
        mismatches = []
        for stream in CASES:
            events = []
            result = source(stream, events)
            run = simulate(info, '处理', [], list(stream))
            assert run.error is None and run.pending is None, run
            observed = run.result, [(e.name, e.response) for e in run.events], run.remaining
            if observed != (result, events, ()):
                mismatches.append(stream)
                assert observed == (1, [('读取', 'T')], (stream[1],)), observed
        assert mismatches == expected, mismatches
        print('mismatches:', mismatches)

    examples = root / 'examples' / 'reports'
    info = checked((examples / 'positive.al').read_text(encoding='utf-8'))
    assert check_positive(info, 'f').status == 'pending'
    q = check_positive(info, 'f', total_nonnegative=info.definition('g'))
    assert (q.status, q.lower_bound) == ('conditional', 1)
    info = checked((examples / 'effects.al').read_text(encoding='utf-8'))
    run = simulate(info, '月报', [3], ['S', 'D'])
    assert not run.error and run.pending and run.pending.function == '汇总'
    assert [(e.name, e.response) for e in run.events] == [('查询订单', 'S')]
    assert run.remaining == ('D',)
    print('positive: pending, conditional >= 1; effects: one request, pending 汇总, D unused')

    month = checked('是否为月份(n) { return n ≥ 1 ∧ 12 ≥ n }')
    answers = [simulate(month, '是否为月份', [n], []).result for n in (0, 1, 6, 12, 13)]
    assert answers == [False, True, True, True, False]
    shared = checked('读() { a={金额=99} b=a b.金额=false return a.金额 }')
    assert simulate(shared, '读', [], []).result is False
    rebound = checked('读() { readonly a={金额=99} a={金额=7} return a.金额 }')
    assert simulate(rebound, '读', [], []).result == 7
    partial = checked('f(x) { if x { return 1 } }')
    error = simulate(partial, 'f', [False], []).error
    assert error and error.code == 'missing_return'
    print('range, alias write, rebinding and fall-through checked')

    # Report current syntax rather than requiring later versions to reject annotations.
    for text in ('g(x) { omit }', 'g(x) { sorry }', 'g(x): 自然数 { omit }',
                 '免运费(金额: 自然数): 布尔 { return 金额 ≥ 100 }',
                 '订单 = { 金额: 自然数, 会员: 布尔 }', 'f(x) { try { return x } }'):
        _, errors = parse(text, 'probe.al')
        print(text, [e.code for e in errors] or 'parsed')


if __name__ == '__main__':
    for stream, expected in CASES.items():
        events = []
        assert source(stream, events) == expected
        assert events == [('读取', stream[0]), ('关闭', stream[1])]
    print('Python exits:', CASES)
    if '--amoeba' in sys.argv:
        run_seed()
