"""Finite, read-only review of one edit against a host-pinned question."""

from collections import defaultdict
from dataclasses import KW_ONLY, asdict, dataclass
from difflib import unified_diff

from amoeba_core import simulate
from amoeba_core.boundaries import boundaries
from amoeba_core.discovery import compare_runs
from amoeba_sdk import Analysis, For, Function, If, While
from amoeba_session import Snapshot


@dataclass(frozen=True)
class Edit:
    owner: str
    before: str
    after: str


@dataclass(frozen=True)
class Case:
    entry: str
    args: tuple
    stream: str = ''


@dataclass(frozen=True)
class Question:
    snapshot: Snapshot
    cases: tuple[Case, ...]
    _: KW_ONLY
    budget: int
    steps: int = 1000
    followup: Edit | None = None
    preserve: tuple[str, ...] = ()


@dataclass(frozen=True)
class _Draft:
    snapshot: Snapshot
    text: str
    info: Analysis
    card: dict


def _read(snapshot):
    info = snapshot.analysis()
    return _Draft(snapshot, snapshot.read(snapshot.source).decode(), info, boundaries(info))


def _nested(body):
    for node in body:
        if isinstance(node, Function):
            yield node
        elif isinstance(node, (If, While, For)):
            yield from _nested(node.body)


def _edit(draft, edit):
    if (
        type(edit) is not Edit
        or not all(type(s) is str for s in (edit.owner, edit.before, edit.after))
        or not edit.before
        or edit.before == edit.after
    ):
        raise ValueError('expected one nonempty, changed source selection')
    try:
        fn = draft.info.definition(edit.owner)
    except LookupError as exc:
        raise ValueError('expected a top-level definition') from exc
    text, end = draft.text, fn.span.end
    start = text.find(edit.before, fn.span.start, end)
    stop = start + len(edit.before)
    if (
        not fn.body
        or fn.body[0].span.end == end  # synthetic class constructor
        or start < fn.body[0].span.start
        or stop >= end
        or text.find(edit.before, start + 1, end) != -1
        or any(_nested(fn.body))
    ):
        raise ValueError('expected one unique selection inside a flat function body')
    content = text[:start] + edit.after + text[stop:]
    new = _read(draft.snapshot.with_source(content.encode()))
    changed = new.info.definition(edit.owner)
    if (
        changed.span.start != fn.span.start
        or changed.span.end != end + len(content) - len(text)
        or any(_nested(changed.body))
    ):
        raise ValueError('edit escaped its definition or introduced a declaration')
    return new, {'source': fn.span.source, 'start': start, 'end': stop}


def _delta(old, new, span):
    # Match unchanged sites first: removing the first of two parallel edges must locate that one.
    remaining = list(new.card['calls'])
    unmatched = []
    shift = len(new.text) - len(old.text)
    for edge in old.card['calls']:
        site = edge['span']
        if site['end'] <= span['start'] or site['start'] >= span['end']:
            offset = shift if site['start'] >= span['end'] else 0
            match = next(
                (
                    e
                    for e in remaining
                    if e['caller'] == edge['caller']
                    and e['target'] == edge['target']
                    and e['span']['start'] == site['start'] + offset
                ),
                None,
            )
            if match:
                remaining.remove(match)
                continue
        unmatched.append(edge)
    removed = []
    for edge in unmatched:
        match = next(
            (e for e in remaining if e['caller'] == edge['caller'] and e['target'] == edge['target']),
            None,
        )
        if match:
            remaining.remove(match)
        else:
            removed.append(edge)
    return remaining, removed


def _forward_only(old, new, added, removed):
    if len(added) != 1 or len(removed) != 1:
        return False
    a, b = removed[0], added[0]
    shell = next(
        (e for e in new.card['forward'] if e['caller'] == b['target'] and e['target'] == a['target']),
        None,
    )
    if not shell:
        return False

    def shape(draft, edge, mapping):
        site = edge['span']
        args = [
            (
                mapping.get(arg['key'], arg['key']),
                draft.text[arg['span']['start'] : arg['span']['end']],
            )
            for arg in edge['arguments']
        ]
        return draft.text[: site['start']], args, draft.text[site['end'] :]

    return shape(old, a, {}) == shape(new, b, {v: k for k, v in shell['mapping'].items()})


def _reach(entries, edges):
    seen = set(entries)
    pending = list(seen)
    while pending:
        for name in edges[pending.pop()] - seen:
            seen.add(name)
            pending.append(name)
    return seen


def _owner(card, span):
    return next(
        item['name']
        for item in card['definitions']
        if item['span']['start'] <= span['start'] and span['end'] <= item['span']['end']
    )


def _coverage(drafts, seeds, entries, gaps):
    required = set(seeds)
    dependencies = []
    for draft in drafts:
        callers, targets = defaultdict(set), defaultdict(set)
        for item in draft.card['definitions']:
            for user in item['users']:
                # A nested caller or value reference belongs to its enclosing entry.
                caller = _owner(draft.card, user['span'])
                callers[item['name']].add(caller)
                targets[caller].add(item['name'])
        required.update(_reach(seeds, callers))
        dependencies.append(targets)
    for draft, targets in zip(drafts, dependencies, strict=True):
        card = draft.card
        relevant = _reach(required | entries, targets)
        unexpanded = {
            site.call.span.start: site for site in draft.info.calls if site.dynamic or site.target is None
        }
        for gap in card['gaps']:
            if 'span' in gap and _owner(card, gap['span']) not in relevant:
                continue
            if 'span' in gap and gap['reason'] in ('unknown_call', 'external'):
                site = unexpanded[gap['span']['start']]
                gap = dict(gap, caller=site.owner.name, name=site.call.name)
            if 'point' in gap:
                # Trial arguments are scalars, never two references to a shared object.
                if gap['reason'] == 'possible_shared_input':
                    continue
                gap = card['points'][gap['point']]
                if gap['entry'] not in relevant:
                    continue
                gap = {
                    'reason': gap['reason'],
                    'span': gap['span'],
                    'entry': gap['entry'],
                }
            gaps.append(dict(version=card['version'], **gap))
        for fn in draft.info.program.functions:
            if fn.name not in relevant:
                continue
            for inner in _nested(fn.body):
                gaps.append(
                    {
                        'reason': 'nested_definition',
                        'version': card['version'],
                        'span': asdict(inner.span),
                    }
                )
    return required


def _run(draft, case, steps):
    span = asdict(draft.info.definition(case.entry).span)
    result = simulate(
        draft.info,
        case.entry,
        case.args,
        case.stream,
        max_steps=steps,
        collect_context=True,
    )
    return draft.snapshot.version, span, result


def _compare(left, right):
    baseline, entry_span, before = left
    snapshot, after_entry_span, after = right
    return {
        'baseline': baseline,
        'snapshot': snapshot,
        'entry_span': entry_span,
        'after_entry_span': after_entry_span,
        **compare_runs(before, after),
    }


def trial(question: Question, edit: Edit | None) -> dict:
    """Check listed observations only. Neither finite agreement nor a rejection adopts a draft."""
    if (
        type(question) is not Question
        or type(question.snapshot) is not Snapshot
        or type(question.cases) is not tuple
        or type(question.preserve) is not tuple
        or any(type(name) is not str or not name for name in question.preserve)
        or (
            question.followup is not None
            and (type(question.followup) is not Edit or type(question.followup.owner) is not str)
        )
    ):
        raise ValueError('expected a pinned question with tuples of cases and preserved entries')
    for case in question.cases:
        if (
            type(case) is not Case
            or type(case.entry) is not str
            or not case.entry
            or type(case.args) is not tuple
            or any(type(a) not in (bool, int) or a < 0 for a in case.args)
            or type(case.stream) is not str
            or any(response not in 'TSD' for response in case.stream)
        ):
            raise ValueError('expected a case with scalar arguments and a valid response stream')
    if any(type(n) is not int or n < 0 for n in (question.budget, question.steps)):
        raise ValueError('expected nonnegative integer budgets')
    original = _read(question.snapshot)
    gaps, rows, drafts = [], [], [original]
    seeds = set(question.preserve)

    def revise(base, change):
        revised, location = _edit(base, change)
        drafts.append(revised)
        added, removed = _delta(base, revised, location)
        seeds.add(change.owner)
        for edge in added + removed:
            seeds.update((edge['caller'], edge['target']))
        return revised, location, added, removed

    if edit is None:
        candidate, location, added, removed = original, None, [], []
        reason = 'unchanged'
    else:
        candidate, location, added, removed = revise(original, edit)
        reason = 'forward_only' if _forward_only(original, candidate, added, removed) else 'no_known_gain'
    phases = [('current', original, candidate)]
    followup = []
    if question.followup:
        seeds.add(question.followup.owner)
        try:
            for base in (original, candidate):
                version, site, plus, minus = revise(base, question.followup)
                followup.append(
                    {
                        'baseline': base.snapshot.version,
                        'snapshot': version.snapshot.version,
                        'span': site,
                        'added': plus,
                        'removed': minus,
                    }
                )
            phases.append(('followup', drafts[-2], drafts[-1]))
        except (ValueError, LookupError):
            gaps.append({'reason': 'followup_unavailable', 'owner': question.followup.owner})
    elif question.preserve:
        gaps.append({'reason': 'missing_followup'})

    entries = {case.entry for case in question.cases}
    required = sorted(_coverage(drafts, seeds, entries, gaps))
    if not question.cases:
        gaps.append({'reason': 'empty_question'})
    for entry in required:
        if entry not in entries:
            gaps.append({'reason': 'missing_case', 'entry': entry})

    first = None
    for phase, left, right in phases:
        for index, case in enumerate(question.cases):
            label = {'phase': phase, 'index': index, 'entry': case.entry}
            if len(rows) >= question.budget:
                gaps.append(dict(reason='budget', **label, remaining=len(question.cases) - index))
                break
            row = dict(**label, stream=case.stream)
            rows.append(row)
            try:
                fn = left.info.definition(case.entry)
                if len(case.args) != len(fn.params):
                    raise ValueError('unsupported arguments')
                row.update(
                    args=list(case.args),
                    edit_span=location if phase == 'current' else None,
                )
                if phase == 'followup':
                    row['followup_spans'] = {
                        'original': followup[0]['span'],
                        'candidate': followup[1]['span'],
                    }
                before, after = (
                    _run(left, case, question.steps),
                    _run(right, case, question.steps),
                )
                comparisons = [('pair', _compare(before, after))]
                if phase == 'followup' and case.entry in question.preserve:
                    reference = _run(original, case, question.steps)
                    comparisons.extend(
                        [
                            ('preserve_original', _compare(reference, before)),
                            ('preserve_candidate', _compare(reference, after)),
                        ]
                    )
            except (LookupError, ValueError, RecursionError) as exc:
                gaps.append(dict(reason='unsupported', detail=str(exc), **label))
                continue
            context = row.copy()
            for check, result in comparisons:
                if check == 'pair':
                    row.update(result)
                else:
                    row[check] = result
                if any(result['gaps']):
                    gaps.append(
                        dict(
                            reason='incomplete_run',
                            check=check,
                            sides=result['gaps'],
                            **label,
                        )
                    )
                if first is None and result['different']:
                    first = {**context, **result, 'check': check}

    status = 'withdraw' if first else 'pending' if gaps else 'finite'
    path = str(question.snapshot.source)
    diff = '\n'.join(
        unified_diff(
            original.text.splitlines(),
            candidate.text.splitlines(),
            path,
            path,
            lineterm='',
        )
    )
    return {
        'baseline': question.snapshot.version,
        'snapshot': candidate.snapshot.version,
        'span': location,
        'diff': diff,
        'added': added,
        'removed': removed,
        'followup': followup,
        'required': required,
        'users': {
            draft.snapshot.version: [item for item in draft.card['definitions'] if item['name'] in required]
            for draft in drafts
        },
        'rows': rows,
        'gaps': gaps,
        'budget': question.budget,
        'spent': len(rows),
        'steps': question.steps,
        'first_difference': first,
        'status': status,
        'decision': 'keep_original' if status == 'finite' else status,
        'reason': reason,
    }
