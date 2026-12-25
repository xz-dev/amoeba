"""Replay a trusted finite question about return values or complete simulated traces."""

import json
from contextlib import ExitStack
from dataclasses import asdict
from hashlib import sha256
from os.path import normpath
from pathlib import Path

from amoeba_cli import _call, _read_file, _scenario_data, _unique, _value
from amoeba_session import capture, start

_CHECKER = sha256(Path(__file__).read_bytes()).hexdigest()


def _scalar(value):
    return type(value) in (int, bool) or value in ('T', 'S', 'D')


def _validate_expected(name, expected, responses):
    if _scalar(expected):
        return
    if (not isinstance(expected, dict) or expected.keys() != {'result', 'events', 'remaining'}
            or not _scalar(expected['result']) or not isinstance(expected['events'], list)
            or not isinstance(expected['remaining'], list)):
        raise ValueError(f'情境 {name} 须给标量返回值，或同时给出 result、events、remaining')
    for event in expected['events']:
        if (not isinstance(event, dict) or event.keys() != {'name', 'args', 'response'}
                or not isinstance(event['name'], str) or not event['name'].strip()
                or not isinstance(event['args'], dict)
                or any(not k.strip() or not _scalar(v) for k, v in event['args'].items())):
            raise ValueError(f'情境 {name} 的事件须给操作名、具名标量参数和响应')
    if [e['response'] for e in expected['events']] + expected['remaining'] != responses:
        raise ValueError(f'情境 {name} 的事件响应和剩余项与原输入不符')


def _trace(observation):
    # Locations are evidence, not part of the business event being compared.
    events = [{'name': e['name'], 'args': dict(zip((k['name'] for k in e['keys']), e['args'], strict=True)),
               'response': e['response']} for e in observation['events']]
    return {'result': observation['result'], 'events': events, 'remaining': list(observation['remaining'])}


def _same(left, right):
    # JSON distinguishes booleans and integers, including inside named arguments.
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def _conflicting_events(left, right):
    """Only a completed side rules out further events beyond its known prefix."""
    a = _trace(left)['events'] if 'events' in left else []
    b = _trace(right)['events'] if 'events' in right else []
    n = min(len(a), len(b))
    return (not _same(a[:n], b[:n]) or (left['status'] == 'known' and len(a) < len(b))
            or (right['status'] == 'known' and len(b) < len(a)))


def _question(data):
    q = json.loads(data.decode('utf-8'), object_pairs_hook=_unique)
    if not isinstance(q, dict) or q.keys() != {'origin', 'source', 'baseline', 'cases', 'expected', 'preserve'}:
        raise ValueError('原题须有 origin、source、baseline、cases、expected、preserve')
    cases, expected, keep = q['cases'], q['expected'], q['preserve']
    if (not isinstance(q['origin'], str) or not q['origin'].strip()
            or not isinstance(q['source'], str) or Path(q['source']).is_absolute()
            or not isinstance(q['baseline'], dict) or q['source'] not in q['baseline']
            or not isinstance(cases, dict) or not cases or not all(k.strip() for k in cases)
            or not isinstance(expected, dict) or not expected.keys() <= cases.keys()
            or not isinstance(keep, list) or not all(isinstance(k, str) and k in cases for k in keep)
            or len(set(keep)) != len(keep)):
        raise ValueError('检查原题来源、相对源码路径、非空情境、独立预期和保持项')
    for name, row in cases.items():
        if (not isinstance(row, dict) or row.keys() != {'entry', 'args', 'responses'}
                or not isinstance(row['entry'], str) or not row['entry'].strip()):
            raise ValueError(f'情境 {name} 须给出 entry、args、responses')
        _scenario_data({'args': row['args'], 'responses': row['responses']})
        if name in expected:
            _validate_expected(name, expected[name], row['responses'])
    return q


def _observe(run, case):
    lookups = []
    answer = run.inquire(**case, lookups=lookups)
    program = answer.dependencies.program
    observation = {
        'status': answer.status, 'version': answer.version, 'lookups': lookups,
        'params': [p.name for p in answer.dependencies.definition(case['entry']).params]
        if answer.status == 'known' else [],
        'definitions': [dict(name=f.name, **asdict(f.span)) for f in (*program.functions, *program.variables)],
        'imports': [asdict(item) for item in (*program.imports, *program.initialization_only)], 'basis': answer.basis,
        'location': asdict(answer.location) if answer.location else None,
        'gap': answer.gap, 'next_step': answer.next_step,
    }
    if answer.simulation:
        sim = answer.simulation
        observation.update(result=sim.result, events=[asdict(e) for e in sim.events], remaining=sim.remaining)
        if sim.accesses:
            observation['accesses'] = [asdict(access) for access in sim.accesses]
    return observation


def _check_derivation(current, supplied):
    """Rebuild a finite replay argument. Never import its rows as cache entries."""
    if not isinstance(supplied, dict) or not isinstance(supplied.get('rows'), list):
        raise ValueError('推导须为独立保存的 replay JSON 报告')
    premises = ('action', 'version', 'origin', 'baseline', 'snapshot', 'tools', 'checker',
                'environment', 'relation', 'preserve', 'required', 'checked')
    gaps = [{'reason': 'premise', 'field': k} for k in premises
            if k not in supplied or not _same(current[k], supplied[k])]
    branches = {}
    for row in supplied['rows']:
        if not isinstance(row, dict) or not isinstance(row.get('id'), str):
            raise ValueError('推导的每个分支须有原题情境名')
        name = row['id']
        if name in branches:
            gaps.append(dict(reason='duplicate_branch', case=name))
        branches[name] = row
    for goal in current['rows']:
        name = goal['id']
        branch = branches.pop(name, None)
        if branch is None:
            gaps.append(dict(reason='missing_branch', case=name))
            continue
        for field in ('entry', 'args', 'responses', 'expected'):
            if field not in branch or not _same(goal[field], branch[field]):
                gaps.append(dict(reason='premise', case=name, field=field))
        leaves = ['observation']
        if name in current['preserve'] and current['snapshot'] != current['baseline']:
            leaves.append('original')
        for field in leaves:
            if field not in branch or field not in goal or goal[field]['status'] != 'known':
                gaps.append(dict(reason='missing_leaf', case=name, field=field))
            elif not _same(branch[field], goal[field]):
                gaps.append(dict(reason='changed_leaf', case=name, field=field))
        for field in ('actual', 'preserved', 'status'):
            if field in goal and (field not in branch or not _same(goal[field], branch[field])):
                gaps.append(dict(reason='changed_conclusion', case=name, field=field))
    gaps.extend(dict(reason='unexpected_branch', case=name) for name in branches)
    if not _same(current['status'], supplied.get('status')):
        gaps.append(dict(reason='changed_conclusion', field='status'))
    return dict(status='pending' if gaps else 'verified', gaps=gaps)


def replay(question: Path, *, candidate=None, cases=None, allow_simulation=False, externals=(), timeout_field=None,
           reuse=None, question_sha256=None, derivation=None):
    """The caller selects the question and permission. The draft supplies only .al bytes."""
    if reuse is not None:
        if allow_simulation is not True:
            reuse.revoke()
        counts = reuse.counts()

    def observe(run, case):
        if reuse is None:
            return _observe(run, case)
        return reuse.observe(run, case, _CHECKER, _observe)

    question = question.resolve(strict=True)
    raw = _read_file(question)
    version = sha256(raw).hexdigest()
    if derivation is not None and question_sha256 is None:
        raise ValueError('复核推导须独立指定原题版本 --question-sha256')
    if question_sha256 is not None and version != question_sha256:
        raise ValueError('原题版本不符：请核对题主提供的原件，不沿用候选附带的预期')
    q = _question(raw)
    selected = set(q['cases'] if cases is None else cases)
    if not selected <= q['cases'].keys():
        raise ValueError('所选情境不属于原题')
    root = question.parent
    original = capture(root / q['source'], root=root, externals=externals, timeout_field=timeout_field)
    # The text pins import spellings, but a set of target files cannot pin redirects.
    if any(Path(normpath(path)) != target for path, target in original._aliases.items()):
        raise ValueError('原题基线未记录链接指向，请改用指向实际文件的相对路径')
    actual = {str(p.relative_to(root)): sha256(original.read(p)).hexdigest() for p in original.sources}
    if q['baseline'] != actual:
        raise ValueError('原题基线已变：请先核对源码和导入版本，再确认新题')
    draft = original if candidate is None else original.with_source(_read_file(candidate))
    rows = []
    report = {
        'action': 'replay', 'question': str(question), 'version': version,
        'origin': q['origin'], 'baseline': original.version, 'snapshot': draft.version,
        'editable': q['source'], 'candidate': str(candidate) if candidate else None,
        'tools': draft.tools, 'checker': _CHECKER, 'cache': 'off', 'relation': 'simulated_return',
        'environment': {'externals': sorted(draft.environment.externals), 'timeout_field': timeout_field},
        'authorized': allow_simulation is True, 'real_observation': 'not_observed',
        'preserve': q['preserve'], 'required': len(q['cases']), 'checked': 0, 'rows': rows,
    }
    if any(isinstance(v, dict) for v in q['expected'].values()):
        report['relation'] = 'simulated_trace' if all(isinstance(v, dict) for v in q['expected'].values()) else 'per_case'
    with ExitStack() as stack:
        work = reference = None
        for name, case in q['cases'].items():
            row = dict(id=name, **case, expected=q['expected'].get(name), status='pending')
            rows.append(row)
            if not report['authorized']:
                row.update(gap='not_authorized', next_step='确认后加 --allow-simulation 运行受控模拟')
                continue
            if name not in selected:
                row.update(gap='not_selected', next_step='补查该情境或重放完整原题')
                continue
            if name not in q['expected']:
                row.update(gap='missing_expectation', next_step='由题主提供独立预期')
                continue
            if work is None:
                work = stack.enter_context(start(draft))
            observation = row['observation'] = observe(work, case)
            expected = row['expected']
            trace = isinstance(expected, dict)
            before = None
            if name in q['preserve'] and draft is not original:
                if reference is None:
                    reference = stack.enter_context(start(original))
                before = row['original'] = observe(reference, case)
                if trace and _conflicting_events(observation, before):
                    row.update(status='counterexample', preserved=False)
            if observation['status'] != 'known':
                row.update(gap=observation['gap'], next_step=observation['next_step'])
                if trace and 'events' in observation:
                    prefix = _trace(observation)['events']
                    if not _same(prefix, expected['events'][:len(prefix)]):
                        row.update(status='counterexample', differences=['events'])
                continue
            value = row['actual'] = _trace(observation) if trace else observation['result']
            matches = _same(value, expected)
            if trace:
                row['differences'] = [k for k in value if not _same(value[k], expected[k])]
            if before is not None:
                if before['status'] != 'known':
                    row.update(gap='missing_baseline_result', next_step=before['next_step'])
                    if not matches:
                        row['status'] = 'counterexample'
                    continue
                old = _trace(before) if trace else before['result']
                row['preserved'] = _same(old, value)
                matches = matches and row['preserved']
            report['checked'] += 1
            row['status'] = 'supported' if matches else 'counterexample'
            if not matches:
                row['next_step'] = ('核对返回值、事件顺序、具名参数、剩余响应与保持项' if trace else
                                    '核对这一输入下的返回值与原题保持项')
    if any(r['status'] == 'counterexample' for r in rows):
        report['status'] = 'counterexample'
    else:
        report['status'] = 'supported' if report['checked'] == report['required'] else 'pending'
    if derivation is not None and report['authorized']:
        report['direct_status'] = report['status']
        try:
            supplied = json.loads(_read_file(derivation).decode('utf-8'), object_pairs_hook=_unique)
            report['derivation'] = _check_derivation(report, supplied)
        except (OSError, ValueError, RecursionError) as error:
            report['derivation'] = dict(status='invalid', gaps=[dict(reason='invalid_derivation', message=str(error))])
        if report['status'] == 'supported' and report['derivation']['gaps']:
            report['status'] = 'pending'
    if reuse is not None:
        report.update(cache='memory', reuse=reuse.report(counts))
    return report


def _describe(trace):
    calls = []
    for event in trace['events']:
        args = event['args']
        call = _call(event['name'], list(args), list(args.values()))
        calls.append(f"{call} → {_value(event['response'])}")
    return f"返回 {_value(trace['result'])}，事件 {'、'.join(calls) or '无'}，剩余 {_value(trace['remaining'])}"


def _human(report):
    labels = {'supported': '样本相符', 'counterexample': '发现反例', 'pending': '证据不足'}
    relation = {'simulated_return': '仅模拟返回值', 'simulated_trace': '模拟返回、事件与余项',
                'per_case': '按各情境指定的模拟观察'}[report['relation']]
    lines = [f"{labels[report['status']]}：实查 {report['checked']}/{report['required']}（{relation}，未观察真实调用）",
             report['origin'], f"原题 SHA-256：{report['version']}"]
    if 'derivation' in report:
        reasons = {'premise': '前提不符或缺失', 'duplicate_branch': '重复分支', 'missing_branch': '缺分支',
                   'unexpected_branch': '多余分支', 'missing_leaf': '缺叶子证据', 'changed_leaf': '叶子证据不符',
                   'changed_conclusion': '结论不符', 'invalid_derivation': '推导材料无效'}
        gaps = report['derivation']['gaps']
        lines.append(f"原题复算：{labels[report['direct_status']]}；推导：{'待查' if gaps else '已核对'}")
        for gap in gaps:
            details = gap.get('case'), reasons[gap['reason']], gap.get('field'), gap.get('message')
            lines.append(' · '.join(x for x in details if x))
    for row in report['rows']:
        details = row.get('observation', {})
        params = details.get('params', [])
        args = ', '.join(f'{k}={_value(v)}' for k, v in zip(params, row['args']))
        operation = f"{row['entry']}({args})" if params or not row['args'] else row['entry']
        line = f"{row['id']} · {operation}："
        trace = isinstance(row['expected'], dict)
        display = _describe if trace else _value
        if 'actual' in row:
            line += f"预期 {display(row['expected'])}，实际 {display(row['actual'])}"
        elif row.get('differences'):
            line += f"已观察到事件前缀不符；{details['basis']}"
        elif row.get('gap') == 'not_selected':
            line += '未选中'
        elif row.get('gap') == 'not_authorized':
            line += '未授权'
        else:
            line += details.get('basis', '缺预期')
        if row['id'] in report['preserve']:
            line += ' [保持项]'
        if row.get('preserved') is False:
            if details['status'] != 'known' or row['original']['status'] != 'known':
                line += ' 已发生的事件与原稿不符'
            else:
                original = _trace(row['original']) if trace else row['original']['result']
                line += f" 原为 {display(original)}"
        if 'next_step' in row:
            line += f"；{row['next_step']}"
        lines.append(line)
    return '\n'.join(lines)


def command(options):
    try:
        report = replay(options.question, candidate=options.candidate, cases=options.case,
                        allow_simulation=options.allow_simulation, externals=options.external,
                        timeout_field=options.timeout_field, question_sha256=options.question_sha256,
                        derivation=options.derivation)
    except (OSError, ValueError, RuntimeError, EOFError) as error:
        report = {'action': 'replay', 'status': 'error', 'message': str(error)}
        print(json.dumps(report, ensure_ascii=False) if options.json else f'无法重放：{error}')
        return 2
    print(json.dumps(report, ensure_ascii=False) if options.json else _human(report))
    return 0 if report['status'] == 'supported' else 1
