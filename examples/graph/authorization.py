"""手写有向图：从入口到付款是否必经授权成功边？
0 入口
1 检查
2 付款
3 拒绝
10 入口 → 检查（无条件）
11 检查 → 付款（授权成功）
12 检查 → 拒绝（授权失败）
12 检查 → 付款（授权失败）
"""

from pathlib import Path

from amoeba_core.structure import Query, prove
from amoeba_core.verify_structure import verify
from amoeba_sdk import Edge, Graph, Span, Vertex

SOURCE = Path(__file__)
TEXT = SOURCE.read_text(encoding='utf-8')


def query(case: str) -> Query:
    if case not in ('normal', 'failure', 'unreachable', 'missing'):
        raise ValueError(case)

    sources = []
    for line in TEXT.splitlines()[1:9]:
        start = TEXT.index(line)
        sources.append(Span(str(SOURCE), start, start + len(line)))

    vertices = (Vertex(0, (0,)), Vertex(1, (1,)), Vertex(2, (2,)), Vertex(3, (3,)))
    enter = Edge(10, 0, 1, 0, (4,))
    success = Edge(11, 1, 2, 1, (5,))
    failure = Edge(12, 1, 3, 2, (6,))
    if case == 'failure':
        failure = Edge(12, 1, 2, 2, (7,))
    edges = (enter, success, failure)
    if case in ('unreachable', 'missing'):
        edges = (success, failure)
    if case == 'missing':
        vertices = vertices[1:]

    return Query(
        Graph(vertices, edges, tuple(sources)), version='authorization-v1',
        relation='手写有向图', selection='全图，全部条件边',
        kind='mandatory_edge', entries=(0,), target=2, cut=11,
        assumptions=('只检查所列图路径，不判断授权对象、有效期、业务执行或支付安全。',),
    )


if __name__ == '__main__':
    for case in ('normal', 'failure', 'unreachable', 'missing'):
        question = query(case)
        result = prove(question)
        if not verify(question, result):
            raise ValueError(f'{case} 证书复核失败')
        print(case, result.status, question.version, question.relation, question.selection)
        print('必需入口', question.entries, '付款', question.target, '待删成功边', question.cut)
        if result.path:
            print('绕行边' if result.status == 'bypass' else '原图路径边', result.path)
        if result.closed:
            print('删边后 R' if result.status == 'mandatory' else '原图 R', result.closed)
        if result.status == 'unknown':
            print('缺少必需入口 0')
        for edge in question.graph.edges:
            span = question.graph.sources[edge.origins[0]]
            line = TEXT.count('\n', 0, span.start) + 1
            print(f'{span.source}:{line}', TEXT[span.start:span.end])
        print(*question.assumptions)
