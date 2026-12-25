"""Compare the flowchart on disk with the semantic graph."""

from collections import Counter
from pathlib import Path
import re

from amoeba_mermaid import Edge, Graph


_ID = r'n(0|[1-9][0-9]*)'
_NODE = re.compile(_ID + r'([\[{])"([^"]*)"([\]}])')
_EDGE = re.compile(_ID + r' -->(?:\|(true|false)\|)? ' + _ID)


def check_emitted(path: Path, flow: Graph) -> None:
    lines = path.read_text(encoding='utf-8').splitlines()
    if not lines or lines[0].strip() != 'flowchart TD':
        raise ValueError(f'{path}: expected flowchart TD')

    nodes = Counter()
    edges = Counter()
    for number, line in enumerate(lines[1:], 2):
        line = line.strip()
        if node := _NODE.fullmatch(line):
            ident, left, label, right = node.groups()
            nodes[int(ident), left + right, label] += 1
        elif edge := _EDGE.fullmatch(line):
            source, branch, target = edge.groups()
            condition = None if branch is None else branch == 'true'
            edges[Edge(int(source), int(target), condition)] += 1
        elif line:
            raise ValueError(f'{path}:{number}: unexpected flowchart line: {line}')

    expected_nodes = Counter((n.id, '{}' if n.kind == 'test' else '[]', n.label) for n in flow.nodes)
    for kind, actual, expected in [('node', nodes, expected_nodes), ('edge', edges, Counter(flow.edges))]:
        if actual != expected:
            raise ValueError(f'{path}: {kind} mismatch: missing {expected - actual}, extra {actual - expected}')
