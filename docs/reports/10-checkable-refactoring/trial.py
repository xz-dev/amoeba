"""Submit a separate .al proposal to four fixed, finite, effect-free entry contracts."""
import argparse
from itertools import product
from pathlib import Path
import sys

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here.parents[2] / 'packages' / p) for p in ('sdk', 'core', 'frontend')]
from amoeba_core import analyze, simulate
from amoeba_frontend import parse
from amoeba_sdk import Environment, Unsupported
from method import Unknown, token

sizes = (1, 2, 3, 4, 8, 9, 32, 33)
questions = {
    '双账': list(product(range(4), repeat=2)),
    '拆开的核准': list(product(range(6), repeat=3)),
    '可用页': list(product(range(4), repeat=4)),
    'OpenBSD选队': list(product(sizes, sizes, (1, 3, 4, 5, 6, 10, 11, 35))),
}


def bind(text, name):
    tree, errors = parse(text, name)
    if errors:
        issue = errors[0]
        raise Unknown(f'{name}:{issue.span.start} {issue.code}')
    if tree.imports or tree.requirements:
        raise Unknown('imports or extra requirements')
    info = analyze(tree, Environment('trial', frozenset({'审计.记'}), frozenset({'超时'})))
    if info.diagnostics or info.holes:
        issue = (info.diagnostics or info.holes)[0]
        raise Unknown(f'{name}:{issue.span.start} {issue.code}')
    return info


def run(info, name, args):
    r = simulate(info, name, args, ['T'], max_steps=2000)
    if r.error or r.pending or r.unchecked:
        issue = r.error or r.pending
        raise Unknown((name, args, issue.code if issue else 'unchecked requirements'))
    value = tuple(r.result) if isinstance(r.result, list) else r.result
    events = tuple((e.name, tuple(k.name for k in e.keys), e.args, e.response) for e in r.events)
    return value, events, r.remaining


def keys(info, name):
    matches = [f for f in info.program.functions if f.name == name]
    if len(matches) != 1:
        raise Unknown(f'expected one definition: {name}')
    return tuple(p.name for p in matches[0].params)


def judge(reference, text, path):
    try:
        candidate = bind(text, path)
        count = 0
        for entry, inputs in questions.items():
            need, got = keys(reference, entry), keys(candidate, entry)
            if need != got:
                return '反例', (entry, '入口键及次序', need, got)
            for args in inputs:
                expected = run(reference, entry, args)
                actual = run(candidate, entry, args)
                if token(actual) != token(expected):
                    return '反例', (entry, args, '原题', expected, '候选', actual)
                count += 1
        return '有限相符', count
    except (Unknown, Unsupported, RecursionError) as e:
        return '未决', str(e)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('proposal', type=Path, nargs='?', default=here / 'guess.al')
    parser.add_argument('--demo', action='store_true', help='try five bad guesses against the same reference')
    args = parser.parse_args()
    reference = bind((here / 'cases.al').read_text(encoding='utf-8'), 'cases.al')
    text = args.proposal.read_text(encoding='utf-8')
    status, evidence = judge(reference, text, str(args.proposal))
    print(status, evidence)
    if status != '有限相符':
        return 1 if status == '反例' else 2
    if args.demo:
        for old, new, expected in [
            ('乙 = 账(初值=额)', '乙 = 甲', '反例'),
            ('return 取小(甲=正差', '记 = 审计.记(量=申请) return 取小(甲=正差', '反例'),
            ('正差(原数=空闲,保留=空闲标) + 正差(原数=非活跃,保留=非活跃标)',
             '正差(原数=空闲 + 非活跃,保留=空闲标 + 非活跃标)', '反例'),
            ('甲=向量 - 2', '甲=向量', '反例'),
            ('return 甲', 'omit', '未决'),
        ]:
            if text.count(old) != 1:
                raise SystemExit('Use the bundled guess.al for --demo')
            verdict, evidence = judge(reference, text.replace(old, new), 'variation.al')
            print(verdict, evidence)
            if verdict != expected:
                raise SystemExit('Unexpected verdict')
    return 0


if __name__ == '__main__':
    sys.exit(main())
