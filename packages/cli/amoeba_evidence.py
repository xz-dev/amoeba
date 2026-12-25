"""Read selected UTF-8 passages as data. Predictions are not execution evidence."""

from contextlib import ExitStack
from hashlib import file_digest, sha256
from itertools import combinations
import json
import os
from pathlib import Path
import stat

from amoeba_cli import _read_file, _unique
from amoeba_core import analyze
from amoeba_frontend import parse
from amoeba_replay import _same
from amoeba_sdk import Edge, Environment, Graph, Span, Vertex


def _text(value):
    return isinstance(value, str) and value.strip()


def _predictions(rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError('请列出输入和各解释的预测')
    names = None
    for row in rows:
        if not isinstance(row, dict) or row.keys() != {'input', 'answers'} or not isinstance(row['input'], str):
            raise ValueError('每次预测须有文本 input 和 answers')
        answers = row['answers']
        if (not isinstance(answers, dict) or len(answers) < 2 or not all(map(_text, answers))
                or names is not None and answers.keys() != names):
            raise ValueError('各输入须使用同一组竞争解释，至少两种')
        names = answers.keys()
        if any(v is not None and type(v) not in (int, bool, str) for v in answers.values()):
            raise ValueError('预测应为整数、布尔或文本；未知填 null')
        known = {(type(v), v) for v in answers.values() if v is not None}
        yield dict(row, distinguishes=len(known) > 1)


def choose_observations(allowed, columns, *, given=()):
    """Small finite tables only. None denotes an unavailable column or an unknown cell."""
    if not isinstance(allowed, (tuple, list)) or not allowed or any(
            not isinstance(row, (tuple, list, set, frozenset)) or not all(map(_text, row)) for row in allowed):
        raise ValueError('请为每一行列出允许答案，空集表示这一行本身无解')
    choices = [set(row) for row in allowed]
    given = set(given)
    if not isinstance(columns, dict) or not all(map(_text, columns)) or not given <= columns.keys():
        raise ValueError('须提供可回查的列名和已查列')
    visible = {k: v for k, v in columns.items() if v is not None}
    if any(not isinstance(v, (list, tuple)) or len(v) != len(choices)
           or any(x is not None and type(x) is not bool for x in v) for v in visible.values()):
        raise ValueError('每列须逐行提供布尔读数，未知填 None')
    unavailable = [k for k in columns if k not in visible]
    missing = [(k, i) for k, values in visible.items() for i, value in enumerate(values) if value is None]
    conflicts = []
    # A minimal conflict needs at most one witness excluding each possible answer.
    limit = min(len(choices), max(1, len(set.union(*choices))))
    for size in range(1, limit + 1):
        for rows in combinations(range(len(choices)), size):
            if any(set(c['rows']).issubset(rows) for c in conflicts):
                continue
            if set.intersection(*(choices[i] for i in rows)):
                continue
            certain, possible = [], []
            for name, values in visible.items():
                cells = {values[i] for i in rows}
                if {False, True} <= cells:
                    certain.append(name)
                elif size > 1 and None in cells:
                    possible.append(name)
            conflicts.append(dict(rows=rows, certain=certain, possible=certain + possible))

    def cover(key):
        # Equal-cost columns. Keep one shortest plan for each set of separated conflicts.
        todo = [c[key] for c in conflicts if given.isdisjoint(c[key])]
        plans = {frozenset(): []}
        for name in visible:
            hits = {i for i, group in enumerate(todo) if name in group}
            if not hits:
                continue
            for seen, plan in list(plans.items()):
                covered = seen | hits
                if covered not in plans or len(plan) + 1 < len(plans[covered]):
                    plans[covered] = [*plan, name]
        return plans.get(frozenset(range(len(todo))))

    optimistic, add = cover('possible'), cover('certain')
    if add is not None:
        status = 'add' if add else 'enough'
    elif optimistic is not None:
        status = 'pending'
    elif unavailable and all(choices):
        status = 'unavailable'
    else:
        status = 'conflict'
    return dict(status=status, add=add, optimistic=optimistic, missing=missing, unavailable=unavailable,
                conflicts=[c for c in conflicts if given.isdisjoint(c['certain'])])


def _region(item, data, digest):
    text = item['text'].encode('utf-8')
    start = item.get('start', data.find(text))
    if type(start) is not int or start < 0 or not data.startswith(text, start):
        raise ValueError(f"{item['file']}：所选原文与位置不符")
    if 'start' not in item and data.find(text, start + 1) != -1:
        raise ValueError(f"{item['file']}：原文出现多次，请指定 start 字节偏移")
    end = start + len(text)
    if 'end' in item and (type(item['end']) is not int or item['end'] != end):
        raise ValueError(f"{item['file']}：选区终点与原文不符")
    return dict(item, start=start, end=end, sha256=digest)


def _source(root, name, *, digest_only=False):
    if not _text(name) or Path(name).is_absolute() or '..' in Path(name).parts or not Path(name).parts:
        raise ValueError('请用项目内的规范相对路径指定原文件')
    if os.open not in os.supports_dir_fd or not hasattr(os, 'O_NOFOLLOW'):
        raise ValueError('此宿主无法限定逐级只读访问，未读取原件')
    # Pin each directory. A separate resolve() then open() can follow a replaced link.
    *directories, leaf = (root / name).parts
    with ExitStack() as stack:
        parent = None
        for directory in directories:
            parent = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            stack.callback(os.close, parent)
        fd = os.open(leaf, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY, dir_fd=parent)
        stack.callback(os.close, fd)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError(f'不是普通文件：{name}')
        with os.fdopen(fd, 'rb', closefd=False) as source:
            if digest_only:
                return None, file_digest(source, 'sha256').hexdigest()
            data = source.read()
    data.decode('utf-8')
    return data, sha256(data).hexdigest()


def preview(options):
    """Describe a proposed one-file check, without looking up or invoking the command."""
    try:
        if len(options.argv) < 2 or options.argv[0] != '--' or not options.argv[1].strip():
            raise ValueError('请在 -- 后逐项给出命令和参数')
        root = options.root.resolve(strict=True)
        _, digest = _source(root, options.source)
    except (OSError, ValueError, RuntimeError) as error:
        print(json.dumps(dict(status='error', message=str(error)), ensure_ascii=False)
              if options.json else f'无法预览：{error}')
        return 2
    plan = dict(argv=options.argv[1:], project=str(root), source=str(Path(options.source)),
                source_sha256=digest, stdin=options.stdin)
    identity = sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
    if options.json:
        report = dict(status='preview', plan=plan, plan_sha256=identity, real_observation='not_observed')
        print(json.dumps(report, ensure_ascii=False))
    else:
        print('仅预览，未运行。')
        print('命令与参数：' + json.dumps(plan['argv'], ensure_ascii=False))
        print(f"原件：{plan['source']!r}（项目 {plan['project']!r}）")
        print(f'原件 SHA-256：{digest}')
        print('标准输入：' + json.dumps(plan['stdin'], ensure_ascii=False))
        print(f'预览 SHA-256：{identity}')
    return 1


def _matches(files, text):
    needle = text.encode('utf-8')
    for name, (data, digest) in files.items():
        start = data.find(needle)
        while start >= 0:
            yield dict(file=name, start=start, end=start + len(needle), sha256=digest)
            start = data.find(needle, start + 1)


def _locate(link, info, text):
    # SDK spans count Unicode code points. External selections use original byte offsets.
    name = link['definition']
    if 'call' in link:
        spans = [s.call.span for s in info.calls
                 if s.owner is not None and s.owner.name == name and s.call.name == link['call']]
    else:
        spans = [f.span for f in (*info.program.functions, *info.program.variables) if f.name == name]
        spans.extend(f.span for f, _ in info.closure_bindings if f.name == name)
    choices = []
    for span in spans:
        start = len(text[:span.start].encode())
        if link.get('start', start) == start:
            choices.append(dict(link, start=start, end=len(text[:span.end].encode()),
                                text=text[span.start:span.end]))
    if len(choices) != 1:
        raise ValueError(f"{name}：无法唯一定位，请核对定义、调用名和 start 字节偏移")
    return choices[0]


def _saved_range(item):
    return (type(item.get('start')) is int and item['start'] >= 0
            and type(item.get('end')) is int and _text(item.get('text'))
            and item['end'] == item['start'] + len(item['text'].encode()))


def _links(plan, model, regions, stale):
    by_id = {r['id']: r for r in regions if 'id' in r}
    if 'model' in plan:
        saved = plan['model']
        if (not isinstance(saved, dict) or saved.keys() != {'path', 'sha256'}
                or not _text(saved['path']) or not _text(saved['sha256'])):
            raise ValueError('已保存的模型须有路径和版本')
    try:
        path = model.resolve(strict=True)
        data = _read_file(path)
        version = dict(path=str(path), sha256=sha256(data).hexdigest())
    except OSError:
        if 'model' not in plan:
            raise
        version = None
    changed = plan.get('model', version) != version
    if not changed:
        text = data.decode('utf-8')
        program, errors = parse(text, str(path))
        if errors:
            raise ValueError(errors[0])
        # Only syntax and lexical ownership are needed. Do not chase imports or run code.
        info = analyze(program, Environment(version['sha256']))
    links, reverse = [], {}
    for index, link in enumerate(plan['links']):
        if (not isinstance(link, dict) or not _text(link.get('definition'))
                or link.keys() - {'definition', 'call', 'regions', 'start', 'end', 'text', 'dependencies'}
                or ('call' in link and not _text(link['call']))
                or ('model' in plan and not _saved_range(link))
                or ('model' not in plan and ('end' in link or 'text' in link))
                or ('start' in link and type(link['start']) is not int)
                or not isinstance(link.get('regions'), list) or not link['regions']
                or not all(_text(k) and k in by_id for k in link['regions'])
                or len(set(link['regions'])) != len(link['regions'])):
            raise ValueError('请给出模型定义或调用及非空、无重复的选区 id 列表')
        for key in link['regions']:
            reverse.setdefault(key, []).append(index)
        if not changed:
            location = _locate(link, info, text)
            if 'model' in plan and location != link:
                raise ValueError('已保存的模型位置与原文不符')
            link = location
        links.append(link)
    if changed:
        stale.append(plan['model']['path'])
    statuses = ['stale' if changed or any(by_id[k]['file'] in stale for k in link['regions'])
                else 'located' for link in links]
    return plan.get('model', version), links, statuses, reverse


def _binding(value):
    return sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _link_versions(saved, root, files, stale, reopening, statuses):
    """A scoped version requires an explicit dependency closure from the trusted adapter."""
    regions = {r['id']: r for r in saved['regions'] if 'id' in r}
    versions = {name: digest for name, (_, digest) in files.items()}
    dependents = {}
    results = []
    for index, link in enumerate(saved['links']):
        selected = [regions[k] for k in link['regions']]
        paths = {r['file'] for r in selected} | {saved['model']['path']}
        if 'dependencies' in link:
            deps = link['dependencies']
            if (not isinstance(deps, dict if reopening else list) or not all(map(_text, deps))
                    or len(set(deps)) != len(deps) or reopening and not all(map(_text, deps.values()))):
                raise ValueError('dependencies 须为完整、无重复的项目内文件清单；重开时保留各文件版本')
            for name in deps:
                if name not in versions:
                    try:
                        _, versions[name] = _source(root, name, digest_only=True)
                    except OSError:
                        if not reopening:
                            raise
                        versions[name] = None
                if reopening and deps[name] != versions[name]:
                    stale.append(name)
            if not reopening:
                link['dependencies'] = {name: versions[name] for name in deps}
            paths.update(deps)
        for name in sorted(paths):
            dependents.setdefault(name, []).append(index)
        row = dict(link, status=statuses[index])
        if 'dependencies' in link:
            row['invalidated_by'] = sorted(paths.intersection(stale))
            row['binding'] = _binding(dict(project=saved['project'], question=saved['question'],
                                           model=saved['model'], target=index, link=link, regions=selected,
                                           predictions=saved.get('predictions')))
        results.append(row)
    return results, dependents


_NOT_RUN = ('unavailable', 'not_run', 'skipped', 'no_samples')
_GAPS = {
    'unavailable': '工具不可用', 'not_run': '未运行', 'skipped': '跳过，未运行', 'no_samples': '空样例',
    'timeout': '运行超时', 'abnormal_exit': '异常退出', 'missing_observation': '缺少指定观察',
    'missing_expectation': '缺少对应的独立预期', 'not_independent': '来源相同，非独立',
    'unconfirmed': '记录待核对', 'stale': '记录已失效',
    'unreadable_record': '记录缺失或无法读取', 'invalid_record': '记录无效',
    'unmatched_confirmation': '确认摘要没有对应的有效记录',
}


def _run_outcome(item):
    if 'execution' not in item:
        if 'output' not in item:
            raise ValueError('历史观察须给出原始文本输出，未运行时请标明 execution')
        return 'historical'
    run = item['execution']
    if (not isinstance(run, dict) or run.keys() - {'status', 'exit_code', 'argv', 'cwd', 'reason'}
            or run.get('status') not in (*_NOT_RUN, 'exited', 'timeout')
            or not all(_text(run[k]) for k in ('cwd', 'reason') if k in run)):
        raise ValueError('请核对 execution 的状态和字段，只提供可披露的运行资料')
    if 'argv' in run:
        args = run['argv']
        if (not isinstance(args, list) or not args or not _text(args[0])
                or not all(isinstance(arg, str) and '\0' not in arg for arg in args)):
            raise ValueError('argv 须逐项列出命令和文本参数')
    state = run['status']
    if state == 'exited':
        if type(run.get('exit_code')) is not int:
            raise ValueError('已退出的进程须有整数退出码')
        if run['exit_code'] != 0:
            return 'abnormal_exit'
        return 'completed' if 'output' in item else 'missing_observation'
    if 'exit_code' in run or state in _NOT_RUN and (item.get('hits') or 'output' in item):
        raise ValueError('未退出不能填写退出码；未运行或空样例不能声称命中或返回')
    return state


def _history(paths, confirmations, root, binding, references, stale):
    """Confirmation applies to one record's exact bytes, not a path or future run."""
    reverse = references.get('reverse', {})
    records, issues = [], []
    seen = set()

    def read_record(path):
        path = path.resolve(strict=True)
        if path.is_relative_to(root):
            raise ValueError('历史观察和独立预期须放在业务目录外')
        raw = _read_file(path)
        digest = sha256(raw).hexdigest()
        if digest in seen:
            raise ValueError('重复的历史记录')
        item = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique)
        common = {'kind', 'binding', 'source', 'entry', 'input'}
        if (not isinstance(item, dict) or not common <= item.keys()
                or not all(_text(item[k]) for k in ('binding', 'source', 'entry'))
                or not isinstance(item['input'], str)):
            raise ValueError('记录须有类型、绑定版本、来源、入口和文本输入')
        if 'target' in item:
            if type(item['target']) is not int or item['target'] < 0:
                raise ValueError('核对目标须为从 0 开始的模型定位编号')
            common.add('target')
        observed = item['kind'] == 'observation'
        if observed:
            if (item.keys() - {'output', 'execution'} != common | {'probe', 'hits'}
                    or not _text(item['probe']) or 'output' in item and not isinstance(item['output'], str)):
                raise ValueError('观察须标明探针、命中的选区和可用的原始文本输出')
            points = item['hits']
        elif (item['kind'] == 'expectation' and item.keys() - {'probe', 'required_hits'} == common | {'expected'}
              and isinstance(item['expected'], str) and ('probe' not in item or _text(item['probe']))
              and ('required_hits' not in item or 'probe' in item)):
            points = item.get('required_hits', [])
        else:
            raise ValueError('独立预期须另给 expected 文本，指定必查选区时还须给出 probe')
        if not isinstance(points, list) or not all(map(_text, points)) or len(set(points)) != len(points):
            raise ValueError('观察点须为不重复的选区 id 列表')
        if observed:
            outcome = _run_outcome(item)
        status = 'confirmed' if digest in confirmations else 'unconfirmed'
        target = item.get('target')
        links = references['links']
        link = links[target] if target is not None and target < len(links) else None
        if link is not None and item['binding'] == link.get('binding'):
            if link['status'] == 'stale' or link['invalidated_by']:
                status = 'stale'
            elif not set(points) <= set(link['regions']):
                raise ValueError('观察点超出该模型目标的局部绑定')
        elif stale or item['binding'] != binding:
            status = 'stale'
        elif target is not None and link is None:
            raise ValueError('核对目标不属于此绑定的模型定位')
        elif not set(points) <= reverse.keys():
            raise ValueError('记录中含有不属于此绑定的观察点')
        record = dict(item, digest=digest, status=status, file=str(path))
        if status != 'confirmed':
            for field in ('output', 'execution', 'expected', 'target'):
                record.pop(field, None)
        if observed:
            hits = set(points) if status == 'confirmed' else set()
            record['outcome'] = outcome if status == 'confirmed' else status
            record['coverage'] = {key: 'observed' if key in hits else 'unknown' for key in sorted(reverse)}
            record['model_links'] = sorted({index for key in hits for index in reverse[key]})
        seen.add(digest)
        return record

    invalid = None
    for path in paths:
        try:
            records.append(read_record(path))
        except OSError:
            issues.append(dict(reason='unreadable_record', file=str(path)))
        except (ValueError, RecursionError) as error:
            invalid = error
            issues.append(dict(reason='invalid_record', file=str(path)))
    if invalid and not records:
        raise ValueError(str(invalid)) from invalid
    # A digest identifies bytes, not the path or target of a missing attachment.
    missing = set(confirmations) - seen
    if missing:
        issues.append(dict(reason='unmatched_confirmation', count=len(missing)))
    return records, issues


_CHECKER = sha256(Path(__file__).read_bytes()).hexdigest()


def _compare_record(run, rule):
    if run['source'].strip() == rule['source'].strip():
        return 'not_independent'
    if not set(rule.get('required_hits', ())) <= set(run['hits']):
        return 'missing_observation'
    return 'match' if run['output'] == rule['expected'] else 'counterexample'


def _comparisons(records, reuse=None):
    confirmed = [r for r in records if r['status'] == 'confirmed']
    rules = [r for r in confirmed if r['kind'] == 'expectation']
    for run in confirmed:
        if run['kind'] != 'observation' or run['outcome'] not in ('completed', 'historical'):
            continue
        probe = run['probe'] if 'execution' in run else None
        for rule in rules:
            # Old records compare entry output only. They cannot certify a named process probe.
            if (run['binding'] != rule['binding'] or run['entry'] != rule['entry'] or run['input'] != rule['input']
                    or probe != rule.get('probe') or run.get('target') != rule.get('target')):
                continue
            if reuse is None:
                status = _compare_record(run, rule)
            else:
                key = _CHECKER, run['digest'], rule['digest']
                status = reuse.compute('external_comparison', key,
                                       lambda run=run, rule=rule: _compare_record(run, rule))
            yield dict(observation=run['digest'], expectation=rule['digest'], status=status)


def _review(records, comparisons, issues):
    paired = {pair[k] for pair in comparisons for k in ('observation', 'expectation')}
    outcomes = {pair['status'] for pair in comparisons}
    gaps = outcomes.intersection(_GAPS)
    gaps.update(issue['reason'] for issue in issues)
    for row in records:
        if row['status'] != 'confirmed':
            gaps.add(row['status'])
        elif row.get('outcome') in _GAPS:
            gaps.add(row['outcome'])
        elif row['digest'] not in paired:
            gaps.add('missing_observation' if row['kind'] == 'expectation' else 'missing_expectation')
    # Browsing unconfirmed files or unpaired legacy history does not request a verdict.
    checking = comparisons or issues or 'stale' in gaps or any(
        r['status'] == 'confirmed' and ('target' in r or 'execution' in r or r['kind'] == 'expectation' and 'probe' in r)
        for r in records
    )
    if not checking:
        status = 'view_only'
    elif 'counterexample' in outcomes:
        status = 'counterexample'
    else:
        status = 'pending' if gaps or not comparisons else 'supported'
    return dict(status=status, gaps=sorted(gaps))


def _verdict(left, right):
    if left is None or right is None:
        return 'pending'
    return 'match' if _same(left, right) else 'counterexample'


def compare_readings(original, translation, expected):
    """Compare normalized JSON readings. This does not establish execution or independence."""
    return dict(fidelity=_verdict(original, translation), actual=_verdict(original, expected),
                reference=_verdict(translation, expected))


def compare_outputs(case, expected, actual, reference, *, reference_calls, expected_events=None):
    """Compare one scalar case mapped by a trusted adapter, not two raw wire formats.

    The adapter verifies each version, input conversion and provenance independently.
    Calls are observed (version, entry) pairs, or None when independence is unknown.
    """
    if type(case) not in (int, str, bool) or type(expected) not in (int, str, bool, type(None)):
        raise ValueError('须从独立原题取得标量情境和预期')
    if expected_events is not None and not isinstance(expected_events, list):
        raise ValueError('必查事件须为有序列表，未观察不能填空列表')
    if reference_calls is not None and (not isinstance(reference_calls, (list, tuple)) or any(
            not isinstance(call, tuple) or len(call) != 2 or not all(map(_text, call)) for call in reference_calls)):
        raise ValueError('参考调用须逐项给出版本和实际入口')

    def check(row):
        if row is None:
            return dict(status='pending', gap='missing_observation')
        if not isinstance(row, dict):
            raise ValueError('须分别提供经核对的运行记录，缺少记录用 None')
        if row.get('status') != 'confirmed':
            return dict(status='pending', gap='stale' if row.get('status') == 'stale' else 'unconfirmed')
        result = dict(record=row, status='pending')
        if (not all(_text(row.get(k)) for k in ('version', 'source', 'entry', 'probe'))
                or type(row.get('case')) is not type(case) or row['case'] != case
                or not isinstance(row.get('input'), str) or 'execution' not in row):
            return dict(result, gap='unbound_observation')
        outcome = _run_outcome(row)
        if outcome != 'completed':
            return dict(result, gap=outcome)
        if not isinstance(row['output'], str) or type(row.get('value')) not in (int, str, bool):
            return dict(result, gap='missing_observation')
        differences = []
        if _verdict(row['value'], expected) == 'counterexample':
            differences.append('value')
        if expected_events is not None:
            if not isinstance(row.get('events'), list):
                result['gap'] = 'missing_events'
            elif not _same(row['events'], expected_events):
                differences.append('events')
        if differences:
            result.update(status='counterexample', differences=differences)
        elif expected is None:
            result.setdefault('gap', 'missing_expectation')
        elif 'gap' not in result:
            result['status'] = 'match'
        return result

    left, right = check(actual), check(reference)
    statuses = {left['status'], right['status']}
    independence = 'unknown'
    fidelity = 'pending'
    if all(side.get('gap') in (None, 'missing_expectation', 'missing_events') for side in (left, right)):
        endpoint = actual['version'], actual['entry']
        if (endpoint == (reference['version'], reference['entry'])
                or reference['source'].strip() == actual['source'].strip()
                or endpoint in (reference_calls or ())):
            independence = 'not_independent'
        elif reference_calls is not None:
            independence = 'independent'
        if _verdict(actual['value'], reference['value']) == 'counterexample':
            fidelity = 'counterexample'
        elif 'missing_events' not in (left.get('gap'), right.get('gap')):
            if expected_events is not None and not _same(actual['events'], reference['events']):
                fidelity = 'counterexample'
            elif independence == 'independent':
                fidelity = 'match'
    status = 'supported' if statuses == {'match'} and independence == 'independent' else 'pending'
    if 'counterexample' in statuses:
        status = 'counterexample'
    return dict(case=case, expected=expected, actual=left, reference=right, status=status,
                independence=independence, reference_calls=reference_calls, fidelity=fidelity,
                expected_events=expected_events)


def review_translation(case, expected, original, translation, *, reference_calls, may_change,
                       replacement=None, expected_events=None):
    """Judge one fixed case. A working translation is not a replacement of the original."""
    if type(may_change) is not bool:
        raise ValueError('须从原题确定本行情形能否改变')
    recorded = compare_outputs(case, expected, original, translation, reference_calls=reference_calls,
                               expected_events=expected_events)
    candidate = compare_outputs(case, expected, replacement, translation, reference_calls=reference_calls,
                                expected_events=expected_events)
    gaps, violations = [], []
    if not may_change:
        if recorded['fidelity'] == 'counterexample':
            violations.append('changed_preserved_behavior')
        elif recorded['fidelity'] != 'match':
            gaps.append('missing_preservation')
    for role in ('reference', 'actual'):
        side = candidate[role]
        name = 'translation' if role == 'reference' else 'replacement'
        if side['status'] == 'counterexample':
            violations.append(name)
        if 'gap' in side:
            gaps.append(f"{name}:{side['gap']}")
    if candidate['independence'] != 'independent':
        gaps.append(candidate['independence'])
    verdict = 'pending' if gaps else 'supported'
    if violations:
        verdict = 'counterexample'
    return dict(recorded, may_change=may_change, replacement=candidate['actual'],
                delivery=dict(status=verdict, gaps=gaps, violations=violations,
                              independence=candidate['independence']))


def _save(out, root, saved):
    if out is None:
        return
    output = out.parent.resolve(strict=True) / out.name
    if output.is_relative_to(root):
        raise ValueError('不能写入业务目录')
    with output.open('x', encoding='utf-8') as target:
        print(json.dumps(saved, ensure_ascii=False, indent=2), file=target)


def inspect(notes: Path | None, root: Path, *, out: Path | None = None, model: Path | None = None,
            search=(), records=(), confirmations=(), evolution=None, revision=None,
            documents=(), inference=None, decision=None, patch=False, reuse=None) -> dict:
    """Resolve a draft or recheck a saved selection. Never relocate a stale selection."""
    root = root.resolve(strict=True)
    plan = {}
    if notes is not None:
        notes = notes.resolve(strict=True)
        if notes.is_relative_to(root):
            raise ValueError('请把调查笔记保存在业务目录外')
        plan = json.loads(_read_file(notes).decode('utf-8'), object_pairs_hook=_unique)
    if evolution is not None or (isinstance(plan, dict) and 'evolution' in plan):
        from amoeba_evolution import trace
        if model is not None or search or records or confirmations:
            raise ValueError('沿革与运行证据分开查看，不能在此认可记录')
        if notes is not None and (evolution is not None or revision is not None):
            raise ValueError('重开笔记不能替换文件或修订，请另查新版本')
        if notes is None:
            plan = {'evolution': evolution}
            if revision is not None:
                plan['revision'] = revision
        report = trace(root, plan, patch=patch, documents=documents, inference=inference,
                       decision=decision, reopening=notes is not None)
        if not report['gaps']:
            _save(out, root, report['note'])
        return report
    if notes is None or revision is not None or patch or documents or inference is not None or decision is not None:
        raise ValueError('请提供调查笔记，或用 --evolution 指定仓库内文件')
    required = {'question', 'regions'}
    if (not isinstance(plan, dict) or plan.keys() - {'project', 'links', 'model', 'predictions'} != required
            or not _text(plan['question']) or not isinstance(plan['regions'], list) or not plan['regions']):
        raise ValueError('调查笔记须包含问题和非空选区')
    if (('links' in plan) != (model is not None) or ('model' in plan and model is None)
            or model is not None and (not isinstance(plan['links'], list) or not plan['links']
                                      or ('project' in plan) != ('model' in plan))):
        raise ValueError('指定 --model 时须提供非空 links，重开绑定时须指定原模型')
    project = str(root)
    if 'project' in plan and plan['project'] != project:
        raise ValueError('笔记属于另一项目，请先核实原件')
    predictions = list(_predictions(plan['predictions'])) if 'predictions' in plan else []
    files = {}
    regions = []
    stale = []
    ids = set()
    for item in plan['regions']:
        if (not isinstance(item, dict) or not {'file', 'text'} <= item.keys()
                or item.keys() - {'id', 'file', 'text', 'structure', 'meaning', 'start', 'end', 'sha256'}
                or not all(_text(item[k]) for k in ('file', 'text'))
                or not all(_text(item[k]) for k in ('structure', 'meaning') if k in item)
                or ('project' not in plan and 'sha256' in item)
                or ('project' in plan and (not _text(item.get('sha256')) or not _saved_range(item)))):
            raise ValueError('选区须给出相对文件和原文；已保存的选区须保留版本和范围')
        if 'id' in item:
            if not _text(item['id']) or item['id'] in ids:
                raise ValueError('选区 id 须非空且唯一')
            ids.add(item['id'])
        name = item['file']
        if name not in files:
            try:
                files[name] = _source(root, name)
            except FileNotFoundError:
                if 'project' not in plan:
                    raise
                files[name] = b'', None
        data, digest = files[name]
        if digest is None or ('sha256' in item and item['sha256'] != digest):
            stale.append(name)
            regions.append(item)
        else:
            regions.append(_region(item, data, digest))
    saved = dict(plan, project=project, regions=regions)
    references = {}
    if model is not None:
        version, links, statuses, reverse = _links(plan, model, regions, stale)
        saved.update(model=version, links=links)
        located, dependents = _link_versions(saved, root, files, stale, 'model' in plan, statuses)
        references.update(links=located, dependents=dependents, reverse=reverse,
                          relation='implementation_location')
    for name in search:
        if name not in files:
            files[name] = _source(root, name)
    candidates = {r['id']: list(_matches(files, r['text'])) for r in regions
                  if 'id' in r and r['file'] in stale}
    if (records or confirmations) and model is None:
        raise ValueError('核对历史记录须指定模型及其实现定位')
    binding = _binding(saved)
    history, issues = _history(records, confirmations, root, binding, references, stale)
    before = reuse.counts() if reuse is not None else None
    comparisons = list(_comparisons(history, reuse))
    if reuse is not None:
        references['reuse'] = reuse.report(before)
    if history or issues:
        references['review'] = _review(history, comparisons, issues)
        references['record_issues'] = issues
        for link in references['links']:
            link.update(checks=[], observations=[])
        for row in history:
            # Testing a claim about a call does not establish that any linked code ran.
            if 'target' in row:
                references['links'][row['target']]['checks'].append(row['digest'])
            for index in row.get('model_links', ()):
                references['links'][index]['observations'].append(row['digest'])
    historical = any(r['kind'] == 'observation' and r['status'] == 'confirmed'
                     and ('output' in r or r['hits']) for r in history)
    if not stale:
        _save(out, root, saved)
    status = 'predicted' if predictions else 'located'
    return dict(saved, predictions=predictions, status='stale' if stale else status,
                stale=sorted(set(stale)), real_observation='historical' if historical else 'not_observed',
                unit='utf-8-bytes', candidates=candidates, binding=binding, records=history,
                comparisons=comparisons, **references)


def evidence_graph(report: dict) -> dict:
    """Project only trusted, non-history investigation reports from inspect.

    History reports raise ValueError; never pass user-supplied reports.

    Version 1: vertices and edges index their respective side tables by SDK id.
    Origins name report entries; only the original items use UTF-8 byte ranges.
    A historical_hit says nothing about execution of a linked model fragment.
    """
    if report.get('status') == 'history':
        raise ValueError('evidence_graph requires an investigation report, not history')
    categories = {
        'fragment': 1, 'region': 2, 'observation': 3, 'expectation': 4,
        'implementation_location': 5, 'checks': 6, 'historical_hit': 7, 'comparison': 8,
        'stale_location': 9,
    }
    binding = report['binding']
    vertices, edges, sources = [], [], []
    points, relations = [], []
    unknown = set(report.get('review', {}).get('gaps', ()))
    if report['stale']:
        unknown.add('stale')

    def vertex(kind, section, index, item):
        key = len(vertices)
        origin = f'inspect:{binding}/{section}/{index}'
        if section == 'records':
            origin += '/' + item['digest']
        sources.append(Span(origin, 0, 0))
        vertices.append(Vertex(key, (key,), (('类别', categories[kind]),)))
        points.append({'kind': kind, 'index': index, 'item': item})
        return key

    def edge(kind, source, target, **details):
        edges.append(Edge(len(edges), source, target, 0, (source, target), (('类别', categories[kind]),)))
        relations.append({'kind': kind, **details})

    links = report.get('links', ())
    for i, link in enumerate(links):
        vertex('fragment', 'links', i, link)
    regions = {}
    for i, item in enumerate(report['regions']):
        key = vertex('region', 'regions', i, item)
        if 'id' in item:
            regions[item['id']] = key
    for i, link in enumerate(links):
        stale = link['status'] == 'stale' or link.get('invalidated_by')
        for name in link['regions']:
            edge('stale_location' if stale else 'implementation_location', i, regions[name])

    records = {}
    for i, row in enumerate(report['records']):
        key = vertex(row['kind'], 'records', i, row)
        records[row['digest']] = key
        if row['status'] != 'confirmed':
            unknown.add(row['status'])
            continue
        if 'target' in row:
            edge('checks', key, row['target'])
        if row['kind'] == 'observation':
            if not row['hits']:
                unknown.add('no_hits')
            for name, coverage in row['coverage'].items():
                if coverage == 'observed':
                    edge('historical_hit', key, regions[name])
    if not any(row['kind'] == 'observation' for row in report['records']):
        unknown.add('missing_observation')
    for pair in report['comparisons']:
        edge('comparison', records[pair['observation']], records[pair['expectation']], status=pair['status'])

    return {
        'version': 1, 'binding': binding, 'project': report['project'], 'model': report.get('model'),
        'unit': report['unit'], 'stale': report['stale'], 'record_issues': report.get('record_issues', []),
        'graph': Graph(tuple(vertices), tuple(edges), tuple(sources)), 'categories': categories,
        'vertices': points, 'edges': relations, 'unknown': sorted(unknown),
    }


def _human(report):
    lines = [report['question']]
    if 'review' in report:
        lines.append(f"复查外部材料，本次未运行外部程序。绑定版本 {report['binding']}")
        for issue in report['record_issues']:
            lines.append(f"{_GAPS[issue['reason']]}：{issue.get('file', issue.get('count'))}")
    else:
        lines.append('仅有预测，未运行外部程序。' if report['predictions'] else '仅定位，未运行外部程序。')
    if report['stale']:
        lines.append('原件或依赖版本已变，请重新核对：' + '、'.join(report['stale']))
    for i, link in enumerate(report.get('links', [])):
        status = '原定位失效' if link['status'] == 'stale' else '仅定位'
        name = link['definition'] + (' · ' + link['call'] if 'call' in link else '')
        lines.append(f"#{i} {name}（{status}）{report['model']['path']} "
                     f"[{link['start']}, {link['end']}) → {', '.join(link['regions'])}")
        if 'binding' in link:
            lines.append('  局部绑定：' + link['binding'])
            if link['invalidated_by']:
                lines.append('  依据已失效：' + '、'.join(link['invalidated_by']))
        if link.get('checks'):
            lines.append('  核对材料：' + '、'.join(digest[:10] for digest in link['checks']))
        if link.get('observations'):
            lines.append('  选区命中记录：' + '、'.join(digest[:10] for digest in link['observations']))
    for r in report['regions']:
        key = r.get('id')
        callers = report.get('reverse', {}).get(key, [])
        label = f"{key} ← {', '.join(f'#{n}' for n in callers)} · " if callers else ''
        lines.append(f"{label}{r['file']} UTF-8 字节 [{r['start']}, {r['end']})：{r['text']}")
        if key in report['candidates']:
            matches = report['candidates'][key]
            lines.append(f'  待复核候选 {len(matches)} 处，未换绑')
            lines.extend(f"  {m['file']} [{m['start']}, {m['end']})" for m in matches)
        for key, label in [('structure', '结构'), ('meaning', '语义')]:
            if key in r:
                lines.append(f"  {label}线索：{r[key]}")
    for p in report['predictions']:
        label = '能区分部分解释' if p['distinguishes'] else '尚无区分依据'
        lines.append(f"输入 {p['input']!r}（{label}）：{json.dumps(p['answers'], ensure_ascii=False)}")
    labels = {'confirmed': '已确认', 'unconfirmed': '仅线索', 'stale': '已失效'}
    for record in report['records']:
        kind = '历史观察' if record['kind'] == 'observation' else '独立预期'
        lines.append(f"{kind}（{labels[record['status']]}）{record['source']} · {record['entry']} "
                     f"输入 {record['input']!r} · {record['file']}")
        if 'target' in record:
            lines.append(f"  核对目标 #{record['target']}")
        if 'probe' in record:
            lines.append(f"  探针 {record['probe']}")
        if record.get('required_hits'):
            lines.append('  必查：' + '、'.join(record['required_hits']))
        if 'coverage' in record:
            lines.append('  记录声称命中：' + ('、'.join(record['hits']) or '无内部命中记录'))
            for key, state in record['coverage'].items():
                lines.append(f"  {key}：{'历史命中' if state == 'observed' else '未知'}")
            if record['model_links']:
                lines.append('  关联模型位置：' + '、'.join(f'#{i}' for i in record['model_links']))
        if 'execution' in record:
            run = record['execution']
            parts = [_GAPS.get(record['outcome'], '正常退出')]
            if 'exit_code' in run:
                parts.append(f"退出码 {run['exit_code']}")
            for key, label in [('argv', '参数'), ('cwd', '目录'), ('reason', '原因')]:
                if key in run:
                    parts.append(f"{label} {run[key]!r}")
            lines.append('  ' + ' · '.join(parts))
        if record['status'] == 'unconfirmed':
            lines.append(f"  核对原件、版本与范围后可选 --confirm-record {record['digest']}")
        elif record['status'] == 'confirmed':
            value = record.get('output', record.get('expected'))
            label = '无输出记录' if value is None else repr(value)
            if value is not None and record.get('outcome') in ('timeout', 'abnormal_exit'):
                label = '失败时的输出，不作业务对照：' + label
            lines.append(f"  {label} · {record['digest'][:10]}")
    outcomes = dict(_GAPS, match='本次记录相符', counterexample='发现反例')
    for pair in report['comparisons']:
        lines.append(f"对照 {pair['observation'][:10]} / {pair['expectation'][:10]}：{outcomes[pair['status']]}")
    if 'review' in report:
        verdict = {'view_only': '仅查看，尚无对照', 'pending': '未决',
                   'supported': '所查记录相符', 'counterexample': '发现反例'}
        lines.append('复核：' + verdict[report['review']['status']])
        if report['review']['gaps']:
            lines.append('待补：' + '、'.join(_GAPS[key] for key in report['review']['gaps']))
    return '\n'.join(lines)


def command(options):
    try:
        report = inspect(options.notes, options.root, out=options.out, model=options.model,
                         search=options.search, records=options.record, confirmations=options.confirm_record,
                         evolution=options.evolution, revision=options.rev, patch=options.patch,
                         documents=options.document, inference=options.inference, decision=options.decision)
    except (OSError, ValueError, RuntimeError) as error:
        report = dict(status='error', message=str(error))
        print(json.dumps(report, ensure_ascii=False) if options.json else f'无法核对：{error}')
        return 2
    if report['status'] == 'history':
        from amoeba_evolution import describe
        print(json.dumps(report, ensure_ascii=False) if options.json else describe(report))
        return int(bool(report['gaps']))
    print(json.dumps(report, ensure_ascii=False) if options.json else _human(report))
    if any(i['reason'] in ('invalid_record', 'unmatched_confirmation') for i in report.get('record_issues', ())):
        return 2
    if report['stale']:
        return 1
    return int('review' in report and report['review']['status'] not in ('supported', 'view_only'))
