#!/usr/bin/env python3
"""Check the saved observations without importing the adapter or running a compiler."""

from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import sys


ORDER = ('空闲', '空闲标', '非活跃', '非活跃标')
MAX = 2**32 - 1
SAMPLES = [*product(range(4), repeat=4), (MAX, 0, 1, 0), (0, MAX, MAX, 0), (MAX, 0, MAX, 0), (0, MAX, 0, MAX)]
READS = {'F': 'vm_free_count', 'I': 'vm_inactive_count'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check_sources(mapping):
    # Independent pins: C lines 724–739/743, Rust 3–6/8–12, Amoeba 6–9/11–13/1–4.
    rust = 'a49be15ff216e337f47c82c41ec14fd19dae6ffa769c5238a276a5a5ad06c789'
    expected = {
        '第四版': ('pre.c', 19061, 19458, '6d7d5c84e5949054dbe720d034ee167b482acf3e732fa0ca33fbe96c51845c57'),
        'fourth': ('pages.rs', 31, 231, rust),
        '第五版': ('bsd.c', 19041, 19416, 'a0f7bb73b1b490304de01c4f247ef6cc2c846b5f66639193807c054399058287'),
        'fifth': ('pages.rs', 233, 444, rust),
    }
    require(mapping['status'] == 'located' and not mapping['stale'], 'missing or stale mapping')
    require(mapping['model']['sha256'] == 'c1504bb50a9b21d2cf2885a19ce1d7989781ae913f69745a30b7bdcbe357602a',
            'wrong Amoeba source')
    regions = {r['id']: r for r in mapping['regions']}
    require(len(mapping['regions']) == 4 and regions.keys() == expected.keys(), 'missing or duplicate region')
    texts = []
    for key, binding in expected.items():
        r = regions[key]
        require((r['file'], r['start'], r['end'], r['sha256']) == binding, f'wrong selection: {key}')
        texts.append(r['text'].encode())
    links = mapping['links']
    require(len(links) == 3, 'missing model links')
    for link, binding in zip(links, [('第四版', 75, 228, ['第四版', 'fourth']), ('第五版', 230, 372, ['第五版', 'fifth']),
                                     ('超额', 0, 73, list(expected))], strict=True):
        require(link['status'] == 'located' and (link['definition'], link['start'], link['end'], link['regions']) == binding,
                f'wrong model link: {binding[0]}')
        texts.append(link['text'].encode())
    require(sha256(b'\0'.join(texts)).hexdigest() == '7124cf17f73c3009dc1de2cc1ff76277893200a2d4e3ddc6a5d05177679110a0',
            'source excerpts changed')


def check(path):
    report = json.loads(Path(path).read_text(encoding='utf-8'))
    require(report['normalized_unit'] == 'bytes' and report['bytes_per_page'] == 4096, 'wrong units')
    require(report['order'] == list(ORDER), 'wrong input order')
    check_sources(report['mapping'])
    builds = report['builds']
    for name in ('pre.c', 'bsd.c', 'wrong.c', 'extra.c', 'pages.rs'):
        build = builds[name]
        require(isinstance(build, dict) and build.get('exit_code') == build.get('run_exit') == 0
                and len(build.get('binary_sha256', '')) == 64, f'no successful build and run for {name}')

    def record(side, source, entry, probe, wire, value, output, events=None):
        r = side['record']
        where = f'{source}:{entry} on {wire.strip()}'
        require(r['status'] == 'confirmed' and r['execution'] == {'status': 'exited', 'exit_code': 0}, where)
        require(r['source'] == source and r['version'] == builds[source]['binary_sha256']
                and r['entry'] == entry and r['probe'] == probe, f'wrong binding: {where}')
        require(r['input'] == wire and r['case'] == wire.strip() and r['output'] == output,
                f'wrong input or raw output: {where}')
        require(r['unit'] == ('pages' if events is None else 'bytes')
                and type(r['value']) is int and r['value'] == value, f'wrong normalization: {where}')
        if events is not None:
            require(r['events'] == [READS[c] for c in events], f'wrong reads: {where}')
        return r

    rows = report['rows']
    require(len(rows) == 520, 'expected 260 rows per version')
    wrong_version = wrong_target = extra_reads = 0
    for column, (entry, source, rust) in enumerate([('第四版', 'pre.c', 'fourth'), ('第五版', 'bsd.c', 'fifth')]):
        require(builds[source]['selected_from'] == source, f'wrong C build source: {entry}')
        for i, args in enumerate(SAMPLES):
            row = rows[260 * column + i]
            require(row['entry'] == entry and row['args'] == dict(zip(ORDER, args))
                    and all(type(v) is int for v in row['args'].values()), f'wrong sample: {entry} row {i}')
            f, t, inactive, reserve = args
            x, y = f - t, inactive - reserve
            fourth, fifth = max(0, x, x + y), max(0, x) + max(0, y)
            pages = (fourth, fifth)[column]
            size = pages * 4096
            wire = ' '.join(map(str, args)) + '\n'
            require(type(row['model_pages']) is int and row['model_pages'] == pages and row['model_matches'] is True,
                    f'wrong model result: {entry} {args}')
            comparison = row['comparison']
            require(comparison['case'] == wire.strip() and comparison['expected'] == size
                    and comparison['status'] == 'supported' and comparison['fidelity'] == 'match'
                    and comparison['actual']['status'] == comparison['reference']['status'] == 'match'
                    and row['reads_match'] is True, f'unsupported comparison: {entry} {args}')
            base = record(comparison['actual'], source, 'vtballoon_mem_available', 'bytes,reads', wire,
                          size, f'{size} FI\n', 'FI')
            record(comparison['reference'], 'pages.rs', rust, f'pages[{column}]', wire,
                   size, f'{fourth} {fifth}\n')
            if column == 0:
                if i < 256:
                    wrong_version += base['value'] != rows[260 + i]['model_pages'] * 4096
                continue
            bad_size = (max(0, x) + max(0, inactive - t)) * 4096
            for key, name, amount, events in [('wrong_target', 'wrong.c', bad_size, 'FI'),
                                              ('extra_read', 'extra.c', size, 'FFI')]:
                trial = row[key]
                require(trial['actual']['record'] == base and trial['expected'] == size, f'wrong baseline: {key}')
                mutant = record(trial['reference'], name, 'vtballoon_mem_available', 'bytes,reads', wire,
                                amount, f'{amount} {events}\n', events)
                wrong_target += mutant['value'] != base['value']
                extra_reads += mutant['events'] != base['events']
                if amount != size or events != 'FI':
                    differences = ['value'] if amount != size else ['events']
                    require(trial['status'] == 'counterexample' and trial['reference']['differences'] == differences,
                            f'unreported difference: {key} {args}')
    require((wrong_version, wrong_target, extra_reads) == (36, 113, 260), 'wrong discriminator counts')
    print('两版各 260 行相符；错版 36/256，错目标 113/260，多读一次值差 0、读序差 260；通过 2³² 页边界。')

    style = report.get('idiom', {})
    alternative = style.get('alternative', {})
    require(alternative.get('exit_code') == alternative.get('run_exit') == 0 and style.get('same_output') is True
            and style.get('output') == [r['comparison']['reference']['record']['output'] for r in rows[:260]],
            '写法对照未验收：缺少等值的 Rust 对照输出')
    checks = style.get('clippy', {})
    other = checks.get('checked.rs', {})
    require(checks.get('pages.rs', {}).get('exit_code') == 0 and other.get('exit_code') == 1
            and 'manual saturating arithmetic' in other.get('stderr', '') and 'saturating_sub' in other['stderr'],
            '写法对照未验收：缺少 Clippy 的区分性诊断')
    print('Rust 两种写法输出相同，Clippy 对照建议 saturating_sub。未评估独立读者。')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('usage: python -IB tests/toolchain/pages/check.py PATH_TO_JSON')
    try:
        check(sys.argv[1])
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise SystemExit(f'pages report check failed: {error}') from error
