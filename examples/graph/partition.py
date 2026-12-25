"""固定初态、参数 1/2 的有限删步只分末次回复，不授予拆状态的许可。
完整确定表只比较一次单向定长消息树的内部位数，不计原始叶和根答复。
"""

import json
from hashlib import sha256
from itertools import product
from pathlib import Path

from amoeba_core import simulate
from amoeba_core.boundaries import boundaries
from amoeba_core.histories import separate
from amoeba_core.messages import factor, replay
from amoeba_session import capture

SOURCE = Path(__file__).resolve().parents[2] / 'docs/reports/12-structure-discovery/limits.al'
VALUES = (1, 2)
BUDGET = 4000
WRITE_ONLY = '''
class 纯共写() {
    计数 = 0
    甲(值) { this.计数 = 值 return 值 }
    乙(值) { this.计数 = 值 return 值 + 1 }
}
'''


def observe(snapshot, name, methods):
    entries = {}
    draft = []
    for size in (1, 2, 3):
        for sequence in product(methods, repeat=size):
            entry = f'观察{len(entries)}'
            entries[entry] = sequence
            params = ','.join(f'数{i}' for i in range(size))
            calls = []
            for i, method in enumerate(sequence):
                key = '量' if method == '推进' else '值'
                prefix = 'return ' if i == size - 1 else f'前{i}='
                calls.append(f'{prefix}物.{method}({key}=数{i})')
            draft.append(f'\n{entry}({params}){{物={name}() {" ".join(calls)}}}')
    info = snapshot.with_source(snapshot.read(snapshot.source) + ''.join(draft).encode()).analysis()
    if info.diagnostics:
        raise ValueError(info.diagnostics)
    replies = {}
    for entry, sequence in entries.items():
        for args in product(VALUES, repeat=len(sequence)):
            run = simulate(info, entry, args, ())
            if run.error or run.pending or run.events or run.unchecked or type(run.result) not in (int, bool):
                raise ValueError((entry, args, run))
            replies[tuple(zip(sequence, args, strict=True))] = run.result
    return replies


def histories(snapshot):
    snapshot = snapshot.with_source(snapshot.read(snapshot.source) + WRITE_ONLY.encode())
    result = {}
    for card in boundaries(snapshot.analysis())['classes']:
        name = card['name']
        reads = {m['name']: m['reads'] for m in card['methods']}
        writes = {m['name']: m['writes'] for m in card['methods']}
        writers = {}
        for method, fields in writes.items():
            for field in fields:
                writers.setdefault(field, []).append(method)
        shared = {field: names for field, names in writers.items() if len(names) > 1}
        commands = tuple(product(writes, VALUES))
        replies = observe(snapshot, name, writes)
        depths = {}
        for depth in ((2, 3) if name == '延后' else (3,)):
            rows = {word: reply for word, reply in replies.items() if len(word) <= depth}
            report = separate(commands, depth, rows, observable=True, deletable=True, budget=BUDGET)
            depths[str(depth)] = dict(report, rows=len(rows))
        result[name] = {'depths': depths, 'reads': reads, 'writes': writes, 'shared_writers': shared,
                        'state_risk': '共写，须保留所有权风险' if shared else '未判定所有权'}
        if name == '延后':
            missing = replies.copy()
            missing.popitem()
            result['limits'] = {
                'missing': separate(commands, 3, missing, observable=True, deletable=True, budget=BUDGET),
                'denied': separate(commands, 3, replies, observable=False, deletable=True, budget=BUDGET),
                'no_delete': separate(commands, 3, replies, observable=True, deletable=False, budget=BUDGET),
                'budget': separate(commands, 3, replies, observable=True, deletable=True, budget=1),
            }
    return result


def summary(domains, table):
    report = factor(domains, table, observable=True, budget=BUDGET)
    if report['status'] != 'complete':
        raise ValueError(report['gaps'])
    nodes = report['nodes']

    def trees(i):
        if not nodes[i]['choices']:
            yield []
            return
        cuts = [] if i == len(nodes) - 1 else [report['cuts'][i]]
        for choice in nodes[i]['choices']:
            for left, right in product(trees(choice['left']), trees(choice['right'])):
                yield cuts + left + right

    optimal = list(trees(len(nodes) - 1))
    replayed = 0
    for rank in range(report['count']):
        for inputs, expected in table.items():
            actual = replay(report, inputs, rank)
            if actual != expected or type(actual) is not type(expected):
                raise ValueError((rank, inputs, expected, actual))
            replayed += 1
    result = {'bits': report['bits'], 'count': report['count'], 'replayed': replayed}
    if len(domains) == 2:
        sender = report['cuts'][0]
        result.update(labels=sender['labels'], label_bits=sender['bits'])
    else:
        result['trees'] = optimal
    return result


def messages():
    # 固定当前核 1，列只有一种；叶子不计价，另数整行不同的标记。
    queues = {}
    ids = (0, 1, None)
    cpu = tuple(1 if i is None else i for i in ids)
    zero = tuple(0 if i is None else i for i in ids)
    for user, rows in {'当前核': cpu, '默认零': zero, '联合': tuple(zip(cpu, zero, strict=True))}.items():
        table = {(i, 1): row for i, row in enumerate(rows)}  # 0、1、无标识
        queues[user] = dict(summary(((0, 1, 2), (1,)), table), rows=rows)

    domains = ((0, 1, 2),) * 4
    tables = {user: {} for user in ('F', 'G', '联合', 'F加审计')}
    for inputs in product(*domains):
        a, b, c, d = inputs
        f = max(0, a - b) + max(0, c - d)
        g = max(0, a - c) + max(0, b - d)
        tables['F'][inputs] = f
        tables['G'][inputs] = g
        tables['联合'][inputs] = (f, g)
        tables['F加审计'][inputs] = (f, a + c)
    table = tables['F']
    missing = table.copy()
    missing.popitem()
    limits = {
        'missing': factor(domains, missing, observable=True, budget=BUDGET),
        'denied': factor(domains, table, observable=False, budget=BUDGET),
        'budget': factor(domains, table, observable=True, budget=1),
    }
    return {'queues': queues, 'four': {user: summary(domains, t) for user, t in tables.items()},
            'limits': {k: {'status': v['status'], 'gaps': v['gaps']} for k, v in limits.items()}}


if __name__ == '__main__':
    snapshot = capture(SOURCE)
    print(json.dumps({'scope': __doc__, 'sha256': sha256(snapshot.read(snapshot.source)).hexdigest(),
                      'histories': histories(snapshot), 'messages': messages()}, ensure_ascii=False))
