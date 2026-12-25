"""Explicitly run trusted repository probes with the selected joint interpreter."""

import argparse
import json
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

from .index import LOG, PROBES, _checked, _different, _review_records

_RUN = '''import json, runpy, sys
probe = runpy.run_path(sys.argv[1])
if len(sys.argv) == 2:
    rows = probe['observations']()
else:
    models = probe['evaluate'](probe['MODEL'].read_text(encoding='utf-8'))
    rows = json.load(sys.stdin)
    for row in rows:
        row['model'] = models[row['case']]
print(json.dumps(rows, ensure_ascii=False, indent=2))
'''
_DIALECT = '''import json, runpy, sys
rows = runpy.run_path(sys.argv[1])['actual_rows'](sys.argv[2])
print(json.dumps(rows))
'''


def _run(build, out, module, probe, dialects=None):
    script, = [p for p in probe.materials if p.startswith('tests/integration/') and p.endswith('_model.py')]
    program = [sys.executable, '-IB']
    with (out / f'{probe.name}.json').open('xb') as rows, (out / f'{probe.name}.err').open('xb') as errors:
        args = [*program, '-c', _RUN, script]
        actual = None
        if probe.dialect:
            env = {'python': 'env', 'c': 'derived'}[probe.dialect]
            reader = (dialects / env / 'bin/python').absolute()
            result = subprocess.run([reader, '-IB', '-c', _DIALECT, script, probe.dialect], cwd=build,
                                    stdout=subprocess.PIPE, stderr=errors, timeout=60, check=False)
            if result.returncode:
                return True
            actual = result.stdout
            args.append(probe.dialect)
        run = subprocess.run(args, cwd=build, input=actual, stdout=rows, stderr=errors, timeout=60, check=False)
    failed = bool(run.returncode)
    if LOG in probe.materials:
        with (out / LOG).open('xb') as log:
            check = subprocess.run([*program, script, '-v'], cwd=build, stdout=log, stderr=subprocess.STDOUT, timeout=60, check=False)
        failed |= bool(check.returncode)
    with (out / f'{probe.name}.sha256').open('x') as manifest:
        for path in ('inventory.json', *probe.materials, module, f'{probe.name}.json'):
            base = out if path in (LOG, f'{probe.name}.json') else build
            print(f'{sha256((base / path).read_bytes()).hexdigest()}  {path}', file=manifest)
        if failed:
            print('# failed', file=manifest)
    return failed


def collect(build, dialects, module, out):
    root = Path('.')
    report = _checked(root, build, dialects)
    selected = tuple(PROBES) if module is None else (module,)
    if not selected or any(path not in PROBES or path not in report['modules'] for path in selected):
        raise ValueError('没有已登记且属于本版的探针')
    for path in selected:
        for material in PROBES[path].materials:
            if material != LOG and (root / material).read_bytes() != (build / material).read_bytes():
                raise ValueError(f'构建材料已变化：{material}')
    if out is None:
        out = build
    else:
        out.mkdir()
    failed = set()
    for path in selected:
        try:
            if _run(build, out, path, PROBES[path], dialects):
                failed.add(path)
        except subprocess.TimeoutExpired:
            print(f'{path}: timeout', file=sys.stderr)
            failed.add(path)
    records, gaps, _, _ = _review_records(root, build, report, selected, evidence=out)
    for path, cases in records.items():
        if any(_different(r) for r in cases):
            failed.add(path)
    failed.update(gaps)
    print(json.dumps({'version': report['version'], 'cases': records, 'issues': gaps, 'failed': sorted(failed)},
                     ensure_ascii=False, sort_keys=True))
    return int(bool(failed))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build', type=Path)
    parser.add_argument('dialects', type=Path)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument('--module')
    choice.add_argument('--all', action='store_true')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    if args.module and args.out is None:
        parser.error('单件复跑须指定新的 --out 目录')
    try:
        raise SystemExit(collect(args.build, args.dialects, args.module, args.out))
    except (OSError, ValueError, LookupError) as error:
        parser.error(str(error))
