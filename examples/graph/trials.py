"""只核有限情境；同答不授予采用许可。"""

import json
from dataclasses import replace
from pathlib import Path

from amoeba_core.discovery import discover
from amoeba_session import capture
from amoeba_trial import Case, Edit, Question, trial

SOURCES = Path(__file__).resolve().parents[2] / 'docs/reports/12-structure-discovery'
LOCAL = '''a(x,y) { return (x + 0) + y }
特殊(数) {
    if 数 > 5 {
        if 7 > 数 { return 0 }
    }
    return 数
}
'''


def nominations(snapshot):
    card = discover(snapshot.analysis(), domain=(0, 1, 2), streams=('',), budget=1000, steps=1000)
    text = snapshot.read(snapshot.source).decode()
    for match in card['matches']:
        target, part = (card['parts'][match[k]] for k in ('left', 'right'))
        if target['kind'] != 'entry' or part['kind'] != 'fragment':
            continue
        span = part['span']
        (arg, key), = match['mapping'].items()
        edit = Edit(part['owner'], text[span['start']:span['end']], f"{target['owner']}({key}={arg})")
        yield edit, {'domain': card['domain'], 'mapping': match['mapping'],
                     'fragment': span, 'target': target['span']}


def review(question, edit):
    report = trial(question, edit)
    return {k: report[k] for k in ('baseline', 'snapshot', 'span', 'diff', 'added', 'removed',
                                    'followup', 'budget', 'spent', 'required', 'gaps', 'first_difference',
                                    'status', 'decision', 'reason') if k in report}


def examples():
    caller = capture(SOURCES / 'caller.al')
    question = Question(caller, (Case('上游', (3,)), Case('上游', (6,)), Case('本', (2,)),
                                 Case('候', (6,))), budget=100)
    result = {'scope': __doc__, 'unchanged': review(question, None)}
    for edit, nomination in nominations(caller):
        result[edit.owner] = dict(review(question, edit), nomination=nomination)
        if edit.owner == '上游':
            result['pending'] = review(replace(question, budget=1), edit)
            cases = tuple(case for case in question.cases if case.entry != edit.owner)
            result['missing_case'] = review(replace(question, cases=cases), edit)

    local = Question(caller.with_source(LOCAL.encode()), (Case('a', (6, 7)), Case('特殊', (6,))), budget=100)
    result['local'] = review(local, Edit('a', 'x + 0', '特殊(数=x)'))

    workshop = capture(SOURCES / 'workshop.al', externals=['审计.记'])
    cases = (Case('原来', (1, 2, 3)), Case('另一侧', (1, 2, 3)), Case('转交', (2, 1)),
             Case('拼接', (2, 1)), Case('倍', (2,)), Case('先合', (1, 4)))
    original = Question(workshop, cases, budget=100)
    result['forward'] = review(original, Edit('另一侧', '拼接(v=n,w=m)', '转交(v=n,w=m)'))
    tomorrow = replace(original, followup=Edit('倍', 'u + u', 'u + u + 1'), preserve=('原来',))
    result['shared'] = review(tomorrow, Edit('原来', 'x + y + y', '拼接(v=y,w=x)'))
    return result


if __name__ == '__main__':
    print(json.dumps(examples(), ensure_ascii=False, indent=2))
