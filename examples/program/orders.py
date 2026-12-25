"""查看、试改订单程序；只有显式采用后才能比较两版模拟。"""

import argparse
import json
from dataclasses import asdict
from importlib.resources import files
from pathlib import Path

from amoeba_core import simulate
from amoeba_core.quotation import quote
from amoeba_program import adopt, preview
from amoeba_session import capture

ROOT = Path(__file__).resolve().parents[2]


def checked(info, entry, args, responses=()):
    run = simulate(info, entry, args, responses)
    if run.error or run.pending or run.unchecked or (not responses and run.events):
        raise ValueError(f'{entry} 未完成：{run.error or run.pending or run.unchecked or run.events}')
    return run


def scenarios(snapshot):
    info = snapshot.analysis()
    results = {}
    for responses in ('TS', 'TTTS', 'TTTT'):
        run = checked(info, '本月订单', (6,), responses)
        events = [{'name': e.name, 'args': {k.name: v for k, v in zip(e.keys, e.args, strict=True)},
                   'response': e.response} for e in run.events]
        results[responses] = {'result': run.result, 'events': events, 'remaining': run.remaining}
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--adopt', metavar='候选版本')
    parser.add_argument('--simulate', action='store_true')
    args = parser.parse_args()
    if args.simulate and args.adopt is None:
        parser.error('--simulate 需要 --adopt 候选版本')

    original = capture(ROOT / 'examples/retry/cases/orders.al', externals=('客户端.查询',), timeout_field='超时')
    processor = capture(Path(__file__).with_suffix('.al'), root=ROOT)
    for name in ('program.al', 'graph.al'):
        if processor.read(ROOT / 'packages/core/amoeba_core' / name) != files('amoeba_core').joinpath(name).read_bytes():
            parser.error(f'{name} 与安装版本不同')

    data = quote(original.analysis(), length=len(original.read(original.source).decode()))
    inputs = data.graph, data.names.index('查询订单')
    info = processor.analysis()
    view = checked(info, '查看', inputs).result
    draft = preview(original, checked(info, '试改', inputs).result)

    def locate(index):
        origin, = data.graph.vertices[index].origins
        return dict(id=index, **asdict(data.graph.sources[origin]))

    report = {
        'baseline': draft.version, 'candidate': draft.candidate, 'processor': processor.version,
        'view': view, 'definition': locate(view['首次']), 'uses': [locate(i) for i in view['使用处']],
        'diff': draft.diff, 'origins': [(asdict(new), asdict(old)) for new, old in draft.origins],
        'recheck': [(version, asdict(span)) for version, span in draft.recheck],
    }
    if args.adopt is not None:
        if args.adopt != draft.candidate:
            parser.error('候选版本不符')
        revised = adopt(original, draft)
        report['adopted'] = revised.version
        if args.simulate:
            report['simulation'] = {'baseline': scenarios(original), 'candidate': scenarios(revised)}
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
