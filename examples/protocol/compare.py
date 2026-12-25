"""Replay three hand-interpreted RFC 9110 clauses. No HTTP requests."""

import argparse
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from amoeba_core import simulate
from amoeba_evidence import choose_observations, compare_readings, inspect
from amoeba_frontend import parse
from amoeba_session import capture


RFC = '21c1cdce6ab0e5509b04d84a28000836c7a087cf786efe6f04877ebfff47232a'
MODEL = 'b03658a5819b9cfb268610c3a98fc8cd00050818784ca460e3979220d8829e4b'
# The translation supplies conditions, not the force of the English text.
RULES = {
    '方法不宜': ('client', 'SHOULD NOT', ('方法非幂等', '已知语义幂等', '可辨未生效')),
    '代理禁止': ('proxy', 'MUST NOT', ('作为代理', '请求非幂等')),
    '再次不宜': ('client', 'SHOULD NOT', ('自动重试失败',)),
}
CONDITIONS = [
    '非幂等方法；已知请求语义幂等或能判明原请求从未生效时除外。',
    '代理且请求非幂等；不继承上一句例外。',
    '自动重试已失败，又准备自动重试。',
]
# Method non-idempotent, request non-idempotent, known idempotent semantics.
REQUESTS = {'PUT': (0, 0, 1), 'POST-known': (1, 0, 1), 'POST-U': (1, 0, 0), 'POST-once': (1, 1, 0)}


def inventory(data):
    start = data.rindex(b'9.2.2.  Idempotent Methods')
    end = data.index(b'9.2.3.  Methods and Caching', start)
    section = data[start:end]
    matches = list(re.finditer(rb'A\s+(client|proxy) (MUST NOT|SHOULD NOT) automatically retry [^.]+\.', section))
    words = [m.start() for m in re.finditer(rb'\b(?:MUST|SHALL|SHOULD|MAY|REQUIRED|RECOMMENDED|OPTIONAL)\b', section)]
    if words != [m.start(2) for m in matches] or len(matches) != 3:
        raise ValueError('原件有未解释的规范词或缺句，须重查范围')
    clauses = []
    for name, condition, m in zip(RULES, CONDITIONS, matches, strict=True):
        region = dict(id=name, file='9110.txt', start=start + m.start(), end=start + m.end(),
                      text=m[0].decode(), meaning=condition)
        clauses.append(dict(region=region, subject=m[1].decode(), force=m[2].decode(),
                            discretion='禁止' if m[2] == b'MUST NOT' else '理解后果并权衡后才可偏离'))
    return dict(sha256=sha256(data).hexdigest(), section=[start, end], context=section.decode(), clauses=clauses,
                scope='只核上游客户端的三条自动重试限制。未触发不等于获准。未核其他条款或任何真实请求。')


def relocation(clauses):
    original = [c['region']['text'] for c in clauses]
    first, middle, last = original
    edits = {'swap': [last, middle, first], 'copy': [first, middle, first],
             'negation': [first.replace('never applied', 'applied'), middle, last]}
    reports = {}
    for name, edited in edits.items():
        matches = {}
        for key, sentence in zip(RULES, original, strict=True):
            hits = [i for i, text in enumerate(edited) if text == sentence]
            state = 'missing' if not hits else 'candidate' if len(hits) == 1 else 'ambiguous'
            matches[key] = dict(hits=hits, status=state)
        reports[name] = dict(sentences=edited, matches=matches, binding='stale')
    return reports


def evaluate(work, source, code, submitted):
    model = work / 'retry.al'
    model.write_bytes(code)
    program, issues = parse(code.decode(), str(model))
    if issues or program.imports:
        raise ValueError(issues or '译稿范围不包含导入')
    definitions = {f.name for f in program.functions}
    snapshot = capture(model)
    names = [c['region']['id'] for c in source['clauses'] if c['region']['id'] in definitions]
    unexplained = sorted((definitions | set(submitted)) - set(names))
    if not names or any(name not in submitted for name in names):
        raise ValueError('译稿与审阅表之间缺少可复核的对应')
    plan = dict(question=source['scope'], regions=[c['region'] for c in source['clauses']],
                links=[dict(definition=name, regions=[name]) for name in names])
    note = work / 'notes.json'
    note.write_text(json.dumps(plan), encoding='utf-8')
    mapping = inspect(note, work / 'original', model=model)
    missing = [c['region']['id'] for c in source['clauses'] if c['region']['id'] not in mapping['reverse']]
    analyses = {name: snapshot.analysis(name) for name in names}
    for name, info in analyses.items():
        if info.diagnostics or info.holes or tuple(p.name for p in info.definition(name).params) != RULES[name][2]:
            raise ValueError(f'译稿接口或定义不符：{name}')
    rows = []
    for kind, proxy, detectable, again in product(REQUESTS, (0, 1), (0, 1), (0, 1)):
        method, request, known = REQUESTS[kind]
        args = ((method, known, detectable), (proxy, request), (again,))
        # Source reading and independent named cases do not call the candidate.
        triggers = (method and not (known or detectable), proxy and request, again)
        original = [(c['subject'], c['force']) if active else None
                    for c, active in zip(source['clauses'], triggers, strict=True)]
        expected = [('client', 'SHOULD NOT') if kind in ('POST-U', 'POST-once') and not detectable else None,
                    ('proxy', 'MUST NOT') if proxy and kind == 'POST-once' else None,
                    ('client', 'SHOULD NOT') if again else None]
        translated, inputs = [], {}
        for name, values in zip(RULES, args, strict=True):
            if name not in analyses:
                translated.append(None)  # Absent in this draft, not an observed false return.
                continue
            result = simulate(analyses[name], name, values, ())
            if result.error or result.pending or result.events or type(result.result) is not int or result.result not in (0, 1):
                raise ValueError((name, values, result.error, result.pending))
            inputs[name] = dict(zip(RULES[name][2], values))
            subject, force = submitted[name][again]
            translated.append((subject, force) if result.result else None)
        rows.append(dict(scene=[kind, proxy, detectable, again], args=inputs, original=original, expected=expected,
                         translated=translated, obligations=compare_readings(original, translated, expected),
                         action=compare_readings(any(original), any(translated), any(expected))))
    version = sha256(code + b'\0' + json.dumps(submitted, sort_keys=True).encode()).hexdigest()
    return dict(mapping=mapping, missing=missing, unexplained=unexplained, submitted=submitted,
                rows=rows, version=version, snapshot=snapshot.version)


def plan(allowed, columns, given):
    answer = choose_observations(allowed, columns, given=given)
    if answer['add'] is not None:
        groups = {}
        for i, choices in enumerate(allowed):
            key = tuple(columns[k][i] for k in (*given, *answer['add']))
            if None in key:
                raise ValueError('重验仍缺读数')
            groups.setdefault(key, set(choices)).intersection_update(choices)
        if not all(groups.values()):
            raise ValueError('补查后仍有冲突')
        answer['rechecked'] = len(allowed)
    return answer


def observations(drafts):
    actions, reasons = {}, {}
    for cases in zip(*(d['rows'] for d in drafts), strict=True):
        scene = ':'.join(map(str, cases[0]['scene']))
        actions['拦截:' + scene] = [any(r['translated']) for r in cases]
        for i, (name, rule) in enumerate(RULES.items()):
            reasons[name + ':' + scene] = [r['translated'][i] == rule[:2] for r in cases]
    return actions, reasons


def distinguish(drafts):
    # These verdicts belong to the review question, not to the observed actions.
    faithful = [['留'], ['退'], ['退'], ['退']]
    actions, reasons = observations(drafts[:4])
    columns = actions | reasons
    previous = plan(faithful, columns, actions)
    retained = [*actions, *previous['add']]
    actions5, reasons5 = observations(drafts)
    extended = plan([*faithful, ['退']], actions5 | reasons5, retained)
    return dict(columns=actions5 | reasons5, bare=plan(faithful, columns, ()),
                actions_only=plan(faithful, actions, actions),
                policy=plan([['留'], ['退'], ['留'], ['退']], actions, actions),
                hidden=plan(faithful, actions | dict.fromkeys(reasons), actions),
                unknown=plan(faithful, actions | dict.fromkeys(reasons, [None] * 4), actions),
                four=previous, fifth=extended)


def fees():
    orders = [[99, False], [99, True], [100, False], [100, True]]
    answers = [['收'], ['免'], ['免'], ['免']]
    amount = {'满百': [value >= 100 for value, _ in orders]}
    columns = {**amount, '会员': [member for _, member in orders]}
    return dict(orders=orders, allowed=answers, amount_only=plan(answers, amount, amount),
                hidden=plan(answers, {**amount, '会员': None}, amount),
                unknown=plan(answers, {**amount, '会员': [False, None, False, True]}, amount),
                membership=plan(answers, columns, amount), complete=plan(answers, columns, columns))


def run(rfc, translation):
    data, code = rfc.read_bytes(), translation.read_bytes()
    if sha256(data).hexdigest() != RFC or sha256(code).hexdigest() != MODEL:
        raise ValueError('原件或基准译稿版本不符，请重新清点')
    source = inventory(data)
    text = code.decode()
    omitted = text[:text.index('代理禁止(')] + text[text.index('再次不宜('):]
    lost = text.replace('if 可辨未生效 > 0 { return 0 }', '')
    # Two entries per clause: first retry and retry after a failed automatic retry.
    baseline = {key: (rule[:2], rule[:2]) for key, rule in RULES.items()}
    warning = ('proxy', 'SHOULD NOT')
    variants = {
        'reference': (code, baseline),
        'omit': (omitted.encode(), {k: v for k, v in baseline.items() if k != '代理禁止'}),
        'weak': (code, {**baseline, '代理禁止': (warning, warning)}),
        'exception': (lost.encode(), baseline),
        'fifth': (code, {**baseline, '代理禁止': (baseline['代理禁止'][0], warning)}),
    }
    with TemporaryDirectory(dir='/var/tmp') as directory:
        work = Path(directory)
        (work / 'original').mkdir()
        (work / 'original/9110.txt').write_bytes(data)
        drafts = {name: evaluate(work, source, *draft) for name, draft in variants.items()}
    return dict(source=source, model=MODEL, drafts=drafts, relocation=relocation(source['clauses']),
                local_policy='另加决定：有任一建议或禁止就拦截。第五稿仅在上次自动重试失败时把代理禁止降成建议。',
                fees=fees(), observations=distinguish(list(drafts.values())))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('rfc', type=Path)
    parser.add_argument('translation', type=Path)
    options = parser.parse_args()
    print(json.dumps(run(options.rfc, options.translation), ensure_ascii=False))
