"""Compare two observation boundaries for the finite retry experiment (§2.5)."""

from dataclasses import replace
from hashlib import sha256
from pathlib import Path

from amoeba_core import analyze, inquire
from amoeba_frontend import parse
from amoeba_sdk import Environment, Program


HERE = Path(__file__).parent
BUDGETS = range(4)
RETURNS = ('每次调用都返回，只有超时才重试',)
SENDS = RETURNS + ('每次调用重置内层预算；只有发送操作越过观察边界',)


def model(client=None):
    """The outer contract has no dependency on the implementation of the client."""
    source = (HERE / 'outer.al').read_bytes()
    outer, errors = parse(source.decode(), 'outer.al')
    if errors or outer.imports:
        raise ValueError(errors or outer.imports)
    program = outer
    if client is not None:
        full, errors = parse(client, 'layers.al')
        if errors:
            raise ValueError(errors)
        link, = full.imports
        if link.path != './outer.al':
            raise ValueError(link.path)
        program = Program(full.functions + outer.functions, (replace(link, target='outer.al'),),
                          'layers.al', full.effects + outer.effects)
        source += b'\0' + client.encode()
    return analyze(program, Environment(sha256(source).hexdigest(), fields=frozenset({'超时'})))


def observed(q, operation):
    if q.status != 'known':
        raise ValueError((q.question, q.status, q.gap, q.next_step))
    for event in q.simulation.events:
        if (event.name, tuple(k.name for k in event.keys), event.args) != (operation, ('月份',), (6,)):
            raise ValueError(('观察边界或请求已变', event.span))
    return q.simulation


def maximum(analysis):
    """The timeout witness reaches both bounds under the stated retry assumptions."""
    hidden = analysis.program.root is None
    entry = '只看外层' if hidden else '报表'
    q = inquire(analysis, entry, args=(6, 3), responses='T' * 16,
                assumptions=RETURNS if hidden else SENDS)
    if q.status != 'known':
        return dict(evidence=q, status=q.status, gap=q.gap, next_step=q.next_step)
    run = observed(q, '客户端查询' if hidden else '发送')
    if hidden:
        return dict(evidence=q, calls=len(run.events), sends=None, status='pending',
                    gap='客户端每次发送上限未知', next_step='取得客户端契约或展开到发送边界')
    return dict(evidence=q, calls=run.result['调用次数'], sends=len(run.events), status='conditional')


def choices(analysis):
    """Enumerate only budgets 0..3. Larger outer budgets exceed four even at c=0."""
    def probe(r, c, stream):
        q = inquire(analysis, '两层', args=(6, r, c), responses=stream, assumptions=SENDS)
        return observed(q, '发送')

    allowed = {}
    compatible = set()
    for c in BUDGETS:
        allowed[c] = set()
        for r in BUDGETS:
            timeouts = probe(r, c, 'T' * 16)
            recovery = probe(r, c, 'TS')
            if len(timeouts.events) <= 4 and recovery.result['结果'] == 'S':
                allowed[c].add(r)
            if r == 3 and recovery.result == {'结果': 'S', '调用次数': 1}:
                compatible.add(c)
    return allowed, compatible


def common(allowed, models):
    if not models:
        raise ValueError('观察与候选配置矛盾')
    return set.intersection(*(allowed[c] for c in models))


if __name__ == '__main__':
    client = (HERE / 'layers.al').read_text()
    outer = maximum(model())
    full = model(client)
    start = maximum(full)
    if client.count('内层预算=3') != 1:
        raise ValueError('请重新定位报表的内层预算')
    changed = model(client.replace('内层预算=3', '内层预算=1'))
    print('只看外层：客户端调用', outer['calls'], '次；发送上界未决：', outer['gap'])
    print('展开客户端：', start['calls'], '次调用，', start['sends'], '次模拟发送')
    print('只改内层预算后，外层依据：', outer['evidence'].against(model()).status,
          '原发送依据：', start['evidence'].against(changed).status)
    print('新版本冷算：', maximum(changed)['sends'], '次模拟发送')
    allowed, models = choices(full)
    print('内层预算 → 可用的业务预算：', allowed)
    print('发送端先超时后成功，观察到一次客户端调用：', models, '共同预算：', common(allowed, models))
    shifted = {c - 1 for c in models}
    print('内层各减一且不重测：', shifted, '共同预算：', common(allowed, shifted) or '无')
