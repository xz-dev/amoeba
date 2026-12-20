"""Read a local .al file without selecting an entry, prover or diagram type."""
import argparse
from collections import defaultdict
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
root = here.parents[2]
sys.path[:0] = [str(root / 'packages' / p) for p in ('sdk', 'core', 'frontend', 'lean', 'mermaid')]
import amoeba_lean
import amoeba_mermaid
from amoeba_core import analyze, simulate
from amoeba_frontend import parse
from probes import constructors, suggestions
from amoeba_sdk import Binary, Environment, Function, If, Literal, Name, Return, Unsupported


def natural(x):
    return isinstance(x, Literal) and type(x.value) is int and x.value >= 0


def thresholds(info, fn):
    """Only unary Nat guards against literals, returning literals. No effects or writes."""
    if len(fn.params) != 1 or not fn.body or not isinstance(fn.body[0], If):
        return None
    name = fn.params[0].name
    tests, bounds, final = [], {0}, None
    for i, stmt in enumerate(fn.body):
        if isinstance(stmt, Return) and natural(stmt.value) and i == len(fn.body) - 1:
            final = stmt
            break
        if not (isinstance(stmt, If) and len(stmt.body) == 1 and isinstance(stmt.body[0], Return)
                and natural(stmt.body[0].value) and isinstance(stmt.condition, Binary)):
            return None
        c = stmt.condition
        if c.operator not in ('>', '>='):
            return None
        if natural(c.right) and isinstance(c.left, Name) and c.left.name == name:
            start = c.right.value + int(c.operator == '>')
            tests.append((start, True, stmt))
        elif natural(c.left) and isinstance(c.right, Name) and c.right.name == name:
            start = c.left.value + int(c.operator == '>=')
            tests.append((start, False, stmt))
        else:
            return None
        bounds.add(start)
    seen, missing = set(), []
    for x in sorted(bounds):
        hit = next((s for n, above, s in tests if (x >= n) == above), None)
        run = simulate(info, fn.name, [x], [], max_steps=2000)
        result = hit.body[0] if hit else final
        if run.pending or run.unchecked or run.events:
            return None
        if result:
            if run.error or run.result != result.value.value:
                return None
            seen.add(result.span.start)
        elif run.error and run.error.code == 'missing_return':
            missing.append(x)
        else:
            return None
    hidden = [s.span.start for _, _, s in tests if s.body[0].span.start not in seen]
    if final and final.span.start not in seen:
        hidden.append(final.span.start)
    return sorted(bounds), missing, hidden


def families(nodes, edges):
    # Keep unrelated calls off the same canvas; isolated definitions get compact catalog pages.
    adjacent = defaultdict(list)
    for a, b, _ in edges.values():
        adjacent[a].append(b)
        adjacent[b].append(a)
    visited, isolated = set(), []
    for v in nodes:
        if v not in adjacent:
            isolated.append(v)
        elif v not in visited:
            queue = [v]
            visited.add(v)
            for u in queue:
                for w in adjacent[u]:
                    if w not in visited:
                        visited.add(w)
                        queue.append(w)
            group = {u: nodes[u] for u in queue}
            yield group, {e: link for e, link in edges.items() if link[0] in group}
    for start in range(0, len(isolated), 5):
        yield {v: nodes[v] for v in isolated[start:start+5]}, {}


def split(nodes, edges, max_nodes=20, max_edges=32):
    """Page the selected multigraph by outgoing edges; repeat endpoints, never fabricate edges."""
    if max_nodes < 2 or max_edges < 1:
        raise ValueError('need space for two endpoints and an edge')
    pages = []
    page = {'nodes': {}, 'edges': {}}
    seen = set()
    for eid, (a, b, label) in edges.items():
        needed = {a, b} - page['nodes'].keys()
        if len(page['nodes']) + len(needed) > max_nodes or len(page['edges']) == max_edges:
            pages.append(page)
            page = {'nodes': {}, 'edges': {}}
        for v in (a, b):
            page['nodes'][v] = nodes[v]
            seen.add(v)
        page['edges'][eid] = [a, b, label]
    for v in nodes:
        if v not in seen:
            if len(page['nodes']) == max_nodes:
                pages.append(page)
                page = {'nodes': {}, 'edges': {}}
            page['nodes'][v] = nodes[v]
    if page['nodes']:
        pages.append(page)
    return pages


def restores(nodes, edges, pages, max_nodes=20, max_edges=32):
    recovered, links = {}, {}
    for page in pages:
        local = page['nodes']
        if len(local) > max_nodes or len(page['edges']) > max_edges:
            return False
        for v, node in local.items():
            if node != nodes.get(v):
                return False
            recovered[v] = node
        for eid, edge in page['edges'].items():
            if eid in links or edge[0] not in local or edge[1] not in local:
                return False
            links[eid] = edge
    return recovered == nodes and links == edges


def diagram(page):
    lines = ['flowchart TD']
    for v, (label, kind, start, end) in page['nodes'].items():
        a, b = '{}' if kind == 'test' else '[]'
        lines.append(f'    {v}{a}"{label}"{b}')
    for eid, (a, b, condition) in page['edges'].items():
        label = '' if condition is None else ' ' + str(condition).lower()
        lines.append(f'    {a} -->|{eid}{label}| {b}')
    return '\n'.join(lines)


def audit(model, orders):
    """Reuse arithmetic proofs by shape, business goals only by prior binding."""
    pin = (root / 'tests/toolchain/lean/lean-toolchain').read_text().strip()
    toolchain = pin.replace('/', '--').replace(':', '---')
    lean = Path(os.environ.get('ELAN_HOME', Path.home() / '.elan')).resolve() / 'toolchains' / toolchain / 'bin/lean'
    if not lean.is_file():
        return f'未决：本地没有 {pin}'
    with tempfile.TemporaryDirectory(dir='/var/tmp') as d:
        for name in ('Generated', 'Expected', 'Retry', 'Audit'):
            text = model if name == 'Generated' else (root / 'tests/proofs' / f'{name}.lean').read_text()
            if not orders and name == 'Retry':
                text, separator, _ = text.partition('theorem refusalR2')
                if not separator:
                    return '未决：重试证明模板已变'
            if not orders and name == 'Audit':
                goals = '[`zeroBudget, `countBounds, `refusalR2, `successR3]'
                if text.count(goals) != 1:
                    return '未决：命题审计清单已变'
                text = text.replace(goals, '[`zeroBudget, `countBounds]')
            (Path(d) / f'{name}.lean').write_text(text)
            try:
                out = subprocess.run([lean, '-DwarningAsError=true', '-o', name + '.olean', name + '.lean'],
                                     env={'TMPDIR': d, 'LEAN_PATH': d}, cwd=d, timeout=20,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            except subprocess.TimeoutExpired:
                return f'未决：{name} 超时'
            if out.returncode:
                return f'未决：{name} 未通过，{out.stdout[:180]}'
    extra = '、refusalR2、successR3' if orders else '；未绑定订单政策'
    return f'{pin} 模型内通过：预算为零时调用一次，预算 r 时已完成调用在 1..r+1{extra}；无公理'


def scenario(info, fn, save, notes):
    run = simulate(info, fn.name, [6], list('TTTS'), max_steps=2000)
    if run.pending or run.error or run.unchecked:
        notes.append('重试场景未决：' + (run.error.code if run.error else '缺输入或能力'))
        return
    actual = [(e.name, [k.name for k in e.keys], e.args, e.response) for e in run.events]
    expected = [('客户端.查询', ['月份'], (6,), ch) for ch in 'TTTS']
    if actual != expected or run.result != 'S' or run.remaining:
        notes.append(f'反例：月 6、TTTS 应查询四次并返回 S；得到 `{actual}`，结果 `{run.result}`。')
        return
    lines = ['sequenceDiagram', '    participant A as 本月订单', '    participant B as 客户端.查询']
    for i, event in enumerate(run.events, 1):
        lines += [f'    A->>B: {i} 月份=6 @字符{event.span.start}', f'    B-->>A: {event.response}']
    save('sequence', '\n'.join(lines), '模拟：单一 TTTS 轨迹；A 包括其内部调用，不代表所有执行')


def retry(info, fn, save, notes, orders, index):
    try:
        model = amoeba_lean.generate(info, fn.name)
    except Unsupported as e:
        if orders:
            notes.append(f'Lean 未展开：{e}')
        return
    if model.counted != 'completed_calls' or model.unchecked:
        notes.append('Lean 未决：计数口径或能力')
        return
    save(f'model-{index}', model.text.rstrip(), f'{fn.name} 的定义：计已完成调用，假设响应函数全定义', 'lean')
    notes.append(f'{fn.name}：' + audit(model.text, orders))


def study(source, directory, *, orders=False):
    text = source.read_text(encoding='utf-8')
    version = sha256(text.encode()).hexdigest()
    program, errors = parse(text, source.name)
    if errors:
        raise ValueError(errors[0])
    if program.imports or program.requirements:
        raise ValueError('单文件研究入口未展开导入或额外义务')
    env = Environment(version, frozenset({'客户端.查询', '审计.记'}), frozenset({'超时'}))
    info = analyze(program, env)
    if info.diagnostics:
        raise ValueError(info.diagnostics[0])
    if not program.functions:
        raise ValueError('没有可读定义')
    directory.mkdir()
    notes = ['# 自动读图与检查', '', f'输入：`source.al`，UTF-8 文本 SHA-256 `{version}`。',
             '范围：单文件全部已解析定义。职责未给，不画架构图。流程页 20 点/32 边；调用页按连通组，最多 8 点/12 边。',
             '边号限本图；同 id 的端点在多页重复。字符区间左闭右开，从零计。',
             '调用边不是执行顺序。动态目标未解。仅列已触发的检查，空白不表示通过。', '']
    (directory / 'source.al').write_text(text, encoding='utf-8')
    if info.holes:
        notes.append(f'未决：有 {len(info.holes)} 个洞。')

    def line(pos):
        return text.count('\n', 0, pos) + 1

    def save(stem, body, title, ext='mmd'):
        filename = f'{stem}.{ext}'
        (directory / filename).write_text(body + '\n', encoding='utf-8')
        notes.append(f'- [{title}]({filename})')

    def show(stem, title, nodes, edges):
        if stem == 'calls':
            pages = [page for vs, es in families(nodes, edges) for page in split(vs, es, 8, 12)]
        else:
            pages = split(nodes, edges)
        copy = json.loads(json.dumps(pages))
        if not restores(nodes, edges, copy):
            raise ValueError('投影丢失节点或边')
        save(stem, json.dumps(pages, ensure_ascii=False, indent=2),
             f'{title}：{len(nodes)} 点、{len(edges)} 边；分页数据与源码位置', 'json')
        for i, page in enumerate(pages, 1):
            save(f'{stem}-{i}', diagram(page), f'{title} {i}/{len(pages)}')
        for v in nodes:
            refs = [f'[第 {i} 页]({stem}-{i}.mmd)' for i, p in enumerate(pages, 1) if v in p['nodes']]
            if len(refs) > 1:
                notes.append(f'  - `{v}` {nodes[v][0]}：' + ' ↔ '.join(refs))

    def node(label, kind, span):
        return [label, kind, span.start, span.end]

    nodes, edges = {}, {}
    for fn in program.functions:
        nodes[f'n{fn.span.start}'] = node(fn.name, 'definition', fn.span)
    for i, site in enumerate(info.calls):
        a = f'n{site.owner.span.start}'
        nodes.setdefault(a, node(f'{site.owner.name} L{line(site.owner.span.start)}', 'local', site.owner.span))
        if site.target:
            b = f'n{site.target.span.start}'
            nodes.setdefault(b, node(site.target.name, 'definition', site.target.span))
        else:
            b = f'c{site.call.span.start}'
            kind = '动态' if site.dynamic else '外部'
            nodes[b] = node(f'{kind} {site.call.name}', kind, site.call.span)
        edges[f'e{i}'] = [a, b, f'L{line(site.call.span.start)}P{site.call.span.start}']
    show('calls', '静态调用与未展开目标', nodes, edges)
    if orders:
        entry = next((f for f in program.functions if f.name == '本月订单'), None)
        if not entry or [p.name for p in entry.params] != ['当前月份']:
            notes.append('未决：原订单入口或键不再匹配。')
            orders = False
        else:
            scenario(info, entry, save, notes)
    notes.extend('- ' + s for s in suggestions(info, text))
    class_defs = constructors(info, text)
    classes, skipped = [], []
    for i, fn in enumerate(program.functions):
        if fn.name in class_defs:
            fields = fn.body[0].value.fields
            methods = {s.name for s in fn.body if isinstance(s, Function)}
            lines = [f'    class C{i}["{fn.name} L{line(fn.span.start)}"] {{']
            lines += [f'        {k.name}' + ('()' if k.name in methods else '') for k, _ in fields]
            classes.append('\n'.join(lines + ['    }']))
            continue
        checked = thresholds(info, fn)
        if checked:
            starts, missing, hidden = checked
            notes.append(f'- {fn.name}（行 {line(fn.span.start)}）：自然数分区起点 {starts}；'
                         f'缺返回代表 {missing}；遮蔽行 {[line(p) for p in hidden]}。')
            # All guards in this fragment are pure and the only possible bodies are literal returns.
            points, links = {}, {}
            for j, stmt in enumerate(fn.body):
                if isinstance(stmt, If):
                    c, ret = stmt.condition, stmt.body[0]
                    op = '≥' if c.operator == '>=' else '>'
                    def operand(x):
                        return x.name if isinstance(x, Name) else str(x.value)
                    label = f'{operand(c.left)} {op} {operand(c.right)}'
                    points[f'n{j}'] = node(label, 'test', c.span)
                    points[f'r{j}'] = node(f'return {ret.value.value}', 'return', ret.span)
                    links[f'e{2*j}'] = [f'n{j}', f'r{j}', True]
                    links[f'e{2*j+1}'] = [f'n{j}', f'n{j+1}', False]
                else:
                    points[f'n{j}'] = node(f'return {stmt.value.value}', 'return', stmt.span)
            if isinstance(fn.body[-1], If):
                points[f'n{len(fn.body)}'] = node('落空出口', 'fallthrough', fn.span)
            show(f'guard-{i}', f'阈值分支 {fn.name}（含语法上存在但可能不可达的边）', points, links)
            continue
        retry(info, fn, save, notes, orders and fn.name == '本月订单', i)
        try:
            g = amoeba_mermaid.graph(info, fn.name)
        except Unsupported as e:
            skipped.append(f'{fn.name} L{line(e.span.start)}: {e}')
            continue
        vs = {f'n{n.id}': node(n.label, n.kind, n.span) for n in g.nodes}
        es = {f'e{k}': [f'n{e.source}', f'n{e.target}', e.condition] for k, e in enumerate(g.edges)}
        show(f'flow-{i}', f'控制流 {fn.name}', vs, es)
    for i in range(0, len(classes), 20):
        save(f'classes-{1+i//20}', 'classDiagram\n' + '\n'.join(classes[i:i+20]), '类的字段与方法；不推断继承')
    if skipped:
        notes += ['', '## 流程后端未展开（不是不可达）', *('- ' + s for s in skipped)]
    (directory / 'index.md').write_text('\n'.join(notes) + '\n', encoding='utf-8')
    print(directory / 'index.md')
    for item in notes:
        if any(t in item for t in ('候选：', '分区起点', '反例', '未决', '模型内通过')):
            print(item)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, nargs='?')
    opt = parser.parse_args()
    base = Path(tempfile.mkdtemp(prefix='amoeba-study.', dir='/var/tmp'))
    example = root / 'examples/retry/cases/orders.al'
    inputs = [opt.source] if opt.source else [here / 'cases.al', example]
    for path in inputs:
        if path.suffix != '.al':
            raise SystemExit('Expected an .al file')
        study(path, base / (path.stem if path.stem.isidentifier() else 'input'),
              orders=path.resolve() == example.resolve())
