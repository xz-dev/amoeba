# 复制一张图，是为了合并吗？

不是。`clone 副本 = 图` 让修改副本不会改到原图。之后要比较两个版本，还是只数一次相同的调用关系，由分析者另外选择。

## 删掉一条边试试

在仓库根目录运行。这里只需要 SDK、内核、出厂前端和 CLI，不需要 Mermaid。

```sh
export PYTHONPATH="$PWD/packages/sdk:$PWD/packages/core:$PWD/packages/frontend:$PWD/packages/tools:$PWD/packages/cli"
python3 -B -m amoeba_cli check examples/graph/analysis.al --root . --entry 演示
python3 -B -m amoeba_cli simulate examples/graph/analysis.al --root . --entry 演示 --scenario examples/reports/empty.json --json
```

[演示](analysis.al)把两张图接在汇合点 3 上。它由入口 1、2 合成，来源是两处入口的并集。边 12、13 都从 3 指向调用点 4，条件分别是成功和失败。先猜：只剪掉成功边，还能从哪些入口走到 4？

| 查哪个版本 | 入口 1 的路径（边号） | 入口 2 的路径（边号） |
|---|---|---|
| `result.原查` | 10、12 | 11、12 |
| `result.复查` | 10、13 | 11、13 |

两个入口都仍有结构路径。比较 `result.两版`，原图仍有四条边，副本只有三条。比较 `result.按号取并`，同一编号只数一次，12、13 仍是两条边。试把删除边号改为 10：入口 1 应消失，入口 2 仍可通过 11、12 到达。

## 换成自己的分析

[图集合库](../../packages/core/amoeba_core/graph.al)是普通 Amoeba 源码。`amoeba-core` 的 wheel 也包含 `amoeba_core/graph.al`。在仓外可把这份文件和分析稿放在自己的项目中，按两者位置改相对导入。分析函数和被分析程序分别解析、检查；二者可以同名。拿到分析数据不等于启动了被分析的程序。

- `构图` 接收顶点、边两条序列。`逆查` 从目标反向逐层找给定入口，每个可达入口交回一条正向路径，保留边号、条件、属性和来源。点号、边号各自唯一，允许自环和平行边。`有效=false` 不表示无人能到达。结果不证明所有条件可同时满足，也不枚举全部路径。
- `序列.接上(元素=值)` 返回一条新序列，元素仍是原引用。`筛选` 接收具名的 `保留(元素)`；`包含`、`并集`、`交集`、`差集` 使用给定的 `相同(甲, 乙)`。集合运算取先遇到的代表。只有在这次查询约定按编号识别同一条关系时才适合传 `同号`。要比较同一编号的条件变化，先用 `并列` 保留两个版号，不要先去重。
- 只求观察结果时不必 `clone`。要独立改写元素时才显式复制。`readonly` 冻结的元素不会因进入新序列而解冻。删边实验不回写被分析程序。

## 日报调用的函数会返回月报吗？

不会。上面的图是手工构造的；这里从已经绑定的程序取图。沿用上面的 `PYTHONPATH`，在仓库根运行：

```sh
python3 -B -m unittest discover -s tests/integration -p test_flow.py
python3 -B -m unittest discover -s tests/integration -p test_graph_reader.py
python3 -B -m unittest discover -s tests/integration -p test_assembly.py
python3 -B -m unittest discover -s tests/integration -p test_report_budgets.py
```

[调用与返回](../../tests/integration/test_flow.py)把日报和月报接到同一个[查询循环](../retry/cases/orders.al)，在试验副本中把两处预算都写成 3。给 `amoeba_core.flow.program_flow` 传同一份 `Analysis` 和入口列表 `['日报', '月报']`。先看 `version`，再看两张 SDK 图：

- `calls` 回答谁引用哪个定义。沿 `argument`、`binds` 从每个调用点取实参位置和形参键。同一个预算形参收到两个 `3`，来源却是两处可以独立修改的实参。仅凭数字无法判断各自的业务理由。[预算复核](../../tests/integration/test_report_budgets.py)从这两处回到[原委托](../../docs/amoeba-v1-design.md#981-一次不用问人的修改)：只把月报的超时重试从三次降为一次，日报不动，仍查原月份。日报的 81 行是保持项。按位置只改月报，162 行相符；两处一起改，日报以两次超时开头的 9 行都错。没有原题时只能报告位置。
- `control` 回答执行到这里之后可能去哪。`control_points` 和 `control_edges` 分别按点号、边号索引。沿 `return` 到 `resume` 时，返回点 `context` 末尾的调用必须是恢复点的 `site`。两个调用者分别展开，不共用一个无条件出口。
- `users('event', site=调用点)` 只查经过该位置的事件；换成 `return` 或 `failure` 查返回和失败出口。`omit` 是 `unknown` 终点，可回查但不当成失败或正常返回。`definition` 可以指定同一分析里的定义对象。`entry`、`context`、`span` 分别说明从哪进来、经过哪些调用、原文在哪里。递归引用会停止展开，未知摘要不保证正常返回。

[装配依赖](../../tests/integration/test_assembly.py)回答另一个问题。给 `amoeba_core.assembly.assembly_graph` 传已绑定的[装配程序](../reports/module_wiring.al)和入口 `装配` 或 `月报换源`。沿 `graph` 的边从使用方查依赖方，按编号在 `vertices`、`edges` 中查名字、关系种类和原文位置。`capture` 表示操作捕获的引用，`constructs` 关联构造结果与定义。共享版本两方都引用实时客户端；换源后只有月报引用历史客户端。依赖边不表示哪个报表先执行。

要自己写查询，打开 [read_flow.al](read_flow.al)。入口 `查上游(图, 入口类, 目标类)` 接受整张控制流图，通过 `点.属性.类别` 找入口和目标，再逐个逆查。宿主只传图和类别码，例如 `flow.POINT_KINDS.index('entry')` 和 `flow.POINT_KINDS.index('event')`。改查 `unknown` 看未决处，改查 `failure` 看失败出口。`边.属性.类别` 查 `flow.EDGE_KINDS`。装配图用 `assembly` 自己的两张表。不要把类别码与图中点号、边号或分支条件混为一谈。见[交换入口顺序的测试](../../tests/integration/test_graph_reader.py)。

这两种分析都不启动业务程序。装配图只追踪可辨明的直线装配与最终引用，`unknown` 中的动态调用、实例身份和资源缺口需要另查。有独立的资源约定时才传 `resources`，以构造调用的 `Span` 指定资源标识，适用于该位置的所有上下文。不同构造位置不证明连接池互相隔离。结构可达也不等于实际发生过。

## 只看日报这一次查询，会漏掉什么？

先猜：图里会有重试回边，但日报传入的重试预算是 0。回边说明算法里有循环，不说明这次会重试。沿用上面的 `PYTHONPATH`，从[日报文件](../retry/daily.al)开始：

```sh
python3 -B - <<'PY'
from pathlib import Path
from amoeba_core.flow import program_flow
from amoeba_core.selection import control_view
from amoeba_session import capture

snapshot = capture(Path('examples/retry/daily.al'), externals=['客户端.查询'], timeout_field='超时')
info = snapshot.analysis()
assert not info.diagnostics
flow = program_flow(info, info.program.functions)
call, = (i for i, p in enumerate(flow.control_points)
         if p.entry.name == '日报' and p.kind == 'call' and not p.context)
for boxes in [(), (call,)]:
    view = control_view(flow, call=call, black_boxes=boxes)
    print(len(view.graph.vertices), len(view.graph.edges),
          [e.id for e in view.graph.edges if flow.control_edges[e.id] == 'back'])
    print([(b.direction, b.edge.id, b.other) for b in view.boundary])
PY
```

展开得到 21 点、22 边、一条回边。另有一条进、一条出。把这次调用留作黑盒，只剩调用点和恢复点，四条边界引用。两点之间没有凭空补一条边。`in`、`out` 相对选区内的点；`other` 是另一端的原点号。沿 `edge` 查原边号、方向、条件及来源索引，用 `view.graph.sources` 读原位置。

- `snapshot.analysis()` 读当前文件及其显式导入。这里把每个函数当作一个分析入口，包含没有调用者的函数。`control_view(flow)` 只看这份 `flow`。要同时载入两个报表，再验证只选日报不会带入月报，运行[导入对照](../../tests/integration/test_selection.py)。
- `entry` 和 `call` 取本图的具体点号，`module` 取原文的 `span.source`。`amoeba_frontend.steps(text, source)` 按原文顺序给出标题和同块连续语句的两个 `Span`，将后者传给 `step`。用同一快照的文本，改号后重新定位，不用标题编号当身份。空标题不占用后一个块的语句。
- 任意 SDK 图可用 `amoeba_core.selection.project(graph, version=版本, relation=边义, ...)`。`vertices`、`edges` 指定点号、边号，`edge_types` 限定边的 `类别`。`root` 配 `depth` 按有向边数计，0 只看根。`path=(甲, 乙)` 取从甲能到、又能到乙的部分，含沿途环。筛选条件取交集；沿边展开时不穿过 `black_boxes`。见[平行边和双向边界](../../tests/consumer/test_selection.py)。

保留 `version`、`relation`、`selection`、`boundary` 和 `gaps`。空选区、没有跨界边或未列出缺口都不能证明全项目没有别的路径。问所有报表是否都经过客户端，要另查含全部入口的依赖图。

## 分页后，从哪一页接着读？

把[装配](../reports/module_wiring.al)的依赖图和[日报](../retry/daily.al)的一次调用导到同一个新目录。两份原件各有版本，图中相同的点号不表示同一个对象。从源码运行时先准备[流程图编写库](../../tests/toolchain/mermaid/README.md#编写流程图)。沿用前面的 `PYTHONPATH`，再加 Mermaid 后端；生成文本不用启动浏览器。

```sh
export PYTHONPATH="$PYTHONPATH:$PWD/packages/mermaid"
work=$(mktemp -d /var/tmp/amoeba-graphs.XXXXXXXX)
python3 -B examples/graph/export.py "$work/graphs"
less "$work/graphs/index.md"
```

先查 `architecture`。日报和月报各有一条 `capture` 指向实时订单，另一条 `resource` 指向样例指定的实时源。这里的边没有执行先后。再看 `control`。点 2 是日报的调用，沿它的索引找到边 2 进入查询。沿 `back` 找循环，沿边 23 回到点 22，在另一页接着读边 24。编号只适用于本版；源位置是从 0 起算的字符半开区间。

[导出示例](export.py)用 `Diagram` 指明图种、标题、选区和边义，按职责或函数提供 `groups`。每条实边只放在一页，端点在相邻页重复时仍用原编号。索引按图种列出各页，从重复点能反查每页的相关边。带箭头的虚线是选区边界，不是另一页上的业务动作。

想把日报放在一页，先算它有 21 点、22 边，另有两个边界引用。每个引用另算一个点和一条边。只给这张局部图传 `budget=(23, 24)` 就够了：

```sh
python3 -B - "$work/daily" <<'PY'
import runpy, sys
from pathlib import Path
from amoeba_mermaid.pages import render_page
from amoeba_pages import export

_, daily = runpy.run_path('examples/graph/export.py')['diagrams']()
export(Path(sys.argv[1]), [daily], render=render_page, budget=(23, 24))
PY
```

`amoeba_core.pagination.paginate(view)` 不依赖渲染器。默认每页至多 20 点、32 边；`budget=None` 关闭分页，不改变选区。若预算连一条关系和端点都放不下，改大预算再试，不能删边。重导要换一个新目录。见[预算对照](../../tests/consumer/test_pagination.py)、[导航核对](../../tests/integration/test_pages.py)和[真实导出](../../packages/mermaid/tests/test_export.py)。

## 分开画以后，环还在吗？

三条边 `0 → 1`、`1 → 2`、`2 → 0` 按默认预算只占一页。用 `pages = paginate(view, budget=(2, 1))` 限制每页两个点、一条边，就能得到三张各自无环的图。用 `amoeba_core.pagination.reassemble(view, reversed(pages))` 按原身份重组，再用 `prove` 查 `order`，结果仍是 `cycle`。传入原来的 `view` 做核对，不能用各页自己推断哪些边本来就该有。

[重组对照](../../tests/consumer/test_reassembly.py)检查版本、关系、选区、缺口、点、边、属性及来源。导航端点可以在多页重复，一条程序边不能重复。缺页导致漏掉原边、方向被翻转或把布尔属性误抄成数字，都会拒绝。这里重组的是带身份的内存页，不是从图片还原程序。[导出文件对照](../../packages/mermaid/tests/test_reassembly.py)另用 `mermaid-graph` 读取 `.mmd`，按手列清单核对方向、条件和索引；删掉失败边或截断索引都应被发现。

给 `Diagram` 加 `comparisons=((候选边, '有限同答'),)`，两端必须在选区内，使用本图来源表和未占用的边号。**无箭头虚线**表示候选对照；**带箭头虚线**表示边界。两者都计入展示预算，都不能给程序增加路径。用 `dataclasses.replace(diagram, comparisons=())` 撤回对照，再导出核对原文件。见[同页并不连通](../../tests/integration/test_comparisons.py)。

## 两个 3 折叠成一行，还能只改月报吗？

能，前提是还保留两个调用处。用[双报表复核](../../tests/integration/test_report_budgets.py)里的副本，两处都从 3 开始。不要改[原日报](../retry/daily.al)的零预算。运行：

```sh
python3 -B -m unittest discover -s tests/integration -p test_graph_edit.py
python3 -B -m unittest discover -s tests/integration -p test_report_budgets.py
```

1. `amoeba_graph_edit.fold_bindings(snapshot, ('日报', '月报'))` 按被调定义和形参归行。找到 `查询订单` 的 `超时最多重试`，从 `row.actuals` 核对两个调用者、键和位置。改图副本的边不改变程序。
2. 从该行选出月报的实参 `point`。用 `draft = preview(snapshot, row, [(point, 1)])` 查看 `draft.diff`。当前只支持在固定主文件中改一处静态绑定的具名整数字面量。只有图、标题、同值或不完整的行时，退回原件重新定位。
3. 决定采用后调用 `revised = adopt(snapshot, draft)`，重新解析和检查新快照。它不覆盖磁盘原件，不迁移旧运行，也不证明行为正确。用新快照的主文件内容重放原题。日报与月报各 81 行都应相符；两处一起改会让日报错 9 行。

若提取后只有公共查询中的一个预算 `b`，日报要 `b = 3`，月报要 `b = 1`。只许改这个值就没有共同解。不能给两次运行各换一稿，也不能擅自添加参数。

## 月报换了客户端，原来的选择还跟谁？

读[查指认](references.al)，用[换线对照](../../tests/integration/test_references_graph.py)试三次。最初共用 A；保留日报的 A，把月报改接 B；再加同定义的 C。按原实例仍选 A，按月报角色选 B，按定义选 A、B、C。月报再次改接 C 时，只有按角色的结果从 B 移到 C。

样例另给原实例在本版的对应、报表角色、构造结果独立和在用全集。不靠同名或扫描顺序猜这些前提。交换代号时，输入依据也随对象移动；反转排版则不动依据。没有唯一对应就交回候选，不替人选第一个。

## 甲改对了，乙还剩多少？

[账户原件](accounts.al)中甲乙各 5。只把甲的扣款从 0 改到 3，先猜能否仅凭甲读回 2 就判定写回正确。沿用本页开头的 `PYTHONPATH`，不需要装 Mermaid：

```sh
python3 -B -m unittest discover -s tests/integration -p test_accounts.py
python3 -B -m unittest discover -s tests/integration -p test_account_histories.py
```

[写回复核](../../tests/integration/test_accounts.py)从[原题](accounts.json)恢复隐藏的保持项。`甲` 只查读回 2。`同一历史` 在一次运行中先记录 `重读甲(余额=2)`，再返回乙的 5。`乙` 还与原版比余额；不要求甲的读数与改前相同。连写两户会读到乙为 2，必须拒绝。若漏查乙或停在 `omit`，且还没观察到反例，则报未决。若先记录了错误的 `重读甲(余额=5)` 再遇到 `omit`，乙的余额仍未知，但事件已经推翻改稿。这里的 `重读甲` 是模拟探针，没有真实扣款。

[同一段历史](histories.al)分别用余额和已用量记账。顶点按请求先后排列，`乙户` 选账户，`金额=0` 表示读。核每步回复、是否写入和每户的 `剩余 + 已用 = 额度`。共用扣款算法时，两户的状态仍可分开；若让乙也指向甲的槽，扣甲 3 就会改到乙。

再让甲的两次扣 4 都先读到 5，各自写回 1，乙也扣 4。末值 `(1, 1)` 看起来正确，但甲不可能两次都成功。[交错对照](../../tests/integration/test_account_histories.py)只枚举三次调用各自先读后答的 90 种完成历史。逐个尊重已有的先后次序，60 种找不到串行解释。这个比例不是线上故障概率。

## 后一段能补回前一段没查的通知吗？

不能。[核两段](layers.al)把同一条路径的前后两段排在一起。先核中间版本、单位和输入，再查上一段的输出是否确实传给下一段。两段都保留金额，但只有后一段核过通知时，可以只回答金额问题，不能证明通知次数不变。若已经观察到通知丢失，其他行的缺口也不能抹掉反例。

```sh
python3 -B -m unittest discover -s tests/integration -p test_layer_evidence.py
```

[对照](../../tests/integration/test_layer_evidence.py)使用有限样例数据，宿主独立固定版本与单位的编号。通知只比较次数，不查顺序或收件人。只核已完成路径时，要另列未完成项。若还要求最终完成，本例假定待办有限、不再新增、保证轮到；缺这些依据就不能由已完成样本推出进展。

试把队列的原号 0、2 都换成除以 2 的余数。现在只有两队，两者都走 0。扩到四队后，原号 2 应走 2，提前丢掉原号的版本却仍走 0。共享取余算法不等于可以共享同一份输入。

## 提前知道下一项，能证明一直可改吗？

[两槽模型](maintenance.al)里，`0` 表示自由，`1` 只许改日报，`2` 只许改月报。`可选` 查本次请求能选哪些后继。`查清单` 按顶点的 `请求` 属性依次查一份已知计划。每次改完先锁定一个槽，知道下一项就能先选对。长度 0 到 6 的 127 份计划都能完成。

`查持续` 问的是另一件事。先删掉接不住相反请求的两个单槽，再删掉无法安全选择后继的自由槽。剩余数 `3 → 1 → 0`。把 `保持自由` 设为真，稳定集合里还有自由槽。这里只核有限、完全可见的逐轮选择，不保证最终完成。

```sh
python3 -B -m unittest discover -s tests/integration -p test_maintenance.py
python3 -B -m unittest discover -s tests/integration -p test_independent_edits.py
```

再看[独改反例](../../tests/integration/test_independent_edits.py)。把[原件](../../docs/reports/12-structure-discovery/workshop.al)里的 `x + y + y` 改为调用 `拼接(v=y,w=x)`，两个入口在 `0…6` 的 343 组三元组上仍然同答。随后两稿都只改 `倍`，让它多加 1。共享稿的 `原来` 本应保持，却在 343 组里全部多了 1。第一个反例 `(0,0,0)` 的答案从 0 变成 1。若要求能独改，就撤回这条新增的依赖。这是已知改稿的复核，不是发现器自己找到了它。

## 不给函数名，能先找到哪两处值得比较？

把下面的小稿存到仓库外的 `sample.al`。每箱件数相同，整箱只有两箱。先猜：哪两种算法算出相同的出库数？哪一处只共享了里面的一步？

```text
effect 留痕(数)

总量(散件,每箱) { return 散件 + 每箱 + 每箱 }
装车(箱内,零散) { return 零散 + 两份(每份=箱内) }
两份(每份) { return 每份 + 每份 }
含样品(数量,零头) { return (数量 + 数量) + 零头 + 1 }

转发(原数) { return 记账(数=原数) }
记账(数) { return 数 + 1 }

class 分栏() {
    左 = 0
    右 = 0
    增左(数) { this.左 = this.左 + 数 return this.左 }
    增右(数) { this.右 = this.右 + 数 return this.右 }
}
```

在仓库根目录，沿用本页开头的 `PYTHONPATH`。把 `draft` 设为小稿的路径。用[单稿命令](discover.py)留一张卡，不需要 Mermaid：

```sh
out=$(mktemp -d /var/tmp/amoeba-card.XXXXXXXX)
python3 -B examples/graph/discover.py "$draft" --domain 0 1 2 --streams S --budget 100000 > "$out/card.json"
```

先看 `source`，用原文件的字节摘要核版本。`span` 是解码后原文的字符范围，从 0 开始，不含末端，不先改换行。保留原文件和卡片，换个进程按 `finite.domain`、`streams`、`budget`、`steps` 重跑。比较时核对 `runtime` 和 `tool_sha256`；工具或原文变了，另存一张卡。

按下面的顺序读卡。每次只改一处副本，重跑同一条命令，换个文件名存结果。

1. `finite.matches` 的 `left`、`right` 是 `finite.parts` 的零基下标。`mapping` 从右键指向左键。`总量` 和 `装车` 的对应是 `箱内 → 每箱`、`零散 → 散件`，九行都用这一套。`含样品` 里面的 `数量 + 数量` 和 `两份` 同答，整个入口却多算了一件。看清 `kind` 是入口 `entry` 还是局部 `fragment`。例如 `总量` 对上了 `含样品` 的 `(数量 + 数量) + 零头`，沿这条匹配的 `outer.difference` 回到外层：全零时答 0 和 1。若局部只约束了部分键，反例只否决展示的那套完整对应。`not_compared` 表示外层参数数目不同；`no_counterexample` 不排除缺口。
2. 在 `装车` 的返回前加 `if 箱内 > 1 { return 0 }`。查 `finite.differences`：散件 0、每箱 2 时，`总量` 答 4，`装车` 答 0。另从原稿出发，只加 `回执 = 留痕(数=箱内)`。这次全零输入就能分开：两边都答 0，只有一边消耗了模拟响应 `S`。这不是外部命中。
3. `static.forward` 指出 `转发` 原样转交，`static.regions` 列出只有一个已知直接使用者的阅读范围。在末尾加 `另一笔(x) { return 记账(数=x) }`，`转发` 的写法没变，但 `记账` 不再由它独用。查 `static.definitions` 的 `users` 找回两处调用。不能据此删除公开接口。
4. `static.classes` 把 `增左`、`增右` 分成两组。在 `增右` 开头加 `this.左 = 1`，共写让它们连在一起。共读一个配置值不会产生这种联系。检查方法自己的 `sites` 和类的 `gaps`。例如，交还绑定方法后，调用者能通过 `readonly` 冻结它捕获的接收者。遇到这类未展开的联系，保留读写记录，不给拆分建议。即使分组成立，也不能据此复制存储或拆开部署。

[静态分析](../../packages/core/amoeba_core/boundaries.py)的 `exits` 从返回、写入、事件、失败和未知出口回查。`point`、`inputs`、`data` 都指向同卡 `points`，可沿 `predecessors`、`guard_data` 查来源。`context` 是到这里的调用位置。控制前驱可能来自走不到的分支，不能算作实际执行。

[有限观察](../../packages/core/amoeba_core/discovery.py)只比较不同定义下参数数目相同的对象。取直线单赋值前缀中依赖参数的计算或调用，带回所需的局部定义，单独观察。它不保证外层会走到那里。每个参数分别取输入域里的值，对每套固定键对应、每行输入、每个响应串查一次。每对比一行计 1，每次新模拟另计 1。把预算降到 `4`，本例只花 3，余下 1 不够核下一行。查 `spent`、`checked` 和 `gaps`，不要把没有提名读成没有重复。`skipped_slices` 记录因局部定义或动态调用而未抽片的宿主，仍可比较整个入口。首个分歧或缺证的 `simulation_spans` 分列两边已消费的事件和停止位置。同一处事件被多次调用时，从 `event_contexts` 和 `stop_context` 查各自的入口和调用位置。位置本身不参与同答判断。`--steps` 限制每次模拟步数，不限制静态分析耗时。只用无导入、无文件变量的小稿。

`differences` 为每套已查出分歧的对应保留第一条反例。不要只看第一套：键对应错了也会让两边答得不同。即使返回值仍未知，已观察到的不同事件也能推翻某套对应。只看见操作名时，不能确认两个方法行为相同。

可选：安装 [Mermaid 后端及编写库](../../tests/toolchain/mermaid/README.md)，从源码运行还需 `export PYTHONPATH="$PYTHONPATH:$PWD/packages/mermaid"`。在命令末尾加 `--pages "$out/pages"`，打开新目录里的 `index.md`。实线只画顶层直接调用，虚线按报告下标对照整个入口，不把局部同答画成整段同答。用 `diagram(card, compare=False)` 撤去对照，真实图和可达性不变。见[图层测试](../../tests/integration/test_discovery_card.py)。

## 两处都像翻倍，为什么要分别试改？

[原稿](../../docs/reports/12-structure-discovery/caller.al)有两处加法：`本` 算 `x + x`，`上游` 算 `y + y` 再交给 `本`。`候` 通常也翻倍，但输入 6 时返回 0。先用 `0、1、2` 找候选，猜哪一处替换会让上游输入 3 时答错。

沿用本页开头的 `PYTHONPATH`，从仓库根目录运行[副本对照](trials.py)：

```sh
python3 -B examples/graph/trials.py
```

| 从原件只改这一处 | 谁能区分 | 原答 | 改答 |
|---|---|---:|---:|
| `本` 中的 `x + x` 换成 `候(a=x)` | `上游` 输入 3，把 6 送给 `本` | 13 | 1 |
| `上游` 中的 `y + y` 换成 `候(a=y)` | 输入 3 仍答 13；输入 6 才分开 | 25 | 1 |
| 两参例中 `x + 0` 换成 `特殊(数=x)` | `a` 输入 `(6,7)`，第一项从 6 变 0 | 13 | 7 |

第一份稿失败后不要接着改第二处。对比前两份的 `baseline` 和 `snapshot`：基线相同，试稿不同。第三份是[例子里另写的两参小稿](trials.py)，不是 `caller.al` 的执行结果。三项都是已知反例，应逐份撤回。只查第二份的上游 3 就耗尽预算时，证据还不够。

[试改接口](../../packages/cli/amoeba_trial.py)的 `Question` 由题主提供，固定 `capture` 得到的快照、`Case` 元组和预算。`Edit` 只有顶层函数名、唯一选中的原文和替换文字。`trial(question, edit)` 返回报告，不向磁盘写回。`trial(question, None)` 以不改稿为对照。限无导入、无文件变量的单稿，只改没有嵌套声明的普通函数体；实参是布尔值或自然数，模拟响应串由题主给出。

- `diff` 给出原文差异。`added`、`removed` 给出顶层直接调用的增删及位置。由改处、增删边的两端和保持项反查各版的使用者，合在 `required`。完整报告另有分版本的 `users` 和每次复核的 `rows`。题面还列了不在影响范围内的出口，也要核对。
- `first_difference` 指向首个反例，`current` 查今天，`followup` 查下一次。单看 `gaps` 不能判定未决：已有分歧时先撤回。`missing_case` 是原题缺必要入口的输入，`budget` 是有用例但还没核完。每阶段每个情境占一行；每次模拟另有 `steps` 上限。
- `forward` 让 `另一侧` 绕经 `转交` 再调用 `拼接`。有限观察相符，但没有已知收益，保留原状。`shared` 让 `原来` 也用 `拼接`，今天同答；明天两版都只改 `倍`，`原来(x=1,y=2,z=3)` 却从 8 变为 9。查 `preserve` 指定的保持入口时，也要对照独改之前的原件。

`finite` 只表示所列观察一致，不是业务正确或获准采用。有独立要求时，另用[原题复核](../../skills/amoeba/references/replay.md)。

## 删掉前面一步，谁会答错？

[原件](../../docs/reports/12-structure-discovery/limits.al)里有三种计数器。先看 `延后`：`推进` 每次把次数加一，`查看` 只在次数大于一时才改变回复。只查两步，能断言两种操作互不影响吗？

沿用本页开头的 `PYTHONPATH`，运行[历史与分工](partition.py)：

```sh
python3 -B examples/graph/partition.py
```

每次调用都带一个参数，取 1 或 2。每条历史从新对象开始；同一条历史里的操作共用这个对象。保留末次操作，删掉前面一次调用，其他调用的顺序和参数不动。比较删前删后的末次回复。

| 对象 | 历史范围 | 能判断什么 |
|---|---|---|
| `延后` | 至两步共 20 条 | 只问这些回复时，`推进` 和 `查看` 可分开回答 |
| `延后` | 至三步共 84 条 | 推进两次再查看，参数都为 1 时答 2。删一次推进后答 1，撤回原分组 |
| `共用计数` | 至三步共 84 条 | 甲乙都读旧值再加一，回复却不依赖计数。能分开答，不等于能复制状态 |
| `纯共写` | 至三步共 84 条 | 两个方法只写不读，回复仍可分。谁拥有这个字段仍要决定 |
| `消费计数` | 至三步共 258 条 | 加入读取者，甲和乙各自都能改变读取的答案 |

`纯共写` 是[示例脚本](partition.py)在快照副本里追加的对照。`sha256` 指向未追加的原件。`histories` 下的 `reads`、`writes` 和 `shared_writers` 来自静态分析。`depths` 下的 `witnesses` 来自模拟表，`index` 从零开始，`word` 和 `shorter` 分别是删前、删后。给每组只看组内操作，再逐行查能否答对。只有在同一初态、确定执行、所有短历史齐全且删后仍合法时，才给出不用组间通信就能回答这些问题的最细分组。

换自己的表时，给 [`separate`](../../packages/core/amoeba_core/histories.py) 传非空命令元组、最大长度和末次答复字典。每条命令是 `(方法名, 自然数参数)`，字典键是命令元组，答复是整数或布尔值，`None` 表示未知。`observable` 和 `deletable` 分别陈述能否观察、能否删步，不会替你取得权限。`budget` 按枚举的历史行数计，不含表的输入校验和取得观测值的代价。缺行、禁删或预算耗尽时查 `gaps`；已有见证仍能反驳某种分组，没有见证不能当作可分。

## 多一位使用者，消息还够用吗？

上面同一条命令的 `messages.queues` 先看队列。发送者知道标识为 0、1 或缺失。当前核固定为 1。一位使用者在缺标识时选当前核，另一位选 0。单独服务各自都只要两个标记；同时回答两人，三种输入分别要答 `(0,0)`、`(1,1)` 和 `(1,0)`，必须给三个标记，定长要两位。**缺标识是一个已知情境，缺观察不是。**

再看 `messages.four`。每个输入 `a,b,c,d` 取 0、1、2。记 `p(x)=max(0,x)`，`F=p(a−b)+p(c−d)`，`G=p(a−c)+p(b−d)`。按不同使用者重建表，再用每一棵并列最优树从叶到根重放全部 81 行。

| 使用者要的答案 | 内部总位数 | 最优分工 | 实际重放 |
|---|---:|---|---:|
| F | 4 | `ab / cd` | 81 |
| G | 4 | `ac / bd` | 81 |
| 同时要 F 和 G | 8 | 上面两种及 `ad / bc` | 243 |
| F 和审计值 `a+c` | 6 | `ab / cd` | 81 |

原理是把某组输入放在行上，其余输入放在列上。只要有一列答得不同，就不能共用行号。以下示例只需 SDK 与内核：

```sh
python3 -B - <<'PY'
from itertools import product
from amoeba_core.messages import factor, replay

domains = ((0, 1),) * 3
table = {row: sum(row) % 2 for row in product(*domains)}
report = factor(domains, table, observable=True, budget=104)
assert (report['bits'], report['count']) == (1, 3)
for rank in range(report['count']):
    for row, answer in table.items():
        assert replay(report, row, rank) == answer
PY
```

[`factor`](../../packages/core/amoeba_core/messages.py) 从独立给定的 2 至 8 个轴域检查完整性，不从已交来的行猜域。轴值是互异整数，每格给一个确定的整数、布尔值或联合答复元组。`cuts` 的 `axes` 从零编号；`labels` 是不同整行数，`bits` 是表示这些标记需要的位数，`codes` 按对应轴的乘积顺序排列。`nodes` 与 `cuts` 同序，最后再加根。`choices` 列出并列二分与各自的转移表。`replay` 用本次生成的报告重建答案，不认证外来的报告。

只比较每轴恰用一次的二叉树。每个非根内部节点只向上发一次定长消息，没有回问、旁路或其他共享状态。总价不计叶子原始输入和根答案，因此两叶树的总价为 0，不是说单向接口不用传标记。预算按校验、每个真子集和每个无序二分各预留一遍乘积行数。无权观察、预算不足、表不完整或有未知格子时，不给最小值。位数不代表实际开销、可维护性或访问权。见[端到端断言](../../tests/integration/test_partition.py)。

## 残图和证书都没错，为什么还要拒绝？

看两个入口回到同一处后的一对平行边。删掉边 43，只剩 42，边 42 就成了必经边。这份证书在残图上成立，在原图上却是错的。先按原件固定点、边、版本和问题，再接收对方给的证书。仓库根目录只需 SDK 和内核：

```sh
PYTHONPATH="$PWD/packages/sdk:$PWD/packages/core" python3 -B - <<'PY'
from dataclasses import replace
from amoeba_sdk import Edge, Graph, Span, Vertex
from amoeba_core.structure import Query, prove
from amoeba_core.verify_structure import verify

# 每行是一条独立编号的边；用行在这份原件中的字符范围定位。
text = '入口甲到分流\n入口乙到分流\n分流到出口：条件一\n分流到出口：条件二\n'
rows = text.splitlines(keepends=True)
offsets = [len(''.join(rows[:i])) for i in range(5)]
sources = tuple(Span('手写依赖', a, b) for a, b in zip(offsets, offsets[1:]))
graph = Graph((Vertex(1, (0,)), Vertex(2, (1,)), Vertex(3, (0, 1)), Vertex(4, (2, 3))),
              (Edge(40, 1, 3, 0, (0,)), Edge(41, 2, 3, 0, (1,)),
               Edge(42, 3, 4, 1, (2,)), Edge(43, 3, 4, 2, (3,))), sources)
original = Query(graph, '手稿一', '依赖', '两个入口的四条边', 'mandatory_edge',
                 entries=(1, 2), target=4, cut=42, assumptions=('只查结构，不求条件',))
answer = prove(original)
assert answer.status == 'bypass' and answer.path == (40, 43)
assert verify(original, answer)
partial = replace(original, graph=replace(graph, edges=graph.edges[:-1]))
claim = prove(partial)
assert claim.status == 'mandatory' and set(claim.closed) == {1, 2, 3}
assert verify(partial, claim) and not verify(original, claim)
assert not verify(original, replace(claim, query=original))
print(answer.status, answer.path, claim.status, claim.closed)
PY
```

`verify(原题, 证书)` 不调用 `prove`。它逐项核对原图、范围及问题，再按边号验路径或检查集合封闭性。上例最后一项把原题贴回残图证书仍会失败：3 已在集合里，边 43 仍指向集合外的 4。若两边都漏了 43，就没有独立依据发现这条漏边。`verify` 返回真只表示证据支持这份报告，还要读 `status`。

- `path`：`reachable` 给正向边号，入口就是目标时路径可为空。`unreachable` 的 `closed` 必须含全部入口，排除目标，并包含集合内各点的全部后继。
- `mandatory_vertex`、`mandatory_edge`：先证原图可达，再只删 `cut` 指定的点及相邻边，或指定的一条边。`mandatory` 给原路径和删除后的封闭集合；`bypass` 给绕行路径。原本不可达单报 `unreachable`。
- `order`：不传入口或目标。`cycle` 给闭合的边号序列，自环只需一条边；`topological` 给出含孤点的全序，每条边都向前。
- `impact`：`routes` 为每个受影响的指定入口给一条到目标的正向路径。`closed` 反向对前驱封闭，用来核对没有漏报入口。见[两个调用者的返回](../../tests/integration/test_structure.py)。

缺入口、目标或待删对象时是 `unknown`。有不能排除的出口或调用上下文未核实，就写入 `gaps`。已有路径、绕行或环仍可查；不可达、必经、拓扑序及完整影响清单降为 `incomplete`，保留局部证据。`assumptions` 记录前提，不会自动验证。见[手写证书与伪证](../../tests/consumer/test_verify_structure.py)。

## 检查点必经，授权成功边也必经吗？

[付款小图](authorization.py)把授权检查记为点 1，付款为点 2。只删成功边 11，不删检查点，也不删相同端点的失败边。下面只需 SDK 和内核，无需渲染器：

```sh
PYTHONPATH="$PWD/packages/sdk:$PWD/packages/core" python3 -B examples/graph/authorization.py
```

| 图 | 证书 | 复核位置 |
|---|---|---|
| `normal` | `mandatory` | 原路 10、11。删 11 后，集合 `{0, 1, 3}` 含入口，对后继封闭，排除付款点 2。 |
| `failure` | `bypass` | 只改失败边 12 的终点，路径 10、12 仍能付款。检查点 1 仍必经。 |
| `unreachable` | `unreachable` | 删成功边以前，入口 0 就到不了付款。原图的封闭集合是 `{0}`。 |
| `missing` | `unknown` | 问题要求检查入口 0，图中却没有它。不能用空路径放行。 |

亲手试一次：在副本的 `query` 里把正常稿的 `Edge(12, 1, 3, 2, (6,))` 改为 `Edge(12, 1, 2, 2, (7,))`，再运行。正常稿也会给出绕行路径 `(10, 12)`。文件开头的中文清单用来定位；只改标签不会改变图。按打印的位置核对编号、方向和条件，再看[独立预期](../../tests/consumer/test_authorization.py)。

[用 Amoeba 再查一次](authorization.al)：`查授权(图, 入口集, 付款号, 成功边号)` 从入口集的顶点取编号，先查原图，再筛掉给定边号。用上面的完整 `PYTHONPATH` 运行 `python3 -B -m unittest discover -s tests/integration -p test_authorization.py`。[双入口对照](../../tests/integration/test_authorization.py)保留了到拒绝的边，另加失败到付款的边。原来的成功边和新增的失败边端点相同，删掉成功边后两个入口仍能绕行。

这份手写模型只验证所列路径。成功边由原题明确给定，不靠名称猜测。两种查询都不判断授权对象是否相同、授权是否过期，也没有执行付款。

## 没有直连，就没有绕行吗？

先从要求中取出职责和禁令，再选这一版中表示依赖的边。别把包含、调用次序或推测的对应混进来。下面的编号是这张图的点号，不是函数名。`完整` 是调用者对本题选区、实例身份和出口齐全的明确前提，图算法不会自己补齐它。

- `查依赖(图, 入口, 目标, 完整)` 交回全部 `直连` 边和一条可达 `路径`。没有直连仍可能有间接路径。只有 `有效` 且前提齐全时，才读 `无直连` 和 `不可达` 作排除结论。
- `查中介(图, 入口, 目标, 中介号, 完整)` 先找原路径，再从副本去掉给定的中介实例及其相邻边。`绕行` 保留剩余路径的原边号、条件和来源。`必经` 表示所有原路径都至少经过列表中的一个实例，不是每个实例都必经。

试画 `1 → 2 → 5` 和 `1 → 3 → 4 → 5`。禁止 1 直连 5，两条路都符合。若只允许经过 2，后一路就是反例；允许经过 2 或 3，删掉两者后不再有路。若原本就到不了 5，不能宣称中介必经。把 `完整` 改为 `false`，已找到的违规路径仍在，空结果不再证明没有绕行。见[架构查询对照](../../tests/integration/test_architecture.py)。

## 月报经过客户端，为什么还是错的？

[报表职责](reports.al)是独立的普通分析程序。规定日报只去实时源、月报只去历史源。两者都不得直连，两种客户端实例都可以当中介。用[报表装配](../reports/module_wiring.al)的最终绑定试三稿：

| 观察图 | 禁止直连 | 至少经过一个获准实例 | 目的地 |
|---|---|---|---|
| 月报换源后 | 符合 | 符合 | 两者都正确 |
| 在图副本增加日报直达实时源的边 | 日报违反 | 日报绕行 | 仍是实时源 |
| 只把月报改接实时客户端 | 符合 | 符合 | 月报走错源 |

```sh
python3 -B -m unittest discover -s tests/integration -p test_architecture.py
python3 -B -m unittest discover -s tests/integration -p test_report_architecture.py
```

[装配对照](../../tests/integration/test_report_architecture.py)按独立约定把构造调用中的源编号 1、2 分别对应实时源和历史源。只取最终捕获和资源依赖，保留原边号。按本版唯一定位的角色传入六个点号；两客户端共用定义，但不是同一个点。`查报表` 分别交回正源、错源的路径及删去中介后的绕行路径。

表中肯定结论另假定两个构造结果独立，范围内没有漏掉其他访问路径。撤掉这个前提，传 `完整=false`，就只能报告找到的路径与缺口。`有效=false` 表示输入无法支持检查；`目的地正确=false` 也可能是依据不足，先看 `错源.依赖.路径`。这些结论不涉及真实连接池、运行次序或请求次数。另见[用自身包图查插件依赖](../../self/README.md#内核能否经另一个包依赖插件)。

## 谁改了发出去的金额？

先写下预测：`单` 的金额是 3。函数原样交还 `单`，把结果记作 `别`。通过 `旧` 改金额为 7，再重绑 `单`，让它指向金额 9 的新记录。只改 `旧` 的绑定方式：

| 绑定方式 | 重绑前读 `单.金额` | 重绑后读 `单.金额` | 重绑后读 `旧.金额` |
|---|---:|---:|---:|
| `旧 = 别` | 7 | 9 | 7 |
| `clone 旧 = 别` | 3 | 9 | 7 |

用 `amoeba_core.dataflow.data_flow(analysis, '查')` 取图，或传入多个入口。`view.version` 指明被分析版本，`view.graph` 的方向是来源到使用处。按点号查 `view.points`，按边号查 `view.edge_kinds`。在 Amoeba 里读 `属性.类别`，分别用 `dataflow.POINT_KINDS` 和 `dataflow.EDGE_KINDS` 解码。

从读的位置逆查 `reads`，经过调用时按 `returns` 和 `binds` 对照调用点、形参和实参。`alias` 表示引用传递，`may_alias` 提醒可能共享；`clone` 保留数据来处，不把原件后续写入带到副本。若中间有黑盒，检查 `may_write`，同时保留原写入。多条来源表示需要分辨的可能性，不是写入次数。见[数据流回归](../../tests/integration/test_dataflow.py)与[模拟中的字段读数](../../tests/integration/test_module_state.py)。

再分开两个时点：`盒.做(k=换(盒=盒, 新=空))` 在求实参前就选好了原来的 `做`。把 `换` 提到前一条语句才会用新方法。相反，外部操作收到的整条记录要在实参全部求完后看；后一个实参能改掉前一个实参所指的字段。先后发送同一记录，分别从两次发送的位置查写入，不把后写连到第一次发送。

这张图合并分支和循环内同一处产生的多个对象。它保留可能来源，不解路径条件。已知对象被冻结后，对它的写入不是新来源。冻结只发生在某条分支时，仍要查其余分支。遇到 `unknown`，从该点的 `reason` 和 `span` 查边界，不能把缺边当作隔离的证据。

[查上游](read_flow.al)也能读数据图。把入口类别设为实参，把目标类别设为返回点。下面刻意颠倒两个具名实参的顺序。先猜两个返回点各能追到哪一项，再在仓库根目录执行：

```sh
python3 -B - <<'PY'
from pathlib import Path
from amoeba_core import analyze, simulate
from amoeba_core.dataflow import data_flow, POINT_KINDS
from amoeba_frontend import parse
from amoeba_sdk import Environment
from amoeba_session import capture

program, errors = parse('选(甲,乙){return 乙} 查(){return 选(乙=9,甲=8)}', '选.al')
assert not errors
bound = analyze(program, Environment('示例一'))
assert not bound.diagnostics
view = data_flow(bound, '查')
reader = capture(Path('examples/graph/read_flow.al'), root=Path.cwd()).analysis('查上游')
args = (view.graph, POINT_KINDS.index('actual'), POINT_KINDS.index('return'))
run = simulate(reader, '查上游', args, ())
assert not run.error and not run.events
for row in run.result:
    witness, = row['上游']['见证']
    print(view.points[row['目标']].owner.name, view.points[witness['入口']].name,
          [view.edge_kinds[edge['编号']] for edge in witness['路径']])
PY
```

两个返回点都只依赖 `乙`。`查` 的路径比 `选` 多了 `returns`、`operand` 两步。把 `选` 中的 `return 乙` 改为 `return 甲` 再试，两个结果都应指向 `甲`。

## 图上有关闭，资源就关了吗？

用[保留出口](../cleanup/close.al)和[提前返回](../cleanup/early.al)回答三个不同的问题。沿用上面的 `PYTHONPATH`，在仓库根运行：

```sh
python3 -B -m unittest discover -s tests/integration -p test_dataflow.py
python3 -B -m unittest discover -s tests/integration -p test_protocol.py
python3 -B -m unittest discover -s tests/integration -p test_evidence_graph.py
```

**可能走到哪里？** `amoeba_core.protocol.protocol_graph(analysis, '处理')` 保留控制状态、条件、失败与未决出口。读 `view.graph` 的边，用 `边.属性.原边` 回查 `view.flow.control`。两稿都有读取和关闭。按模拟协议，每个操作各有超时、成功、拒绝三条平行边。它们是备选结果，不是发了六次请求，也不保证每条路径可行。

**这次模拟走了多远？** `simulated_protocol(analysis, '处理', (), 'TS')` 单独运行一次模型。两稿都返回 1。原稿读取超时、关闭成功；提前返回稿只读取，剩一次成功响应。只给原稿一次超时，图里只有一条已消费的边，`view.simulation.next_request` 是 2，没有关闭结果。按边号在 `view.simulation.events` 查实参和位置。用 `MODES`、`OUTCOMES` 解释 `模式`、`结果`，用本图的 `view.operations` 解释 `操作`。编号 0 的操作或结果表示无此标签。不同图的操作编号不直接比较。

**哪个实现位置有证据？** 用[响应游标](../../self/response_cursor.json)练习。把 `amoeba_evidence.inspect` 的可信调查结果（非沿革）直接交给 `amoeba_evidence.evidence_graph`，不要拿任意 JSON 当报告。`view['graph']` 的 `类别` 按 `view['categories']` 取码。按点号查 `view['vertices']` 中的 `item`，按边号查 `view['edges']`。图的来源指向绑定报告条目，原件选区仍按 UTF-8 字节定位。

- `implementation_location` 从模型片段指向原件选区。`stale_location` 只供回看。
- `checks` 从材料指向核对目标；`comparison` 从观察指向预期，另查这条边的 `status`。即使输出相符，也不表示命中了内部选区。
- `historical_hit` 从已采信的历史观察指向实际命中的选区。缺记录、未确认或版本失效时查 `unknown` 和对应条目。没有命中证据，不能声称资源已关闭，也不能据此断言没有关闭。

[游标对照](../../tests/integration/test_cursor_model.py)有个反例：R5 原稿和错稿都命中取值、记入、耗尽、缺项序号四处。错稿在耗尽时把末次响应又记了一遍，下一项从第 2 项变成第 3 项。只数命中位置看不出错误，须再查原题预期和该版的 `comparison`。这里实际命中的是模拟器的 Python 实现，没有访问订单服务。

## 从 SDK 交入图

用 [SDK 示例](../../tests/integration/test_graph_analysis.py)中的 `Graph(vertices, edges, sources)` 向 `simulate` 直接传图。宿主保留 `sources` 中的 `Span`；点和边的 `origins` 是从零开始的索引。`condition` 是由宿主解释的自然数标签，属性可取自然数或布尔值。原件定位和实际命中是两件事。

**组合前先对齐来源表。** 两图的来源 0 可能各自指向 `a.al` 和 `b.al`。用 `amoeba_sdk.align_sources(甲图, 乙图)` 取得两张共用同一来源表的图，再把返回值传给分析入口。用返回图的 `sources` 反查结果。对齐只换来源索引，不改点号、边号，不决定两条边是否同一条。若只是并列查看，也可以保留各版自己的表，按版号分别查。

同一个图对象传给两个形参时，执行中共用一张图。两个内容相同但独立的对象不会因为读数相等而共享。新一次模拟从宿主的不可变快照开始。命令行的场景参数仍只收整数和布尔值；本例由 `演示()` 自己构图。
