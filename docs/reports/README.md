# Amoeba 研究记录与复算入口

想从例子开始，读[设计 1.2 §8.6](../amoeba-v1-design.md#86-怎样从不同写法算出同一段伪代码)：先不猜业务含义，算出两段循环是否能共用一条逐笔规则。再读[§8.7](../amoeba-v1-design.md#87-同样的-99-元为什么不能用同一个答案)：没有实现时，用两笔同为 99 元的订单否决一个接口。要检查推导，读[§4.6](../amoeba-v1-design.md#46-怎样把局部结论接回原问题)。

## 研究怎样改变了问题

| 次序 | 当时想解决什么 | 什么让原解法不够用 | 保留下来的结果和材料 |
|---|---|---|---|
| [01　知道多少才够改](01-inquiry/REPORT.md) | 评估外部评阅中的等价核、泄漏与探针主张 | 问路只需一条走得通的路；共同改法不能总化成认出一个事实 | 1.1 的[两层预算](../amoeba-v1-design.md#25-不知道内层重试几次能改预算吗)、[共同改法](../amoeba-v1-design.md#45-事实需要分清改法可以共用)、[停止条件](../amoeba-v1-design.md#96-下一次观察能改变决定吗)；[证明](01-inquiry/Decisions.lean)、[受控重放](01-inquiry/replay.py) |
| [02　交接以后还能改吗](02-edit-proof/REPORT.md) | 从压缩、涌现、语言、语用与哲学追问哪些差别必须留下 | 当下有共同答案，内层预算减一后未必还有；限制重测才需要研究最小记忆 | 封闭覆盖、最短失效编辑、勘误与未做的文体实验；[证明](02-edit-proof/Windows.lean)、[枚举](02-edit-proof/audit.py)、[离线演示](02-edit-proof/demo.html)、[事件检查](02-edit-proof/check-demo.cjs) |
| [03　异形实现的共同算法](03-abstraction/REPORT.md) | 回到人能直接改的程序，保留生成答案的规则 | 逐项加与先算总数再减长得不同；证明差值不变仍须先选模板 | 忠实翻译、反合一、线性模板、支付反例；[折叠证明](03-abstraction/Fees.lean) |
| [04　把发明变成可复核的步骤](04-math-reading/REPORT.md) | 借数学记号、聚焦、证明骨架和反例分离发现与核验 | 空批和任意单笔只能在可分时决定整批；`[60,60]` 推翻无条件推广 | 拆批定理、两条路径、证明理解和人因证据；[证明](04-math-reading/Reading.lean)、[实跑 AWK](04-math-reading/replay.py) |
| [05　把拆分前提也变成可查的局部条件](05-local-checks/REPORT.md) | 1.2 新推导：怎样判断能否提取、设计的接口够不够、改动后查哪里 | 延迟入账推翻只比写入量；会员和普通订单要求不同，单传金额会冲突 | 结算增量、可达状态对、按实参求允许集、变更范围；[证明](05-local-checks/Local.lean)、[枚举](05-local-checks/replay.py) |

第 01、02、04 篇保留各轮提出问题时的条件，原先指向临时目录的命令已改为仓库路径。第 03 篇按当时的实例和证明补录。第 05 篇是修订时新增的解法和核验。重复、被否决的解释和失败输入保留在对应研究中；正文按读者实际使用的次序组织。文献题名或文内链接通往来源，设计文末 [M 组](../amoeba-v1-design.md#m-从局部计算到整体依据)可回跳正文。

## 1.1 到 1.2 改了什么

| 1.1 已能回答 | 1.2 新增的操作 | 怎样驳倒一次错误应用 |
|---|---|---|
| 还剩几种解释，能否选同一改法 | [§1.7](../amoeba-v1-design.md#17-谁提出设计谁负责核对)、[§4.6](../amoeba-v1-design.md#46-怎样把局部结论接回原问题)：区分译文与应然，要求给出从子目标回到父目标的推导 | 若只有充分条件，找不到这份证明不能报程序错误 |
| 如何用样例分辨四种 AWK 写法 | [§8.6](../amoeba-v1-design.md#86-怎样从不同写法算出同一段伪代码)：从结算差提取公式；无法求和仍可逐对检查 | 延迟入账应能合并；`exit` 应交出双笔反例 |
| 绑定后怎样发现实现偏差 | [§8.7](../amoeba-v1-design.md#87-同样的-99-元为什么不能用同一个答案)：实现前按实参求交，先排除信息不足的分工 | 传入相同的 99 元，要求却相反 |
| 依赖变化须重查 | [§9.7](../amoeba-v1-design.md#97-下一次修改只查哪里)：推导哪部分可以复用；[§10.6](../amoeba-v1-design.md#106-把问题交给下一位读者)：撤去提示再验收 | 只改要求时复用旧约定；实现也改时，故意在 120 埋错 |

版本信息和阅读导航随上述各节更新，文末增加第 12 条阅读路径和 M 组依据。1.1 的章节、例子、资料编号和原链接保留。相对 Git 基线的差异还包含此前的 1.1 迭代。

## 怎样独立复算

在仓库根目录运行。命令不发送业务请求，不写回样例。Python 不要加 `-O`。原复验环境：Python 3.14.11、GNU Awk 5.4.2、Node.js 26.15.0、Lean 4.36.0。以下 Lean 命令用已装好的 elan 工具链；只用 `Init`，不需要 Mathlib。使用离线环境时先备好相同版本。

```bash
set -e
for file in docs/reports/*/*.lean; do
    lean +leanprover/lean4:v4.36.0 "$file"
done
python3 -B "docs/reports/02-edit-proof/audit.py"
node "docs/reports/02-edit-proof/check-demo.cjs"
python3 -B "docs/reports/04-math-reading/replay.py"
python3 -B "docs/reports/05-local-checks/replay.py"
```

- 五份证明按目录顺序分别审计 15、10、1、9、7 个定理，共 42 项。检查 `#print axioms` 输出：不应有 `sorryAx`。允许 Lean 标准公理；各篇说明哪些推论只有纸笔证明。`Fees.lean` 还输出 `(0, 0, 8)`。
- 第 02 篇复算八个偶数上限及 AWK 的一次修改冲突。用浏览器直接打开本地 `demo.html` 可试三种交接；Node 脚本只用 DOM 替身核对事件及 3,069 种初测和编辑历史，不检验排版。
- 第 04 篇先核对设计 §8.1.2 的 AWK 文本与脚本中固定的片段一致，再运行 85 次，严格比较与整批优惠分别有 45、68 个反例。第 05 篇只用 Python 标准库，预期两态表分为 366 与 658，接口组合共 64 项。

下面两项重放及其原有测试另需仓库工作区中的 `packages/{sdk,frontend,core}`、`examples/retry/cases/orders.al` 和 Lark 1.3.1。原研究时这批文件尚未包含在 `5a73251` 中。缺少它们就标记为未运行，不拿上面的独立模型代替。

```bash
python3 -B "docs/reports/01-inquiry/replay.py"
python3 -B "docs/reports/02-edit-proof/audit.py" --amoeba

# 第 01 篇另列的六项模拟测试、四项样例测试
PYTHONPATH="$PWD/packages/sdk:$PWD/packages/frontend:$PWD/packages/core" \
    python3 -B -m unittest discover -s "tests/integration" -p "test_simulation.py"
python3 -B -m unittest discover -s "examples/retry/cases" -p "test_cases.py"
```

第一项比较 528 种两层重试与两次单层模拟，另跑 121 种记录序列各四个 AWK 版本，核对异或、三方冲突和图投影反例。第二项额外比较 2,656 种终止响应前缀的结果和模拟发送数。它们不证明真实网络的请求次数。

## 版本与证据边界

| 所指材料 | SHA-256 或定位方式 |
|---|---|
| 外部评阅 `Amoeba v1 设计文档评估 - Google Gemini.pdf` | `35141a5eee1457046d7cb1735a0f90859144252e99a64968a077146e526cfc4e`。不复制私人会话 PDF；第 01 篇按页记录相关断言、独立来源、纠错和反例。复算不读该文件。 |
| 第 01 篇评阅时的 `docs/amoeba-v1-design.md` | `git show 5a73251:docs/amoeba-v1-design.md`，`bf6d2a4e8576c6f08473f9eea87637bc15488d9e1c2bd51e5ce9d3d687a114fe` |
| 1.2 修订前的 1.1 工作区原文 | `dd93cac661701204c271c942534b06b4e7e7c0af14eddb6e8e9b8e3f9baca953`。1.1 是文档版本，不是 `5a73251` 的内容。 |
| 本轮重试样例 `examples/retry/cases/orders.al` | `196ad67c11009701b501a2c20e8ccb26be06a3c1dd60f6788aa28cfe4dffba0e` |

这些是研究附件，不是编译器新增功能。形式证明只约束明示模型，枚举只覆盖列出的域，执行记录只说明被调用的版本和观察口。尚未证明任意程序都能自动得到最简单的表达，也没有完成真实计价服务绑定或[独立读者迁移实验](../amoeba-v1-design.md#106-把问题交给下一位读者)。
