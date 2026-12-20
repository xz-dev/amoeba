# 第 12 篇 · 如何重放或换题

以下命令从仓库根开始，只进入本研究目录。`python3 -B` 不写字节码。不要用 `-O`，也不要设置 `PYTHONOPTIMIZE`。三组实验**各自独立**；没有本地语言种子也能验数学模型、运行 C 试验和读[封存件](holdout/first.txt)与[结构卡](CARD.md)。

```sh
cd "docs/reports/12-structure-discovery"
```

## 1　只需 Python 标准库；Lean 可选

```sh
python3 -B check_models.py
lean Structures.lean
```

- 实测 Python 3.14.11，Lean 4.37.1。Lean 不需要 Mathlib。`erase` 的公理清单为 `propext`，`necessary`、`combine` 无公理依赖。只证[论文](REPORT.md)列出的推理步骤；不是对 Python、采样或真实程序的验证。
- `check_models.py` 对 256 个三元布尔函数核对最小位数和并列树数。四组四轴试验依次为 `(4,1)、(4,1)、(8,3)、(6,1)`。4,096 台机器中，最细分组有 1、2、3 组的分别为 2,320、768、1,008。空表、缺一组合、缺历史的负例应被拒绝。未指定某坐标应该有哪些值时，程序只能相对表里出现的取值集查缺。
- 换题：在本目录用 `from boundaries import factor`，传 `{输入元组: 完整可哈希观察}`，输入为 2…8 列整数的非空完整乘积。返回 `(内部位数, 并列数, 一棵树的转移表)`；标签是内部编号，无业务顺序。`from histories import separate` 接受 `(方法, 参数)` 字母表、深度和 `{非空命令元组: 末次有类型回复}`。缺失不用业务值代填。Python 中 `True == 1`，故有混合类型时先逐项带上类型；不要把缺测写成普通标签。两者都不需要 AI。

```sh
python3 -B - <<'PY'
from itertools import product
from boundaries import factor
from histories import separate
xs = list(product(range(3), repeat=4))
f = {x: max(x[0]-x[1], 0) + max(x[2]-x[3], 0) for x in xs}
print(factor(f)[:2])  # (4, 1)
a = [('存', 1), ('查', 1)]
r = {w: ('int', w.count(a[0])) for n in (1, 2) for w in product(a, repeat=n)}
print(separate(a, 2, r))  # 存影响查；删去一次存，1 变 0
PY
```

## 2　有本地 Amoeba 研究种子时

`discover.py` 从仓库相对路径加载 `packages/{sdk,core,frontend}` 以及[第 10 篇探针](../10-checkable-refactoring/probes.py)。需要 Lark（实测 1.3.1）。**基线 `81110819` 的 Git 树没有这套 `packages/`。** 本次在已有研究工作树运行，没有把它拷进论文或当作已发布依赖。无该种子时请用第 1 和第 3 组；不要将导入失败记为“零候选”。

```sh
python3 -B discover.py holdout/blind.al
python3 -B discover.py holdout/blind.al | cmp - holdout/first.txt
python3 -B check_seed.py
python3 -B histories.py limits.al --depth 2
python3 -B histories.py limits.al --depth 3
python3 -B review.py caller.al
python3 -B review.py holdout/blind.al workshop.al caller.al limits.al ../10-checkable-refactoring/cases.al | cmp - CARD.md
```

`cmp` 安静且退出 0 才是逐字相同。要读自己的文件，执行 `python3 -B review.py "稿.al"`。重定向到**另一文件**即可得到带 Mermaid 的 Markdown。多文件依次独立检查，不在文件间自动链接。`discover.py` 一次收一稿，给出更多片段与撤回记录；`histories.py` 给逐次删除见证。读卡将文字相同的部分分歧合并显示，不是所有候选的清单。两个图中边重复可能表示两个调用位置，不表示已经证明两个实例相同。行号从 1 起，`[i:j]` 是 Python 字符偏移，左闭右开，非 UTF-8 字节。

| 输入 | 换一项试试 | 应观察的差别 |
|---|---|---|
| [陌生题](holdout/blind.al) | 保留原件，另取副本把 `Dispatch` 的超额分支改为返回 0 | `Pick` 不再与它同答。不要把副本结果覆盖[首跑](holdout/first.txt) |
| [局部与中转](workshop.al) | 文件末另加 `独立使用(值) { return 收尾(数=值) }` | `打包` 不再独占 `收尾`；不能把内部单用当成可删除的证明 |
| [调用方](caller.al) | 对照 `discover.py` 与 `review.py` | 先有两个试改；一个被上游输入 3 撤回，另一个被 6 撤回 |
| [时域与负例](limits.al) | 历史从 2 改 3；对照共用与读取计数两类 | `延后` 不再可分；读者改变计数是否有用 |
| [旧题](../10-checkable-refactoring/cases.al) | 对照 `同类` 和 `同物` | `(1,1)` 第二项不同；`漏项` 在 100 未返回 |

使用普通 `.al`，具名实参，真实 Tab 缩进。选受控小稿，不执行用户提供的主机代码。顶层最多 48 个定义，入口 1…4 参，至多 60 个局部探针、12 个已收录的试改；单次新模拟上限 600 步，额外挑战最多取 40 个不同整数字面量。入口响应串 `TS`、`DD`；沿用第 10 篇的单方法类试验另有 2,000 步上限。`bind` 中登记的边界为 `审计.记`、`客户端.查询` 和 `超时`，不接真实服务。拒绝导入与未处理的要求，不支持任意外部环境。空结果、预算终止、语义诊断、未知调用都不是通过。工具不是面向不可信大输入的沙箱。请只渲染可信稿生成的 Markdown。

历史试验限至少两个方法、构造器零参或一参（取 1）、各方法单参（取 1、2）；新对象上从头跑每个非空词。深度 1…5，最长一层超过 5,000 个词即停。只接收无事件、无未决、正常的整数或布尔回复。类或方法形状不满足时可能未纳入；另看静态记录。`check_seed.py` 知道答案，发现过程不导入它。检查包括逐项首跑、729 个业务输入、独立改动、上游反例、角色改名与换参序、超额预算、缺口和保留的误报。完整 SHA-256 的首轮记录见[日志](LOG.md)。供定位工作树差异的源码 SHA-256 前 16 位：

```text
d9175f7c750070b5  packages/sdk/amoeba_sdk/__init__.py
8924103d921591f2  packages/core/amoeba_core/__init__.py
85accf481f2b0d5e  packages/core/amoeba_core/inquiry.py
1ed142d0752608b2  packages/core/amoeba_core/simulation.py
f740adf110bbc32b  packages/frontend/amoeba_frontend/__init__.py
b6e4bb35166e8545  docs/reports/10-checkable-refactoring/probes.py
```

## 3　已有公开源码快照时，不需语言种子

需 Python、Clang、LP64、可运行临时程序的 `/var/tmp`。实测 Clang 23.1.8。沿用第 10 篇[取件与校验程序](../10-checkable-refactoring/sources.py)的命名、完整 SHA、URL 和组合摘要。将 `cache` 指到已有目录。**仅在需要取件时**执行注释中的两行；会联网取缺少的公开文件，不覆盖已有文件。不要关闭摘要验证。

```sh
# cache=$(mktemp -d /var/tmp/amoeba12-sources.XXXXXXXX)
# python3 -B ../10-checkable-refactoring/sources.py "$cache" --fetch
python3 -B queues.py "${cache:?先设置快照目录}"
```

`queues.py` 会运行 `sources.py --cc`，验证 39 份材料和 27 份补丁，编译并运行截取的 C 函数与人工环境；再编译一次仅扩充打印的队列替身。它不装驱动、不接触真实 VM、网络设备或内核状态。快照不符、编译失败或旧程序断言不成立即停。位宽表见[正文](REPORT.md)；最后应为 `Linux no-tag: unknown`，那一项没有实际观测。

可选的跨语言反查（另需 Rust，实测 rustc 1.100.1；无语言种子去掉 `--amoeba`）：

```sh
python3 -B ../11-trustworthy-rewriting/bridge.py --c "${cache:?先设置快照目录}" --amoeba
```

应见 260 行 × 2 版，版本差 36/256，错接目标 113/260，重复读值差 0、读取次数差 260。这是另一个替身上的翻译检查，不是发现时的额外样本。代码格式复核使用 `ruff check --no-cache .` 和 `ruff format --no-cache --check .`（实测 0.17.7）。
