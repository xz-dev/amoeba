"""Cold comparison of two pinned FreeBSD functions and two hand translations."""

import argparse
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from amoeba_core import simulate
from amoeba_evidence import compare_outputs, inspect
from amoeba_session import capture


PINS = {
    'pre.c': '6d7d5c84e5949054dbe720d034ee167b482acf3e732fa0ca33fbe96c51845c57',
    'bsd.c': 'a0f7bb73b1b490304de01c4f247ef6cc2c846b5f66639193807c054399058287',
    'pages.rs': 'a49be15ff216e337f47c82c41ec14fd19dae6ffa769c5238a276a5a5ad06c789',
    'pages.al': 'c1504bb50a9b21d2cf2885a19ce1d7989781ae913f69745a30b7bdcbe357602a',
}
PARAMS = ('空闲', '空闲标', '非活跃', '非活跃标')
ENTRIES = ('第四版', '第五版')
RUSTC = ['rustc', '--edition=2024', '-Dwarnings']
READS = {'F': 'vm_free_count', 'I': 'vm_inactive_count'}
PAGE = 4096
M = 2**32 - 1
CASES = [*product(range(4), repeat=4), (M, 0, 1, 0), (0, M, M, 0), (M, 0, M, 0), (0, M, 0, M)]


def select(work, originals, translations):
    root = work / 'sources'
    root.mkdir()
    files = {}
    for name, digest in PINS.items():
        data = ((originals if name.endswith('.c') else translations) / name).read_bytes()
        if sha256(data).hexdigest() != digest:
            raise ValueError(f'原件版本不符：{name}')
        (root / name).write_bytes(data)
        files[name] = data.decode()

    regions = []
    links = []
    bodies = {}
    for entry, name, function, meaning in [
        ('第四版', 'pre.c', 'fourth', '空闲差可为负，先用非活跃盈余抵扣，再截零'),
        ('第五版', 'bsd.c', 'fifth', '先将两项分别截零，再相加'),
    ]:
        for file, head, key in [(name, 'static uint64_t\nvtballoon_mem_available(', entry),
                                ('pages.rs', f'fn {function}(', function)]:
            text = files[file]
            start = text.index(head)
            body = text[start:text.index('\n}', start) + 2]
            regions.append(dict(id=key, file=file, text=body, meaning=meaning))
            if file == name:
                bodies[entry] = body
        links.append(dict(definition=entry, regions=[entry, function]))
    links.append(dict(definition='超额', regions=[r['id'] for r in regions]))
    notes = work / 'selection.json'
    notes.write_text(json.dumps(dict(question='固定快照，逐版核页数；不含内核采样和并发。',
                                    regions=regions, links=links)), encoding='utf-8')
    mapping = inspect(notes, root, model=root / 'pages.al')
    if mapping['model']['sha256'] != PINS['pages.al'] or any(r['sha256'] != PINS[r['file']] for r in mapping['regions']):
        raise ValueError('原件与译稿绑定失效')
    return bodies, files['pages.rs'], capture(root / 'pages.al'), mapping


def build_run(work, name, text, compiler, data):
    source = work / name
    source.write_text(text, encoding='utf-8')
    command = [*compiler, name, '-o', name + '.bin']
    build = dict(command=command, source_sha256=sha256(source.read_bytes()).hexdigest())
    try:
        built = subprocess.run(command, cwd=work, capture_output=True, text=True, timeout=30)
        build.update(exit_code=built.returncode, stderr=built.stderr)
        if built.returncode:
            return build, None
        build['binary_sha256'] = sha256((work / command[-1]).read_bytes()).hexdigest()
        proc = subprocess.run(['./' + command[-1]], cwd=work, input=data, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as error:
        build['gap'] = str(error)
        return build, None
    build.update(run_exit=proc.returncode, run_stderr=proc.stderr)
    lines = proc.stdout.splitlines(keepends=True)
    if proc.returncode or len(lines) != len(CASES):
        build.update(gap='incomplete_run', stdout=proc.stdout)
        return build, None
    return build, lines


def idiom(work, rust, data, original):
    # A numerically equivalent spelling gives Clippy a discriminating case.
    alternative = rust.replace('inactive.saturating_sub(reserve)', 'inactive.checked_sub(reserve).unwrap_or(0)')
    build, lines = build_run(work, 'checked.rs', alternative, RUSTC, data)
    checks = {}
    for name in ('pages.rs', 'checked.rs'):
        command = ['clippy-driver', '--edition=2024', '--emit=metadata', '-Dclippy::manual_saturating_arithmetic', name]
        try:
            result = subprocess.run(command, cwd=work, capture_output=True, text=True, timeout=30)
            checks[name] = dict(command=command, exit_code=result.returncode, stderr=result.stderr)
        except (OSError, subprocess.TimeoutExpired) as error:
            checks[name] = dict(command=command, gap=str(error))
    return dict(alternative=build, output=lines, same_output=None if not lines or not original else lines == original,
                clippy=checks, reader='not_assessed')


def record(name, build, line, wire, column):
    if line is None:
        return None
    fields = line.split()
    if len(fields) != 2:
        raise ValueError('每行应有两个输出字段')
    row = dict(case=wire.strip(), input=wire, source=name, version=build['binary_sha256'],
               status='confirmed', execution=dict(status='exited', exit_code=build['run_exit']), output=line)
    if name.endswith('.c'):
        value = int(fields[0])
        if value < 0 or value % PAGE:
            raise ValueError('字节数不是非负的整页')
        return dict(row, entry='vtballoon_mem_available', probe='bytes,reads', value=value,
                    unit='bytes', events=[READS[c] for c in fields[1]])
    return dict(row, entry=('fourth', 'fifth')[column], probe=f'pages[{column}]',
                unit='pages', value=int(fields[column]) * PAGE)


def run(originals, translations):
    with TemporaryDirectory(dir='/var/tmp') as directory:
        work = Path(directory)
        bodies, rust, snapshot, mapping = select(work, originals, translations)
        fixture = Path(__file__).with_name('snapshot.c').read_text(encoding='utf-8')
        fifth = bodies['第五版']
        sources = {
            'pre.c': bodies['第四版'], 'bsd.c': fifth,
            'wrong.c': fifth.replace('vm_cnt.v_inactive_target', 'vm_cnt.v_free_target'),
            'extra.c': fifth.replace('available = 0;', 'available = 0; (void)vm_free_count();'),
        }
        wires = [' '.join(map(str, args)) + '\n' for args in CASES]
        data = ''.join(wires)
        builds, outputs = {}, {}
        for name, body in sources.items():
            unit = fixture.replace('/* SELECTED_BODY */', body).replace('/* ARG */', 'NULL' if name == 'pre.c' else '')
            builds[name], outputs[name] = build_run(work, name, unit, ['cc', '-std=c11', '-O2'], data)
            builds[name]['selected_from'] = 'pre.c' if name == 'pre.c' else 'bsd.c'
        builds['pages.rs'], outputs['pages.rs'] = build_run(work, 'pages.rs', rust, RUSTC, data)
        rows = []
        for column, entry in enumerate(ENTRIES):
            info = snapshot.analysis(entry)
            if info.diagnostics or info.holes or tuple(p.name for p in info.definition(entry).params) != PARAMS:
                raise ValueError(f'译稿接口或定义不符：{entry}')
            original = ('pre.c', 'bsd.c')[column]
            names = (original, 'pages.rs') if column == 0 else (original, 'pages.rs', 'wrong.c', 'extra.c')
            for index, (args, wire) in enumerate(zip(CASES, wires, strict=True)):
                f, t, i, j = args
                credit = max(i - j, 0)
                pages = max(f - t + credit, 0) if column == 0 else max(f - t, 0) + credit
                run = simulate(info, entry, args, ())
                if run.error or run.pending or run.events or type(run.result) is not int:
                    raise ValueError((entry, args, run.error, run.pending))
                records = {name: record(name, builds[name], outputs[name][index] if outputs[name] else None,
                                        wire, column) for name in names}
                case, expected = wire.strip(), pages * PAGE
                comparison = compare_outputs(case, expected, records[original], records['pages.rs'], reference_calls=[])
                row = dict(entry=entry, args=dict(zip(PARAMS, args)), model_pages=run.result,
                           model_matches=run.result == pages, comparison=comparison,
                           reads_match=None if records[original] is None else records[original]['events'] == list(READS.values()))
                if column:
                    for key, name in [('wrong_target', 'wrong.c'), ('extra_read', 'extra.c')]:
                        # A mutation of the same body can refute a claim, not independently confirm it.
                        row[key] = compare_outputs(case, expected, records[original], records[name],
                                                   reference_calls=None, expected_events=list(READS.values()))
                rows.append(row)
        return dict(mapping=mapping, model_version=snapshot.version, builds=builds, rows=rows,
                    originals=str(originals.resolve()), translations=str(translations.resolve()),
                    idiom=idiom(work, rust, data, outputs['pages.rs']),
                    normalized_unit='bytes', bytes_per_page=PAGE, order=PARAMS,
                    scope='LP64, u32 counters, fixed snapshot; only the C fixture probes VM reads')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('originals', type=Path, help='directory with pinned pre.c and bsd.c')
    parser.add_argument('translations', type=Path, help='directory with pages.al and pages.rs')
    options = parser.parse_args()
    print(json.dumps(run(options.originals, options.translations), ensure_ascii=False))
