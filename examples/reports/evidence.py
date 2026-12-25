"""Check a finite payment model, not a real payment service."""

from hashlib import sha256
from pathlib import Path

from amoeba_core import analyze, inquire
from amoeba_frontend import parse
from amoeba_sdk import Environment


SEND = '只观察本次付款，每次发送调用对应一次发送'
CHARGE = '仅这些发送可能扣款；成功扣一次，拒绝不扣，超时可能扣零次或一次'


def payment(responses):
    path = Path(__file__).with_name('payment.al')
    source = path.read_bytes()
    program, errors = parse(source.decode(), path.name)
    if errors:
        raise ValueError(errors)
    env = Environment(sha256(source).hexdigest(), frozenset({'发送'}), frozenset({'超时'}))
    return inquire(analyze(program, env), '付款', args=(42,), responses=responses,
                   assumptions=(SEND, CHARGE))


def conclusions(q):
    if q.status != 'known':
        return {'status': q.status, 'gap': q.gap, 'next_step': q.next_step}
    if SEND not in q.assumptions:
        return {'status': 'pending', 'gap': SEND, 'next_step': '先核对发送边界'}
    events = q.simulation.events
    if not all(e.name == '发送' and e.args == q.args for e in events):
        return {'status': 'pending', 'gap': '存在其他操作或订单', 'next_step': '逐项核对请求'}

    n = len(events)
    sent, capped = n >= 1, n <= 4
    report = dict(subgoals={'已首次发送': sent, '最多四次': capped},
                  sends=n, within_range=sent and capped,
                  rule='同一订单、同一正常返回轨迹：首次已发送且最多四次 ⇔ 1 ≤ 发送次数 ≤ 4',
                  question='本次付款是否至多扣一次？')
    if CHARGE not in q.assumptions:
        return dict(report, status='pending', gap=CHARGE, next_step='取得响应与扣款的约定')
    # Both extremes have the same observed responses. Neither is a ledger observation.
    least = sum(e.response == 'S' for e in events)
    most = least + sum(e.response == 'T' for e in events)
    report['charge_bounds'] = (least, most)
    if least <= 1 < most:
        return dict(report, status='pending', gap='发送事件缺少扣款记录，发送次数不能推出扣款次数',
                    next_step='按订单核对超时请求的入账事件或取得去重契约')
    return dict(report, status='conditional', at_most_once=most <= 1,
                basis='按每次响应允许的扣款次数求和，区间内所有取值对目标给出同一答案',
                next_step='核实响应与扣款的约定是否成立')


if __name__ == '__main__':
    for inputs in ('TS', 'S'):
        q = payment(inputs)
        print(q.question, q.version, q.location)
        print('假设：', *q.assumptions)
        for key, value in conclusions(q).items():
            print(f'{key}: {value}')
