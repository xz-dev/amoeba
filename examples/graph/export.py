"""分别导出装配依赖和另一个原件中日报的一处调用。"""

from argparse import ArgumentParser
from dataclasses import replace
from pathlib import Path

from amoeba_core.assembly import EDGE_KINDS, assembly_graph
from amoeba_core.flow import program_flow
from amoeba_core.selection import control_view, project
from amoeba_mermaid.pages import render_page
from amoeba_pages import Diagram, export
from amoeba_sdk import Call, Literal
from amoeba_session import capture

ROOT = Path(__file__).resolve().parents[2]


def _natural(call: Call, key: str) -> int:
    for name, arg in zip(call.keys, call.args, strict=True):
        if name.name == key and isinstance(arg, Literal) and type(arg.value) is int and arg.value >= 0:
            return arg.value
    raise ValueError(f'{call.name} 的 {key} 必须是具名自然数字面量')


def _architecture():
    snapshot = capture(ROOT / 'examples/reports/module_wiring.al', root=ROOT, externals=['查订单'])
    info = snapshot.analysis('装配')
    if info.diagnostics:
        raise ValueError(info.diagnostics)
    sites = [s for s in info.calls if s.caller == '装配' and s.call.name == '订单客户端']
    if len(sites) != 1 or _natural(sites[0].call, '源编号') != 1:
        raise ValueError('装配样例要求唯一的订单客户端(源编号=1)')
    wiring = assembly_graph(info, '装配', resources={sites[0].call.span: '实时源'})
    roles = {'日报': '报表模块', '月报': '报表模块', '实时订单': '订单客户端', '实时源': '资源'}
    labels = {i: p.name for i, p in enumerate(wiring.vertices) if p.kind in ('result', 'resource')}
    view = project(wiring.graph, version=wiring.version, relation='capture / resource',
                   vertices=labels, edge_types=[EDGE_KINDS.index(k) for k in ('capture', 'resource')])
    gaps = []
    for item in wiring.unknown:
        matches = [i for i in labels if wiring.vertices[i].kind == 'result'
                   and wiring.vertices[i].span == item.span]
        if len(matches) != 1:
            raise ValueError(f'无法唯一定位装配缺口：{item}')
        gaps.append((matches[0], item.kind))
    return Diagram(
        'architecture', '装配的最终依赖', replace(view, gaps=tuple(gaps)),
        '使用者指向捕获的依赖或样例指定的资源，不证明实例身份，不表示执行顺序',
        entries=tuple(i for i, name in labels.items() if name in ('日报', '月报')),
        groups={i: roles[name] for i, name in labels.items()}, labels=labels,
        edge_labels={e.id: f'{wiring.edges[e.id].kind} {wiring.edges[e.id].name}' for e in view.graph.edges},
    )


def _daily():
    snapshot = capture(ROOT / 'examples/retry/daily.al', root=ROOT,
                       externals=['客户端.查询'], timeout_field='超时')
    info = snapshot.analysis('日报')
    if info.diagnostics:
        raise ValueError(info.diagnostics)
    flow = program_flow(info, '日报')
    calls = [i for i, p in enumerate(flow.control_points) if p.kind == 'call' and not p.context]
    if len(calls) != 1 or flow.control_points[calls[0]].site.call.name != '查询订单':
        raise ValueError('日报样例要求唯一调用查询订单')
    call, = calls
    retries = _natural(flow.control_points[call].site.call, '超时最多重试')
    view = control_view(flow, call=call)
    actions = {'call': '调用', 'function': '进入', 'assign': '赋值', 'loop': '重试循环',
               'branch': '条件判断', 'failure': '失败出口', 'event': '外部事件',
               'resume': '调用后继续', 'return': '返回出口'}
    groups, labels = {}, {}
    for v in view.graph.vertices:
        p = flow.control_points[v.id]
        groups[v.id] = p.site.caller if p.site else p.definition.name
        name = p.site.call.name if p.site else p.definition.name
        labels[v.id] = f'{actions[p.kind]} {name} {p.reason}'.rstrip()
    return Diagram(
        'control', '日报调用查询订单', view,
        f'静态可能的控制转移，重试预算为 {retries}，重试回边不代表实测执行',
        entries=(call,), groups=groups, labels=labels, edge_labels=dict(enumerate(flow.control_edges)),
    )


def diagrams() -> tuple[Diagram, Diagram]:
    return _architecture(), _daily()


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path, help='仓库外尚不存在的目录')
    export(parser.parse_args().directory, diagrams(), render=render_page)
