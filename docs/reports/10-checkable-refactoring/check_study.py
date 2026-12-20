"""Mutation and reconstruction checks for the reading experiment."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from study import families, here, restores, root, split, study

if not __debug__:
    raise SystemExit('Run without -O')

nodes = {f'n{i}': [str(i), 'test', i, i + 1] for i in range(38)}
edges = {'a': ['n0', 'n1', True], 'b': ['n0', 'n1', False], 'c': ['n1', 'n0', None]}
edges.update({f'e{i}': ['n0', f'n{i}', True] for i in range(2, 37)})
for limits in [(2, 1), (8, 12), (20, 32)]:
    pages = [pg for vs, es in families(nodes, edges) for pg in split(vs, es, *limits)]
    assert restores(nodes, edges, pages, *limits)
    for alteration in ('branch', 'drop', 'reverse', 'source', 'duplicate', 'isolated'):
        bad = deepcopy(pages)
        edge = bad[0]['edges']['a']
        if alteration == 'branch':
            edge[2] = False
        elif alteration == 'drop':
            del bad[0]['edges']['a']
        elif alteration == 'reverse':
            edge[0], edge[1] = edge[1], edge[0]
        elif alteration == 'source':
            bad[0]['nodes']['n0'][2] += 1
        elif alteration == 'duplicate':
            bad.append(bad[0])
        else:
            del bad[-1]['nodes']['n37']
        assert not restores(nodes, edges, bad, *limits), alteration
try:
    split(nodes, edges, 1, 1)
except ValueError:
    pass
else:
    raise AssertionError('insufficient budget accepted')

with TemporaryDirectory(dir='/var/tmp') as tmp, redirect_stdout(StringIO()):
    base = Path(tmp)
    path = base / 'input.al'
    path.write_text('''a(x){ if 2 > x { return 1 } if x ≥ 3 { return 2 } }
b(x){ if x > 4 { return 1 } if x ≥ 6 { return 2 } return 0 }
c(x){ if x > 4 { return 1 } if 5 > x { return 2 } return 0 }
''')
    study(path, base / 'first')
    study(path, base / 'second')
    index = (base / 'first/index.md').read_text()
    assert '缺返回代表 [2]' in index and '遮蔽行 [2]' in index and '遮蔽行 [3]' in index
    for file in (base / 'first').iterdir():
        assert file.read_bytes() == (base / 'second' / file.name).read_bytes()
    orders = (root / 'examples/retry/cases/orders.al').read_text()
    path.write_text(orders.replace('次数 > 0', '次数 > 1'))
    study(path, base / 'mutant', orders=True)
    rejected = (base / 'mutant/index.md').read_text()
    assert '反例' in rejected and '未决：Retry' in rejected and '模型内通过' not in rejected
    study(path, base / 'unbound')
    unbound = (base / 'unbound/index.md').read_text()
    assert '未绑定订单政策' in unbound and '反例' not in unbound and '模型内通过' in unbound
    renamed = orders.replace('本月订单', '刷新').replace('当前月份', '设备号').replace('查询订单', '重取')
    renamed = renamed.replace('客户端.查询', '探头').replace('月份', '编号').replace('剩余次数', '余量')
    path.write_text('effect 探头(编号)\n' + renamed)
    study(path, base / 'other')
    other = (base / 'other/index.md').read_text()
    assert '模型内通过' in other and '未绑定订单政策' in other and '9 点、10 边' in other
    assert not (base / 'other/sequence.mmd').exists()
    path.write_text('''class Left(seed){ ask(delta){ return seed + delta } }
class Right(base){ total(change){ return change + base } }
class Noisy(n){ get(x){ r=审计.记(量=x) return n+x } }
class Partial(n){ get(x){ omit } }
''')
    study(path, base / 'foreign')
    lines = (base / 'foreign/index.md').read_text().splitlines()
    group, = [s for s in lines if '同职责候选' in s]
    assert 'Left@1、Right@2' in group and 'Noisy' not in group and 'Partial' not in group
    assert any('重复类未决' in s and 'Partial' in s for s in lines)
    study(here / 'cases.al', base / 'cases')
    findings = (base / 'cases/index.md').read_text()
    assert '余额账@1、用量账@9' in findings and '算余@52 → 截顶@59' in findings
    data = json.loads((base / 'cases/calls.json').read_text())
    assert len({v for p in data for v in p['nodes']}) == 33
    assert sum(len(p['edges']) for p in data) == 21
    assert all(len(p['nodes']) <= 8 and len(p['edges']) <= 12 for p in data)
print('3 budgets; 18 graph mutations rejected; deterministic export, fall-through, shadow, retry mutant, renamed and unbound controls: OK')
