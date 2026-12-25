"""Recheck the two consumers of the finite order response protocol (§8.3.1)."""

from itertools import permutations, product
from pathlib import Path

from amoeba_core import simulate
from amoeba_recheck import check_consumer
from amoeba_session import capture


EVENTS = ('timeout', 'success', 'denied')
CODES = 'TSD'
# Received T, S, D in that order. These are decoder implementations, not the oracle.
DECODERS = {'TSD': 'TSD', 'TDS': 'TDS', 'STD': 'STD', 'SDT': 'DTS', 'DTS': 'SDT', 'DST': 'DST'}
RETRY = dict(zip(EVENTS, (True, False, False)))
RELEASE = dict(zip(EVENTS, (False, True, False)))


def released(code):
    # Additional downstream observer, not part of the order source.
    return code == 'S'


def check_routes(runs, routes, *, complete, decoder=None):
    retry, release = {}, {}
    for code in CODES:
        received = decoder.get(code) if decoder is not None else code
        run = runs.get((received,) * 4)
        if run is None:
            continue
        # With budget left, a second call observes the loop's actual decision.
        consumed, _, result = run
        retry[code] = len(consumed) > 1
        release[code] = released(result)
    return {'retry': check_consumer(RETRY, routes, retry, complete=complete),
            'release': check_consumer(RELEASE, routes, release, complete=complete)}


def traces():
    source = Path(__file__).parent / 'cases/orders.al'
    snapshot = capture(source, externals=['客户端.查询'], timeout_field='超时')
    analysis = snapshot.analysis('本月订单')
    results = {}
    for wire in product(CODES, repeat=4):
        run = simulate(analysis, '本月订单', [6], wire)
        if run.error or run.pending or not run.events:
            continue
        for event in run.events:
            if (event.name, [k.name for k in event.keys], event.args) != ('客户端.查询', ['月份'], (6,)):
                raise ValueError(('请求或实参已变', event.span))
        results[wire] = (tuple(e.response for e in run.events), run.remaining, run.result)
    return results


def expected(stream, codes):
    # Stop at the first business outcome other than timeout, or after four attempts.
    n = next((i for i, event in enumerate(stream, 1) if event != 'timeout'), 4)
    wire = tuple(codes[event] for event in stream)
    return wire[:n], wire[n:], wire[n - 1]


def experiment(runs, decoders=DECODERS):
    old = dict(zip(EVENTS, CODES))
    for permutation in permutations(CODES):
        name = ''.join(permutation)
        encode = dict(zip(EVENTS, permutation))
        decode = dict(zip(CODES, decoders.get(name, ())))
        rows = {}
        counts = dict(trace=0, calls=0, release=0, decoded=0)
        for stream in product(EVENTS, repeat=4):
            wire = tuple(encode[event] for event in stream)
            received = runs.get(wire)
            wanted = expected(stream, encode)
            allow = stream[len(wanted[0]) - 1] == 'success'
            decision = None if received is None else released(received[2])
            if received is not None:
                counts['trace'] += received == wanted
                counts['calls'] += len(received[0]) == len(wanted[0])
                counts['release'] += decision == allow
            restored = runs.get(tuple(decode.get(c) for c in wire))
            normalized = expected(stream, old)
            if restored is not None:
                counts['decoded'] += restored == normalized and released(restored[2]) == allow
            rows[stream] = dict(wire=wire, expected=wanted, actual=received, allow=allow,
                                released=decision, restored=restored, normalized=normalized)
        routes = {name: encode}
        yield name, dict(counts=counts, rows=rows, raw=check_routes(runs, routes, complete=True),
                         boundary=check_routes(runs, routes, complete=True, decoder=decode))


def describe(trace):
    used, rest, result = trace
    return f"消耗 {''.join(used)}、剩余 {''.join(rest) or '空'}、返回 {result}"


def report(runs, decoders=DECODERS):
    yield '超时/成功/拒绝的新码 | 轨迹对应 | 次数相同 | 旧放行同答 | 先解码再查（各 81 串）'
    for name, result in experiment(runs, decoders):
        yield ' | '.join([name, *map(str, result['counts'].values())])
        for label, actual, expected_key in [('原码', 'actual', 'expected'), ('解码后', 'restored', 'normalized')]:
            gaps = []
            first = None
            for row in result['rows'].values():
                wire = ''.join(row['wire'])
                if row[actual] is None:
                    gaps.append(wire)
                elif first is None and row[actual] != row[expected_key]:
                    first = f"{wire} 应{describe(row[expected_key])}；实际{describe(row[actual])}"
            if first:
                yield f'  {label}轨迹反例：{first}'
            if gaps:
                yield f'  {label}未决 {len(gaps)} 串，首个输入 {gaps[0]}'
    routes = {'原路': dict(zip(EVENTS, 'TSD')), '经新版再返回': dict(zip(EVENTS, 'TDS'))}
    checks = check_routes(runs, routes, complete=True)
    labels = {'supported': '同答', 'counterexample': '有反例', 'pending': '未决'}
    yield '单码探针（尚有预算，不代表整串）：' + '，'.join(
        label + labels[checks[key]['status']] for key, label in [('retry', '重试'), ('release', '放行')])
    for conflict in checks['release']['failures']:
        if conflict['reason'] == 'route_conflict':
            left, right = conflict['left'], conflict['right']
            yield (f"放行冲突：同一个 {conflict['code']}，{left['route']} 表示 {left['event']}，"
                   f"{right['route']} 表示 {right['event']}。")
            break


if __name__ == '__main__':
    for line in report(traces()):
        print(line)
