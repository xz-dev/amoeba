"""Minimum one-way messages for a declared finite product, not a permission check."""

from itertools import combinations, product
from math import prod


def _validate_table(domains, table):
    allowed = [set(axis) for axis in domains]
    unknown = False
    for key, value in table.items():
        if (type(key) is not tuple or len(key) != len(domains)
                or any(type(x) is not int or x not in axis for x, axis in zip(key, allowed))):
            raise ValueError('invalid input row')
        if value is None:
            unknown = True
        elif type(value) not in (int, bool) and not (
            type(value) is tuple and value and all(type(x) in (int, bool) for x in value)
        ):
            raise ValueError('invalid answer')
    return unknown


def _codes(inputs, outputs, axes):
    # Product order visits the same ordered external contexts for each projection.
    rows = {}
    projections = []
    for key, output in zip(inputs, outputs):
        projection = tuple(key[i] for i in axes)
        projections.append(projection)
        rows.setdefault(projection, []).append(output)
    labels = {}
    codes = {key: labels.setdefault(tuple(row), len(labels)) for key, row in rows.items()}
    cut = {'axes': list(axes), 'labels': len(labels), 'bits': (len(labels) - 1).bit_length(),
           'codes': list(codes.values())}
    return cut, [codes[key] for key in projections]


def _splits(axes):
    # Anchor the first axis on the left to exclude mirror images.
    for size in range(len(axes) - 1):
        for extra in combinations(axes[1:], size):
            left = axes[:1] + extra
            yield left, tuple(i for i in axes if i not in left)


def factor(domains: tuple[tuple[int, ...], ...], table: dict, *, observable: bool,
           budget: int) -> dict:
    """Reserve one full product pass for validation, each cut and each candidate split."""
    if type(budget) is not int or budget < 0:
        raise ValueError('expected nonnegative integer budget')
    report = {
        'status': 'pending', 'gaps': [], 'spent': 0, 'budget': budget,
        'unit': 'one product row per validation, proper cut and candidate split',
        'assumptions': ['complete deterministic finite product for the stated consumers',
                        'unordered binary tree, each input used once, no side channels',
                        'one fixed-width one-way message per non-root internal node',
                        'not access rights, runtime cost or general program equivalence'],
    }
    if observable is not True:
        report['gaps'].append('unobservable')
        return report
    if type(domains) is not tuple or not 2 <= len(domains) <= 8 or type(table) is not dict:
        raise ValueError('expected 2..8 domains and a plain dict')
    for axis in domains:
        if (type(axis) is not tuple or not axis or any(type(x) is not int for x in axis)
                or len(set(axis)) != len(axis)):
            raise ValueError('expected distinct integer labels per axis')

    n = len(domains)
    rows = prod(map(len, domains))
    # Assign each axis left, right or outside; exclude empty sides and mirrors.
    splits = (3**n - 2 * 2**n + 1) // 2
    required = rows * (1 + (2**n - 2) + splits)
    if budget < required:
        report['gaps'].append('budget')
        return report
    report['spent'] = rows
    if _validate_table(domains, table):
        report['gaps'].append('unknown')
    if len(table) != rows:
        report['gaps'].append('missing')
    if report['gaps']:
        return report

    inputs = list(product(*domains))
    answers = []
    ids = {}
    outputs = []
    for key in inputs:
        value = table[key]
        # Python equality alone merges True and 1, even inside tuples.
        items = value if type(value) is tuple else (value,)
        signature = type(value), tuple((type(x), x) for x in items)
        if signature not in ids:
            ids[signature] = len(answers)
            answers.append(list(value) if type(value) is tuple else value)
        outputs.append(ids[signature])

    root = tuple(range(n))
    cuts, nodes = [], []
    index, columns = {}, []
    for size in range(1, n + 1):
        for axes in combinations(root, size):
            width, column = 0, outputs
            if axes != root:
                cut, column = _codes(inputs, outputs, axes)
                cuts.append(cut)
                if size > 1:
                    width = cut['bits']
            options = []
            for left, right in _splits(axes):
                a, b = index[left], index[right]
                options.append((nodes[a]['bits'] + nodes[b]['bits'], a, b))
            best = min((cost for cost, _, _ in options), default=0)
            choices = []
            count = int(size == 1)
            for cost, a, b in options:
                if cost != best:
                    continue
                transitions = [[None] * cuts[b]['labels'] for _ in range(cuts[a]['labels'])]
                for x, y, out in zip(columns[a], columns[b], column):
                    if transitions[x][y] not in (None, out):
                        raise ValueError('inconsistent message transition')
                    transitions[x][y] = out
                ways = nodes[a]['count'] * nodes[b]['count']
                count += ways
                choices.append({'left': a, 'right': b, 'count': ways, 'transitions': transitions})
            index[axes] = len(nodes)
            columns.append(column)
            nodes.append({'bits': width + best, 'count': count, 'choices': choices})

    report.update(status='complete', spent=required, bits=nodes[-1]['bits'],
                  count=nodes[-1]['count'], domains=list(map(list, domains)), cuts=cuts,
                  nodes=nodes, answers=answers,
                  replay='replay(report, inputs, rank=0); nodes align with cuts then root; '
                         'codes follow projected domain product order; transitions[left][right] '
                         'give parent code or root answer index; right rank varies fastest')
    return report


def replay(report: dict, inputs: tuple[int, ...], rank: int = 0) -> int | bool | tuple:
    """Evaluate one zero-based optimal tree from the report, including after JSON roundtrip."""
    if report['status'] != 'complete' or type(rank) is not int or not 0 <= rank < report['count']:
        raise ValueError('expected complete report and valid tree rank')
    domains, nodes = report['domains'], report['nodes']
    if (type(inputs) is not tuple or len(inputs) != len(domains)
            or any(type(x) is not int for x in inputs)):
        raise ValueError('invalid inputs')

    def visit(i, ordinal):
        if i < len(domains):
            return report['cuts'][i]['codes'][domains[i].index(inputs[i])]
        for choice in nodes[i]['choices']:
            if ordinal < choice['count']:
                a, b = choice['left'], choice['right']
                left, right = divmod(ordinal, nodes[b]['count'])
                return choice['transitions'][visit(a, left)][visit(b, right)]
            ordinal -= choice['count']
        raise ValueError('invalid tree count')

    answer = report['answers'][visit(len(nodes) - 1, rank)]
    return tuple(answer) if isinstance(answer, list) else answer
