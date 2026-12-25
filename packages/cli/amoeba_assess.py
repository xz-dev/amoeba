"""Recheck a trusted, finite question against two explicitly selected UTF-8 files."""

import json
import re
from dataclasses import fields, is_dataclass, replace
from hashlib import sha256
from pathlib import Path

from amoeba_cli import _read_file, _unique
from amoeba_core import analyze, global_references, inquire, type_references
from amoeba_evidence import _save, _source, _text
from amoeba_frontend import index_source, parse, read_fragment, read_header
from amoeba_sdk import Binary, Call, Environment, Function, Literal, Return, TypeAlias
from amoeba_session import _TOOLS


def _digest(data):
    return sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


_CHECKER = _digest([_TOOLS, sha256(Path(__file__).read_bytes()).hexdigest()])


def _validate(plan):
    if (not isinstance(plan, dict) or plan.keys() != {'document', 'source', 'uses'}
            or not all(_text(plan[k]) for k in ('document', 'source'))
            or not isinstance(plan['uses'], dict) or not plan['uses']):
        raise ValueError('原题须给出 document、source 和非空 uses')
    common = {'purpose', 'premise', 'minimum', 'role', 'quote'}
    for key, use in plan['uses'].items():
        if (not _text(key) or not isinstance(use, dict) or not all(_text(use.get(k)) for k in common)
                or use['minimum'] not in ('return', 'all_inputs', 'events', 'external')):
            raise ValueError('每处引用须注明角色、用途、前提、原句及最低证据')
        if use['role'] == 'comparison':
            scope = use.get('scope')
            if (use.keys() != common | {'left', 'right', 'scope'} or not _text(use['left'])
                    or not _text(use['right']) or use['left'] == use['right']
                    or not isinstance(scope, dict) or not scope or not all(map(_text, scope))
                    or not all(map(_text, scope.values()))):
                raise ValueError(f'{key}：比较须有两个不同的入口和已确认的范围定义')
        else:
            args, proposals = use.get('args'), use.get('proposals', {})
            if (use['role'] not in ('current', 'requirement', 'proposal', 'history')
                    or use.keys() - {'proposals'} != common | {'entry', 'args', 'expected'}
                    or not _text(use['entry']) or not isinstance(args, dict) or not all(map(_text, args))
                    or not isinstance(proposals, dict) or not all(map(_text, proposals))
                    or 'proposals' in use and use['role'] != 'requirement' or use['quote'] in proposals
                    or any(type(x) not in (int, bool) for x in [*args.values(), use['expected'], *proposals.values()])):
                raise ValueError(f'{key}：请核对引用角色、入口、具名标量实参、预期和拟议改动')


def _shape(node):
    # A changed threshold or price is observable, not by itself a new definition.
    if isinstance(node, Literal):
        return ('literal', type(node.value).__name__)
    if isinstance(node, Binary) and node.operator in ('≥', '>', '>='):
        return ('threshold', _shape(node.left), _shape(node.right))
    if is_dataclass(node):
        # Default-public declarations must retain their pre-visibility evidence identity.
        return (type(node).__name__, *(_shape(getattr(node, f.name)) for f in fields(node)
                                      if f.name != 'span' and not (f.name in ('private', 'private_members')
                                                                   and not getattr(node, f.name))))
    if isinstance(node, frozenset):
        return sorted(node)
    if isinstance(node, tuple):
        return tuple(map(_shape, node))
    return node


def _pending(row, reason):
    row.update(status='pending', gap=reason)
    row.pop('disposition', None)
    return row


def _proposal(use, lines):
    # A single changed number can be previewed; it never replaces the approved price.
    if use['role'] != 'requirement' or type(use['expected']) is not int:
        return {}
    quote = use['quote']
    positions = list(re.finditer(rf"(?<![0-9]){use['expected']}(?![0-9])", quote))
    if len(positions) != 1:
        return {}
    slot = positions[0]
    pattern = re.compile(re.escape(quote[:slot.start()]) + '([0-9]+)' + re.escape(quote[slot.end():]))
    return {line: int(m[1]) for line in lines if line != quote and (m := pattern.fullmatch(line))}


def _section(lines, index):
    return next((line for line in reversed(lines[:index - 1]) if line.startswith('#')), '')


def _read_use(use, old, lines, linked, version):
    role = use['role']
    row = dict(use, version=version, locations={}, status='pending')
    proposals = _proposal(use, lines) | use.get('proposals', {})
    choices = {use['quote'], *proposals}
    hits = [i for i, line in enumerate(lines, 1) if line in choices]
    row['candidates'] = hits
    if len(hits) != 1:
        return _pending(row, 'ambiguous_quote' if hits else 'missing_quote')
    row['line'] = line = hits[0]
    row['section'] = _section(lines, line)
    if old.get('section', row['section']) != row['section']:
        return _pending(row, 'context_changed')
    linked.add(line)
    if lines[line - 1] != use['quote']:
        row['proposed'] = proposals[lines[line - 1]]
    if role == 'comparison':
        matches = [i for i, text in enumerate(lines, 1) if text in use['scope']]
        if len(matches) != 1:
            return _pending(row, 'scope_unconfirmed')
        section = _section(lines, matches[0])
        if old.get('query', {}).get('section', section) != section:
            return _pending(row, 'scope_unconfirmed')
        linked.add(matches[0])
        text = lines[matches[0] - 1]
        row['query'] = {'line': matches[0], 'definition': text, 'section': section,
                        'suffix': use['scope'][text], 'arity': 0, 'version': _digest([text, use['scope'][text]])}
    return row


def _readings(program, row, selected, member):
    functions = list(selected.values())
    if member is not None:
        # Build calls from SDK nodes, not source interpolation. Each side gets the same sample.
        span = selected[member].span
        for side in ('left', 'right'):
            op = selected[row[side]]
            call = Call(span, op.name, (Call(span, member, ()),), op.params)
            functions.append(Function(span, '@' + side, (), (Return(span, call),)))
    info = analyze(replace(program, functions=tuple(functions)), Environment(row['version']))

    def scalar(entry, args=()):
        result = inquire(info, entry, args=args)
        if result.status != 'known':
            raise ValueError(result.gap or result.status)
        value = result.simulation.result
        if result.simulation.events or type(value) not in (int, bool):
            raise ValueError('unsupported_observation')
        return value

    if member is not None:
        return [scalar('@left'), scalar('@right')]
    params = selected[row['entry']].params
    return scalar(row['entry'], tuple(row['args'][p.name] for p in params))


def _declarations(text, source):
    program, errors = parse(text, source)
    if program.imports:
        raise ValueError('本次只核对指定的单文件模型，不加载导入')
    program = replace(program, root=source)
    broken = {}
    if errors:
        # A malformed body with a reliable header still counts towards the sample scope.
        starts, _, boundaries = index_source(text, source)
        if boundaries:
            return program, boundaries, broken
        functions = list(program.functions)
        for positions in starts.values():
            for start in positions:
                fragment = read_fragment(text, source, start)
                if not fragment.diagnostics:
                    continue
                header = read_header(text, source, start).function
                if not header:
                    return program, errors, broken
                functions.append(header)
                broken[start] = fragment.diagnostics[0].code
        if not broken:
            return program, errors, broken
        program = replace(program, functions=tuple(functions))
    return program, (), broken


def _model(program, broken, text, row, old, allowed, reuse, dependencies):
    by_name = {}
    for fn in (*program.functions, *program.variables):
        by_name.setdefault(fn.name, []).append(fn)
    file_names = {v.name for v in program.variables}
    for alias in program.type_aliases:
        by_name.setdefault(alias.name.name, []).append(alias)
    signatures = row['definitions'] = {}
    previous = old.get('definitions', {})

    def resolve(roots, selected):
        pending = [(name, False) for name in roots]
        for name, is_type in pending:
            choices = by_name.get(name, [])
            if len(choices) != 1 or isinstance(choices[0], TypeAlias) != is_type:
                row.setdefault('unresolved', {})[name] = [f.span.start for f in choices]
                if len(choices) > 1:
                    raise ValueError('ambiguous_definition')
                raise ValueError('unknown_type' if is_type else 'missing_definition')
            if name in selected:
                continue
            fn = selected[name] = choices[0]
            row['locations'][name] = len(text[:fn.span.start + 1].splitlines())
            if fn.span.start in broken:
                raise ValueError(broken[fn.span.start])
            signatures[name] = {'shape': _digest(_shape(fn)), 'version': _digest(text[fn.span.start:fn.span.end])}
            if name in previous and previous[name]['shape'] != signatures[name]['shape']:
                raise ValueError('identity_unconfirmed')
            if not is_type:
                pending.extend((value, False) for value in global_references(fn, file_names=file_names))
            # Type references are dependencies even during a read-only preview.
            pending.extend((ref.name, True) for ref in type_references(fn))

    def read(selected, member=None):
        aliases = tuple(t for t in selected.values() if isinstance(t, TypeAlias))
        functions = {name: fn for name, fn in selected.items() if isinstance(fn, Function)}
        bound = replace(program, type_aliases=aliases)
        if reuse is None:
            return _readings(bound, row, functions, member)
        versions = {name: signatures[name] for name in selected}
        return reuse.compute('assess', (dependencies, versions, member),
                             lambda: _readings(bound, row, functions, member))

    common = {}
    try:
        resolve([var.name for var in program.variables], common)
        if 'query' in row:
            members = row['members'] = sorted({f.name for f in program.functions
                                                if not f.params and f.name.endswith(row['query']['suffix'])})
            resolve([row['left'], row['right']], common)
            if not members:
                return _pending(row, 'empty_scope')
            if any(not isinstance(common[k], Function) or len(common[k].params) != 1
                   for k in (row['left'], row['right'])):
                return _pending(row, 'signature_changed')
            readings = {}
            gaps = row['gaps'] = {}
            for member in members:
                # A bad sample must not block binding or checking another sample.
                selected = common.copy()
                try:
                    resolve([member], selected)
                    if allowed:
                        readings[member] = read(selected, member)
                except ValueError as exc:
                    gaps[member] = str(exc)
            if not allowed:
                return _pending(row, 'not_authorized')
            row['readings'] = readings
            matches = all(type(a) is type(b) and a == b for a, b in readings.values())
            if gaps and matches:
                return _pending(row, 'missing_readings')
        else:
            resolve([row['entry']], common)
            entry = common[row['entry']]
            if not isinstance(entry, Function) or row['args'].keys() != {p.name for p in entry.params}:
                return _pending(row, 'signature_changed')
            if not allowed:
                return _pending(row, 'not_authorized')
            value = row['readings'] = read(common)
            matches = type(value) is type(row['expected']) and value == row['expected']
    except ValueError as exc:
        return _pending(row, str(exc))
    if 'proposed' in row:
        row['proposal_matches'] = type(value) is type(row['proposed']) and value == row['proposed']
        if matches:
            return _pending(row, 'proposal_only')
    if row['role'] == 'proposal':
        return _pending(row, 'proposal_only')
    if row['minimum'] != 'return' and (matches or row['minimum'] != 'all_inputs'):
        return _pending(row, 'insufficient_evidence')
    row['status'] = 'supported' if matches else 'counterexample'
    if not matches:
        row['disposition'] = {'current': 'outdated', 'requirement': 'violated',
                              'history': 'conflict', 'comparison': 'different'}[row['role']]
    return row


def assess(question, root, *, allow_simulation=False, out=None, reuse=None):
    if reuse is not None:
        if allow_simulation is not True:
            reuse.revoke()
        counts = reuse.counts()
    root, question = root.resolve(strict=True), question.resolve(strict=True)
    if question.is_relative_to(root):
        raise ValueError('请将原题或保存的引用置于项目外')
    plan = json.loads(_read_file(question).decode('utf-8'), object_pairs_hook=_unique)
    baseline = {}
    if isinstance(plan, dict) and 'baseline' in plan:
        if (plan.keys() != {'question', 'baseline', 'digest'}
                or plan['digest'] != _digest([plan['question'], plan['baseline']])
                or not isinstance(plan['baseline'], dict) or plan['baseline'].get('root') != str(root)):
            raise ValueError('保存的引用已变或项目不符，请核对原题')
        baseline, plan = plan['baseline'], plan['question']
    _validate(plan)
    def original(name):
        try:
            return _source(root, name)
        except FileNotFoundError:
            if not baseline:
                raise
            return b'', None

    source, model_version = original(plan['source'])
    document, document_version = original(plan['document'])
    text, lines = source.decode(), document.decode().splitlines()
    program, errors, broken = _declarations(text, plan['source'])
    allowed = allow_simulation is True
    uses, reverse, linked = {}, {}, set()
    for key, use in plan['uses'].items():
        old = baseline.get('uses', {}).get(key, {})
        row = _read_use(use, old, lines, linked, model_version)
        if (use['role'] == 'history' and old
                and ('readings' in old or old['version'] != model_version)):
            row = dict(old)
            if not allowed or 'readings' not in row:
                row.pop('readings', None)
                _pending(row, 'not_authorized' if not allowed else 'missing_history')
            row['historical'] = True
        elif document_version is None:
            _pending(row, 'missing_document')
        elif model_version is None:
            _pending(row, 'missing_source')
        elif 'gap' not in row:
            if errors:
                _pending(row, errors[0].code)
            else:
                dependencies = (_CHECKER, root, plan['source'], plan['document'], key, use,
                                row.get('section'), row.get('query'), row.get('proposed'), program.effects)
                _model(program, broken, text, row, old, allowed, reuse, dependencies)
        row['document_version'] = old.get('document_version', document_version) if row.get('historical') else document_version
        for name in sorted(row['locations'].keys() | row.get('unresolved', {}).keys() | old.get('locations', {}).keys()):
            reverse.setdefault(name, []).append(key)
        uses[key] = row
    saved = {'root': str(root), 'source': model_version, 'document': document_version, 'checker': _CHECKER, 'uses': uses}
    states = {r['status'] for r in uses.values()}
    status = 'counterexample' if 'counterexample' in states else 'pending' if 'pending' in states else 'supported'
    # Never promote an unresolved version to the trusted identity on the next reopen.
    # A redacted preview must not become the new baseline and lose the old readings.
    redacted = not allowed and any('readings' in r for r in baseline.get('uses', {}).values())
    written = out is not None and not redacted and all(
        r.get('gap') in (None, 'insufficient_evidence', 'not_authorized')
        and not r.get('gaps') and 'proposed' not in r for r in uses.values())
    if written:
        _save(out, root, {'question': plan, 'baseline': saved, 'digest': _digest([plan, saved])})
    for key, row in uses.items():
        old = baseline.get('uses', {}).get(key)
        if not old:
            continue
        if 'definitions' in row:
            previous = old.get('definitions', {})
            current = row['definitions']
            row['changes'] = sorted(name for name in current.keys() | previous.keys()
                                    if current.get(name) != previous.get(name))
        if allowed:
            row['previous'] = {k: old[k] for k in ('locations', 'line', 'members', 'version', 'query', 'readings') if k in old}
    stats = {'cache': 'off'} if reuse is None else {'cache': 'memory', 'reuse': reuse.report(counts)}
    return {'action': 'assess', 'status': status, 'authorized': allowed, 'real_observation': 'not_observed',
            'source': plan['source'], 'document': plan['document'], 'version': model_version,
            'document_version': document_version, 'previous_document': baseline.get('document'),
            'checker': _CHECKER, 'uses': uses, 'reverse': reverse, **stats, 'saved': written,
            'unlinked_lines': [i for i, line in enumerate(lines, 1) if line.strip() and i not in linked]}


def _human(report):
    lines = ['按用途复核：仅模拟返回值，未观察真实调用。' if report['authorized'] else '仅预览：未授权模拟。']
    labels = {'supported': '所查相符', 'pending': '待查', 'counterexample': '反例',
              'outdated': '描述过期', 'violated': '要求未履行', 'different': '两稿不同', 'conflict': '旧记录冲突'}
    gaps = {'not_authorized': '未授权本次模拟', 'empty_scope': '没有匹配的样本入口',
            'missing_source': '找不到模型原件，请核对旧版位置', 'missing_document': '找不到文档原件，请核对旧版位置',
            'missing_history': '没有原版本的读数，不能用新版补填',
            'missing_readings': '部分样本缺少读数', 'scope_unconfirmed': '范围定义待确认',
            'proposal_only': '拟议要求，只预览影响', 'insufficient_evidence': '模拟返回值不足以支持此用途',
            'ambiguous_quote': '原句不唯一', 'missing_quote': '找不到原句', 'context_changed': '原句上下文已变',
            'identity_unconfirmed': '同名定义的结构已变，须核实身份', 'missing_definition': '找不到定义',
            'ambiguous_definition': '定义不唯一', 'signature_changed': '入口参数不符'}
    for key, row in report['uses'].items():
        previous = row.get('previous', {})
        where = '、'.join(f"{name}@{report['source']}:{i}" for name, i in row['locations'].items())
        lines.append(f"{report['document']}:{row.get('line', '?')} {key} · {row['purpose']}："
                     f"{labels[row.get('disposition', row['status'])]} {where}")
        if row.get('historical'):
            lines.append(f"  历史记录 @{row['version'][:12]}，非当前观察")
        if row.get('changes'):
            lines.append('  定义或依赖有变：' + '、'.join(row['changes']))
        if 'proposed' in row:
            lines.append(f"  原要求 {row['expected']}；拟议 {row['proposed']}")
        if 'members' in row:
            lines.append(f"  范围见第 {row['query']['line']} 行；本次 {len(row['members'])} 个入口")
        if 'readings' in row:
            before = f"{previous['readings']} → " if 'readings' in previous else ''
            lines.append(f"  {before}{row['readings']}")
        if 'gap' in row:
            lines.append('  ' + gaps.get(row['gap'], row['gap']))
        for name, reason in row.get('gaps', {}).items():
            lines.append(f'  {name} 待查：{gaps.get(reason, reason)}')
    if report['unlinked_lines']:
        lines.append(f"未关联的非空行：{report['unlinked_lines']}，未检查全文。")
    return '\n'.join(lines)


def command(options):
    try:
        report = assess(options.question, options.root, out=options.out, allow_simulation=options.allow_simulation)
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({'status': 'error', 'message': str(exc)}, ensure_ascii=False)
              if options.json else f'无法复核：{exc}')
        return 2
    print(json.dumps(report, ensure_ascii=False) if options.json else _human(report))
    if options.out and not report['saved'] and not options.json:
        print('仍有未确认的依据，未另存。')
    return int(report['status'] != 'supported')
