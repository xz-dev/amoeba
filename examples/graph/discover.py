"""从一份无导入的小稿生成结构卡，不指定比较对象。"""

import json
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from platform import python_version

import amoeba_core
import amoeba_frontend
import amoeba_sdk
import lark
from amoeba_core import boundaries, contracts, dataflow, discovery, flow, simulation
from amoeba_core.selection import project
from amoeba_pages import Diagram, export
from amoeba_sdk import Edge, Environment, Graph, Span, Vertex


def diagram(card, *, compare=True) -> Diagram:
    definitions = card['static']['definitions']
    calls = card['static']['calls']
    ids = {item['name']: i for i, item in enumerate(definitions)}
    graph = Graph(
        tuple(Vertex(i, (i,)) for i in range(len(definitions))),
        tuple(Edge(i, ids[c['caller']], ids[c['target']], 0, (len(definitions) + i,))
              for i, c in enumerate(calls)),
        tuple(Span(**item['span']) for item in definitions + calls),
    )
    comparisons = []
    if compare:
        report = card['finite']
        for field, meaning in [('matches', '域内同答'), ('differences', '观察有别')]:
            for i, pair in enumerate(report[field]):
                left, right = (report['parts'][pair[k]] for k in ('left', 'right'))
                if left['kind'] == right['kind'] == 'entry':
                    a, b = ids[left['owner']], ids[right['owner']]
                    edge = Edge(len(calls) + len(comparisons), a, b, 1, (a, b))
                    comparisons.append((edge, f'finite.{field}[{i}]：{meaning}，非调用'))
    return Diagram(
        'discovery', card['source']['path'],
        project(graph, version=card['source']['sha256'], relation='顶层直接调用'),
        '静态调用不表示实测执行；入口对照不是改写许可',
        labels={i: name for name, i in ids.items()}, comparisons=tuple(comparisons),
    )


def main():
    parser = ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('file', type=Path)
    parser.add_argument('--domain', nargs='+', type=int, required=True)
    parser.add_argument('--streams', nargs='+', required=True)
    parser.add_argument('--budget', type=int, required=True)
    parser.add_argument('--steps', type=int, default=1000)
    parser.add_argument('--pages', type=Path)
    args = parser.parse_args()
    if min(args.domain) < 0 or any(set(s) - set('TSD') for s in args.streams):
        parser.error('输入域限非负整数，响应串限 T、S、D')
    try:
        path = args.file.resolve(strict=True)
        data = path.read_bytes()
        program, errors = amoeba_frontend.parse(data.decode('utf-8'), str(path))
        if errors:
            parser.error(str(errors))
        if program.imports:
            parser.error('只接受单稿，不允许导入')
        digest = sha256(data).hexdigest()
        info = amoeba_core.analyze(program, Environment(digest))
        if info.diagnostics:
            parser.error(str(info.diagnostics))
        modules = (amoeba_frontend, amoeba_sdk, amoeba_core, boundaries, discovery,
                   simulation, flow, dataflow, contracts)
        card = {
            'source': {'path': str(path), 'sha256': digest},
            'tool_sha256': {
                'discover.py': sha256(Path(__file__).read_bytes()).hexdigest(),
                **{m.__name__: sha256(Path(m.__file__).read_bytes()).hexdigest() for m in modules},
            },
            'runtime': {'python': python_version(), 'lark': lark.__version__},
            'scope': '单稿；静态形状不等于实测，有限提名不授予改写许可',
            'observations': '返回、失败、按序事件的键值与响应、响应串余项',
            'static': boundaries.boundaries(info),
            'finite': discovery.discover(info, domain=tuple(args.domain), streams=tuple(args.streams),
                                         budget=args.budget, steps=args.steps),
        }
        if args.pages is not None:
            try:
                from amoeba_mermaid.pages import render_page
            except ModuleNotFoundError as error:
                parser.error(f'--pages 缺少依赖：{error.name}')

            export(args.pages, (diagram(card),), render=render_page)
        print(json.dumps(card, ensure_ascii=False, indent=2))
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
