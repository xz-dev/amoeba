"""Check just the three sentences in §6.1 against the local Amoeba seed."""

import argparse
import re
from difflib import unified_diff
from pathlib import Path
from runpy import run_path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
bind = run_path(str(HERE.parent / '11-trustworthy-rewriting' / 'bridge.py'))['bind']


class Finding(NamedTuple):
    line: int
    locations: dict[str, int]
    readings: dict[str, int | tuple[int, int]]
    status: str


def claim(text, role, pattern):
    prefix = f'- **{role}**：'
    lines = [(i, line[len(prefix):]) for i, line in enumerate(text.splitlines(), 1)
             if line.startswith(prefix)]
    if len(lines) != 1 or not (match := re.fullmatch(pattern, lines[0][1])):
        raise ValueError(f'待复核：REPORT.md 的「{role}」缺失、重复或不再符合约定句式')
    return lines[0][0], match.groups()


def check(source, report):
    run = bind(source, 'fees.al')
    from amoeba_frontend import parse

    tree, errors = parse(source, 'fees.al')
    if errors:
        raise ValueError(errors)
    definitions = {f.name: f for f in tree.functions}

    def locations(*names):
        return {name: source.count('\n', 0, definitions[name].span.start) + 1 for name in names}

    results = {}
    for role, verb in [('现状', '收'), ('要求', '须收')]:
        line, (x, fee) = claim(report, role, rf'`原稿` 对单笔 ([0-9]+) 元{verb} ([0-9]+) 元。')
        actual = run('原稿', 金额=int(x))
        results[role] = Finding(line, locations('原稿'), {'金额': int(x), '文中': int(fee), '模拟': actual},
                                '相符' if actual == int(fee) else '反例')

    line, _ = claim(report, '换稿', '全部样本入口上，两稿的整批总额相同。')
    samples = [f.name for f in tree.functions if f.name.endswith('样本') and not f.params]
    # Re-enumerate the scope, including names that were absent at the last check.
    calls = [f'试{i}{name}() {{ return 整批(金额序列={sample}(),计费={name}) }}'
             for i, sample in enumerate(samples) for name in ('原稿', '免零稿')]
    batches = bind(source + '\n' + '\n'.join(calls), 'fees.al')
    pairs = {s: (batches(f'试{i}原稿'), batches(f'试{i}免零稿')) for i, s in enumerate(samples)}
    status = '待查' if not pairs else '相符' if all(a == e for a, e in pairs.values()) else '反例'
    results['换稿'] = Finding(line, locations('整批', '原稿', '免零稿', *samples), pairs, status)
    return results


def changes(old, new):
    if old.line != new.line:
        yield f'原句行 {old.line}→{new.line}'
    for name, line in old.locations.items():
        if name in new.locations and line != new.locations[name]:
            yield f'{name}移行 {line}→{new.locations[name]}'
    for name in sorted(old.readings.keys() | new.readings.keys()):
        if name not in old.readings:
            yield f'新增 {name}={new.readings[name]}'
        elif name not in new.readings:
            yield f'撤去 {name}={old.readings[name]}'
        elif old.readings[name] != new.readings[name]:
            yield f'{name} {old.readings[name]}→{new.readings[name]}'
    if old.status != new.status:
        yield f'{old.status}→{new.status}'


def show(results, baseline=None):
    for role, item in results.items():
        sites = '、'.join(f'{name}@fees.al:{line}' for name, line in item.locations.items())
        if baseline is None:
            detail = str(item.readings)
        else:
            detail = '；'.join(changes(baseline[role], item)) or '所查项未变'
        print(f'  REPORT.md:{item.line} {role} {item.status} ← {sites}：{detail}')


def demo(source, report, baseline):
    for title, code, doc, expected in [
        ('只插行', '// 插入一行\n' + source, report, {}),
        ('改等号', source.replace('≥ 100', '> 100'), report, {'现状': '反例', '要求': '反例'}),
        ('新增样本', source + '\n补单样本() { return [0] }\n', report, {'换稿': '反例'}),
        ('只改要求', source, report.replace('须收 0 元。', '须收 8 元。'), {'要求': '反例'}),
        ('撤去唯一样本', source.replace('网店样本()', '网店草稿()'), report, {'换稿': '待查'}),
        ('未被点名的差异', source.replace('return 8', 'return 9'), report, {}),
    ]:
        print(title)
        assert (code, doc) != (source, report)
        for path, old, new in [('fees.al', source, code), ('REPORT.md', report, doc)]:
            if old != new:
                print('\n'.join(unified_diff(old.splitlines(), new.splitlines(), path, path, n=0, lineterm='')))
        current = check(code, doc)
        show(current, baseline)
        assert {k: f.status for k, f in current.items() if f.status != '相符'} == expected
        if title == '只插行':
            assert all(f.readings == baseline[k].readings for k, f in current.items())
            assert current['现状'].locations['原稿'] == baseline['现状'].locations['原稿'] + 1
        if title == '未被点名的差异':
            assert baseline['换稿'].readings['网店样本'] == (8, 8)
            assert current['换稿'].readings['网店样本'] == (9, 9)
    assert bind(source, 'fees.al')('原稿', 金额=99) == 8
    assert bind(source.replace('return 8', 'return 9'), 'fees.al')('原稿', 金额=99) == 9


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--demo', action='store_true', help='also check six in-memory variants')
    options = parser.parse_args()
    source = (HERE / 'fees.al').read_text(encoding='utf-8')
    report = (HERE / 'REPORT.md').read_text(encoding='utf-8')
    print('当前稿')
    baseline = check(source, report)
    show(baseline)
    if any(f.status != '相符' for f in baseline.values()):
        raise SystemExit(1)
    if options.demo:
        demo(source, report, baseline)
