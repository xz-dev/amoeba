# Amoeba 研究记录与复算入口

**按问题读：** [研究问题总表](QUESTIONS.md)把跨篇重复的问题合在一起，逐项记录解法、反例、适用条件和仍缺的证据。可从[证明是否答对了题](QUESTIONS.md#question)、[并发扣款为何终值全对却双报成功](QUESTIONS.md#concurrency)、[人和 Agent 会不会一起看错](QUESTIONS.md#people)读起。以后有新发现或旧判断被推翻，[在原问题下续记](QUESTIONS.md#update)。下文按研究沿革和篇次查原件。

**设计 1.8。** [这一句，够不够拿去用？](13-use-assessment/REPORT.md) 同一句“满百免收”，能答复客服，能批准换掉计费程序吗？从[按用途采信](../amoeba-v1-design.md#110-这一句够不够拿去用)读到[沿关联复核](../amoeba-v1-design.md#841-代码改了哪一句需要重读)。拿[交接纸](13-use-assessment/CARD.md)试着遮住事实，再遮住人的选择，看哪一步该交给工具、AI 或有权决定的人。也可以倒过来试：[函数没改，哪句文档却过期了？](13-use-assessment/REPORT.md#drift) 想慢慢重读，另存了[《人和机器都会犯错，知识凭什么可以继续用？》](13-use-assessment/READING.md)，含哲学原文、工程先例和停止条件。

**设计 1.7。** [没有人点名，先比较什么？](../amoeba-v1-design.md#36-没有人点名先比较什么) 先看[结构对照卡](12-structure-discovery/CARD.md)：哪三个定义和另两个定义在答同一道题？为什么两个试改都被原来的调用者否决？再读[第 12 篇](12-structure-discovery/REPORT.md)，看怎样从使用者反求分工，以及同答为什么仍可能交出独改权。要自己换稿，先选[复算环境](12-structure-discovery/REPLAY.md)；要接入工具，见[分工](../amoeba-v1-design.md#523-从一份稿到一张可撤回的建议)和[验收](../amoeba-v1-design.md#1022-怎样验收主动发现)。

**设计 1.6。** [从后果反推必须保留的区别](../amoeba-v1-design.md#18-从后果反推必须保留的区别)。先看[同一个错误为什么要先保留再修正](../amoeba-v1-design.md#832-同一处错误怎样先保留再修正)，再用[同一支工具](11-trustworthy-rewriting/REPORT.md#tool)处理两件事：计价函数缺哪个输入？32 个 HTTP 检查全绿，还缺哪一问？[第 10 篇](10-checkable-refactoring/REPORT.md)给出候选与复核方法，[第 11 篇](11-trustworthy-rewriting/REPORT.md)从问题、推导到可重放反例。工程上从[首版交付顺序](../amoeba-v1-design.md#1021-把可信重写接入首版)开始，不从学科清单开始。

**设计 1.5。** [返回类型没变，为什么成功变成了拒绝？](../amoeba-v1-design.md#831-返回类型没变为什么还要查调用者) 从[函数结果的冒号](../amoeba-v1-design.md#533-参数表后的冒号说明什么)读到 [`:=` 类型定义](08-type-judgments/REPORT.md#names)和[交集与并集](08-type-judgments/REPORT.md#sets)。同一份文件里，为什么一处 `&&` 写成 `∩`，另一处写成 `∧`？见 [`--format` 与 Tab 缩进的验收例](08-type-judgments/REPORT.md#format)，不是已交付的命令。要试验“不写 `try`”，把[保留出口改成提前返回](08-type-judgments/REPORT.md#exits)，看哪次返回值没错，资源却没关。

**设计 1.4。** 两个报表都重试三次，能不能把两个 `3` 合成一个？先[试着只改月报](../amoeba-v1-design.md#981-一次不用问人的修改)。再看[随附 Skill 怎样让 AI 代做推演](../amoeba-v1-design.md#921-把推演交给随附的-skill)，以及[工具为什么要从原题反查](../amoeba-v1-design.md#521-从原题反查一份推演)。最后换成[审计应该跟谁走](../amoeba-v1-design.md#982-最后只问哪一个问题)，看哪一步还需要人的决定。

从 1.3 的例子开始，读[§2.1.1](../amoeba-v1-design.md#211-只看这一行能改对什么)：只看调用，能不能改对预算？再读[§6.5.1](../amoeba-v1-design.md#651-同样成功查的是同一件事吗)：把两次请求都改错，为什么仍能得到相同结果？

要从旧实现提取共同规则，读[§8.6](../amoeba-v1-design.md#86-怎样从不同写法算出同一段伪代码)：先不猜业务含义，算出两段循环是否能共用一条逐笔规则。再读[§8.7](../amoeba-v1-design.md#87-同样的-99-元为什么不能用同一个答案)：没有实现时，用两笔同为 99 元的订单否决一个接口。要检查推导，读[§4.6](../amoeba-v1-design.md#46-怎样把局部结论接回原问题)。

## 研究怎样改变了问题

| 次序 | 当时想解决什么 | 什么让原解法不够用 | 保留下来的结果和材料 |
|---|---|---|---|
| [01　知道多少才够改](01-inquiry/REPORT.md) | 评估外部评阅中的等价核、泄漏与探针主张 | 问路只需一条走得通的路；共同改法不能总化成认出一个事实 | 1.1 的[两层预算](../amoeba-v1-design.md#25-不知道内层重试几次能改预算吗)、[共同改法](../amoeba-v1-design.md#45-事实需要分清改法可以共用)、[停止条件](../amoeba-v1-design.md#96-下一次观察能改变决定吗)；[证明](01-inquiry/Decisions.lean)、[受控重放](01-inquiry/replay.py) |
| [02　交接以后还能改吗](02-edit-proof/REPORT.md) | 从压缩、涌现、语言、语用与哲学追问哪些差别必须留下 | 当下有共同答案，内层预算减一后未必还有；限制重测才需要研究最小记忆 | 封闭覆盖、最短失效编辑、勘误与未做的文体实验；[证明](02-edit-proof/Windows.lean)、[枚举](02-edit-proof/audit.py)、[离线演示](02-edit-proof/demo.html)、[事件检查](02-edit-proof/check-demo.cjs) |
| [03　异形实现的共同算法](03-abstraction/REPORT.md) | 回到人能直接改的程序，保留生成答案的规则 | 逐项加与先算总数再减长得不同；证明差值不变仍须先选模板 | 忠实翻译、反合一、线性模板、支付反例；[折叠证明](03-abstraction/Fees.lean) |
| [04　把发明变成可复核的步骤](04-math-reading/REPORT.md) | 借数学记号、聚焦、证明骨架和反例分离发现与核验 | 空批和任意单笔只能在可分时决定整批；`[60,60]` 推翻无条件推广 | 拆批定理、两条路径、证明理解和人因证据；[证明](04-math-reading/Reading.lean)、[实跑 AWK](04-math-reading/replay.py) |
| [05　把拆分前提也变成可查的局部条件](05-local-checks/REPORT.md) | 1.2 新推导：怎样判断能否提取、设计的接口够不够、改动后查哪里 | 延迟入账推翻只比写入量；会员和普通订单要求不同，单传金额会冲突 | 结算增量、可达状态对、按实参求允许集、变更范围；[证明](05-local-checks/Local.lean)、[枚举](05-local-checks/replay.py) |
| [06　调用点告诉了我们什么](06-call-sites/REPORT.md) | 1.3 将读者的问题变成局部判据，分开检查绑定和求值 | `月份` 同时改成 `天数`，结果与次数不变；会员分支先问再判断，金额正确却多查四次 | [具名实参与投影复算](06-call-sites/replay.py)、[第 05 篇的事件补验](05-local-checks/replay.py) |
| [07　指的是哪一个](07-art-of-reference/REPORT.md) | 从哲学、艺术和数学中找可以逐步检查的操作 | 同一实例可指不同职责；同答的两个程序不一定支持同一项修改；都有合法答案也未必能稳定选一个 | [四项证明](07-art-of-reference/Edits.lean)、[纸笔模型和重试对照](07-art-of-reference/replay.py)、[六种操作及其分工](../amoeba-v1-design.md#98-用一张纸分析和演进程序) |
| [08　能省掉 type 和 try 吗](08-type-judgments/REPORT.md) | 用《同伦类型论》第一章与 §3.5 审查函数、记录、交并、失败和身份 | 别名挡不住错传，提前返回可能跳过清理 | [逐节对照](08-type-judgments/REPORT.md#chapter)、[三项证明](08-type-judgments/Judgments.lean)、[四种出口的对照](08-type-judgments/replay.py) |
| [09　返回类型没变，为什么成功变成了拒绝](09-hott/REPORT.md) | 从同伦类型论追问换表示后哪些结论仍成立 | 交换成功与拒绝的编码，81 串查询次数都对，旧放行判断错了 80 串 | [换码对照](09-hott/REPORT.md#experiment)、[多条路线的复用判据](09-hott/REPORT.md#reuse)、[模拟和证明复算](09-hott/REPORT.md#replay) |
| [10　怎样找到值得核查的重构](10-checkable-refactoring/REPORT.md) | 提取共同算法、合并类、跨系统迁移 | 共享算法不等于共享状态；余数相同也不代表以后能丢掉原号 | [冲突组求解与复核](10-checkable-refactoring/method.py)、[可改稿实验](10-checkable-refactoring/trial.py)、[网络与协议证据](10-checkable-refactoring/SYSTEMS.md) |
| [11　从后果反推最少要看的区别](11-trustworthy-rewriting/REPORT.md) | 人与 AI 一同漏题，怎样从原件补查 | 禁止变成建议，32 次最终动作全对；任意已知清单可行却未必能响应下一次修改 | [补证算法](11-trustworthy-rewriting/supplement.py)、[证明](11-trustworthy-rewriting/Conditions.lean)、[实验与复算](11-trustworthy-rewriting/LAB.md)、[系统设计](11-trustworthy-rewriting/DESIGN.md) |
| [12　哪里该合，哪里该分](12-structure-discovery/REPORT.md) | 不指定目标，发现重复、碎片、过载和错误耦合 | 一个试改今天同答，另一方独改后，受保护的入口在 343 行全部改变 | [首次输出](12-structure-discovery/holdout/first.txt)、[读卡](12-structure-discovery/CARD.md)、[分工求解](12-structure-discovery/boundaries.py)、[历史分组](12-structure-discovery/histories.py)、[研究记录](12-structure-discovery/LOG.md) |
| [13　这一句，够不够拿去用](13-use-assessment/REPORT.md) | 换用途后，哪些结论可引用，何时查事实、何时请人决定 | 121 批同答，一笔零元分开两稿；人确定必须付成，也不能从超时推断是否扣款 | [重读长文](13-use-assessment/READING.md)、[交接纸](13-use-assessment/CARD.md)、[计费稿](13-use-assessment/fees.al)、[复算](13-use-assessment/replay.py) |

第 01、02、04 篇保留各轮提出问题时的条件，原先指向临时目录的命令已改为仓库路径。第 03 篇按当时的实例和证明补录。第 05 篇给出 1.2 的局部判据，第 06 篇追查具名调用和事件的区别。重复、被否决的解释和失败输入保留在对应研究中；正文按读者实际使用的次序组织。文献题名或文内链接通往来源，设计文末 [M 组](../amoeba-v1-design.md#m-从局部计算到整体依据)、[N 组](../amoeba-v1-design.md#n-具名参数与求值次序)、[O 组](../amoeba-v1-design.md#o-指认变奏与修改能力)、[P 组](../amoeba-v1-design.md#p-类型判断记录与退出)、[Q 组](../amoeba-v1-design.md#q-可信重写与跨层核验)、[R 组](../amoeba-v1-design.md#r-主动发现与结构边界)和 [S 组](../amoeba-v1-design.md#s-按用途采信与持续复核)可回跳正文。

## 1.1 到 1.2 改了什么

| 1.1 已能回答 | 1.2 新增的操作 | 怎样驳倒一次错误应用 |
|---|---|---|
| 还剩几种解释，能否选同一改法 | [§1.7](../amoeba-v1-design.md#17-谁提出设计谁负责核对)、[§4.6](../amoeba-v1-design.md#46-怎样把局部结论接回原问题)：区分译文与应然，要求给出从子目标回到父目标的推导 | 若只有充分条件，找不到这份证明不能报程序错误 |
| 如何用样例分辨四种 AWK 写法 | [§8.6](../amoeba-v1-design.md#86-怎样从不同写法算出同一段伪代码)：从结算差提取公式；无法求和仍可逐对检查 | 延迟入账应能合并；`exit` 应交出双笔反例 |
| 绑定后怎样发现实现偏差 | [§8.7](../amoeba-v1-design.md#87-同样的-99-元为什么不能用同一个答案)：实现前按实参求交，先排除信息不足的分工 | 传入相同的 99 元，要求却相反 |
| 依赖变化须重查 | [§9.7](../amoeba-v1-design.md#97-下一次修改只查哪里)：推导哪部分可以复用；[§10.6](../amoeba-v1-design.md#106-把问题交给下一位读者)：撤去提示再验收 | 只改要求时复用旧约定；实现也改时，故意在 120 埋错 |

版本信息和阅读导航随上述各节更新，文末增加第 12 条阅读路径和 M 组依据。1.1 的章节、例子、资料编号和原链接保留。相对 Git 基线的差异还包含此前的 1.1 迭代。

## 1.2 到 1.3 改了什么

- **改一个数要先查几处？** 从试用中的“查三月份还是重试三次”出发，把观察判据用到[调用点](../amoeba-v1-design.md#211-只看这一行能改对什么)。出厂调用具名，调用者的书写顺序决定求值次序，名称决定绑定；传递操作时也要对上公开键。
- **能否先接好模块，再填算法？** [共享报表客户端](../amoeba-v1-design.md#321-先把日报和月报接起来)，再[只为月报换历史源](../amoeba-v1-design.md#322-只给月报换一个数据源)。分别查定义、实例、资源和执行事件。候选写法用普通函数和记录，不冻结模块语法。
- **同答是否同做？** 重新检查[会员例子](../amoeba-v1-design.md#431-多问了一次也算不同吗)，把“费用一样”和“没有把会员金额交出去”分开。再检查外部声明、键、实际值和返回事件。新增的是可复算的反例，不是通用验证器。
- **什么时候不再维护另一份结构规格？** [自描述接管](../amoeba-v1-design.md#1031-什么时候可以撤掉第二份规格)必须通过独立覆盖和干净检出试验。这里的报告保留历史问题与实验条件；不作为项目当前模块、任务或通过状态的维护来源。

## 1.3 到 1.4 改了什么

- **结构。** [§3.2.3](../amoeba-v1-design.md#323-共享计算分开决定)把共享定义与独立改动的位置分开。[§4.7](../amoeba-v1-design.md#47-怎样验收一份可继续修改的抽象)用同一份差异查全部入口，再分别讨论最少调节量与稳定选择。
- **局部检查。** [入口检查](../amoeba-v1-design.md#521-从原题反查一份推演)不等于整项验收；结构通过也能有未完成的定义。[别名、冻结和副本](../amoeba-v1-design.md#532-另取一个名字还是另做一份副本)解释了为什么试改不能只另取一个名字。
- **方法。** [§9.8](../amoeba-v1-design.md#98-用一张纸分析和演进程序)从两幅图和一张预算表出发，把辨同、指认、例示、变奏、变换和破除对称用于读旧系统、挑抽象和改设计。
- **协作。** 第 07 篇给出理论与受控对照。随后提出的[随附 Skill](../amoeba-v1-design.md#921-把推演交给随附的-skill)、[原题复核](../amoeba-v1-design.md#521-从原题反查一份推演)与[减负试验](../amoeba-v1-design.md#106-把问题交给下一位读者)是设计要求和验证方案。下面的脚本不运行 AI，不代表这条工作流程已经交付或人因效果已经测定。

## 1.4 到 1.5 改了什么

- **类型与行为。** [§5.3.3–5.3.6](../amoeba-v1-design.md#533-参数表后的冒号说明什么)区分正常返回、静态类型定义和赋值。交集要求同一个值同时满足两边，不能由此推出任意写入都安全。并集允许重叠，不保证能辨认来源。
- **排印。** [§9.2.2](../amoeba-v1-design.md#922-一次格式化能改什么)规定 Agent 写法与文件、目录格式化。第 08 篇给出同一行内逻辑或与类型并集的对照，验收实际 Tab、保护原文与重复格式化。未把这些样例计作 CLI 实测。
- **复用。** [§8.3.1](../amoeba-v1-design.md#831-返回类型没变为什么还要查调用者)把换码后的检查落到使用结果的位置：每个判断单独给出同答依据、反例或未决。第 09 篇另用 Lean 和 Cubical Agda 研究证据迁移，不增加产品依赖。

## 1.5 到 1.6 改了什么

- **方法。** [§4.5.1](../amoeba-v1-design.md#451-最少还要看什么)把共同改法倒过来用：从不能一起答对的情境算出还须补哪些区别。区别可能在输入、实际调用、许可理由或下一次改动中。[§4.7.3](../amoeba-v1-design.md#473-下次改哪里谁先知道)分开已知任务单和不可预知的后续请求。
- **工具。** [§5.2.2](../amoeba-v1-design.md#522-一次检查要交接什么)复用程序、原题和单项判断，不增加规格语言。[§8.8](../amoeba-v1-design.md#88-只看最后重试了没有够吗)演示算出缺的观察以后，再交一份能骗过它的新稿。
- **边界。** [§8.9](../amoeba-v1-design.md#89-两个类能合到哪一步)分开算法、决定与状态。详见[论文的 17 项依据](11-trustworthy-rewriting/FIELDS.md)、[实施与验收](11-trustworthy-rewriting/ROADMAP.md)、[研究手记](11-trustworthy-rewriting/LOG.md)。论文和设计不等于发布了产品能力。

## 1.6 到 1.7 改了什么

- **方法。** [§1.9](../amoeba-v1-design.md#19-从使用者往回找边界)把“怎样验一个改法”向前推一步，先找值得比较的地方。合起来试单方修改，分开试删一次操作，仍须交接就算[至少要传什么](../amoeba-v1-design.md#463-两边至少要传什么)。[纸笔例](../amoeba-v1-design.md#983-不知道从哪里下笔怎么办)说明怎样换一位使用者再问。
- **工具。** [§6.4.1](../amoeba-v1-design.md#641-让读者一眼看到可疑的边界)分开实际调用和候选对应。[§8.10](../amoeba-v1-design.md#810-让原来的调用者否决改稿)把两份改稿带回原调用者。对照[首次陌生题](12-structure-discovery/holdout/blind.al)和[事后反验](12-structure-discovery/check_seed.py)，不把后来加的检查算进第一次成绩。
- **边界。** 整份小稿可以不点名对象；[系统切片](12-structure-discovery/queues.py)由人选入口、对计数口径，算法求表内分工。读[来源与取舍](12-structure-discovery/SOURCES.md)和[重放说明](12-structure-discovery/REPLAY.md)区分设计、证明、有限试验和未交付能力。

## 1.7 到 1.8 改了什么

- **复用一条结论。** [§1.10](../amoeba-v1-design.md#110-这一句够不够拿去用)先找实际使用处，核对前提、观察和最低证据。[§9.8.4](../amoeba-v1-design.md#984-先查事实还是先问人)用零元订单和回执丢失区分工具能查的事实、AI 能提出的反例和必须由人决定的取舍。
- **一次关联，持续复核。** [§8.4.1](../amoeba-v1-design.md#841-代码改了哪一句需要重读)从变动处找到具体引用，重查形成原清单的范围。[§10.2.3](../amoeba-v1-design.md#1023-怎样验收持续复核)分别验收移行、读数变化、反例和证据不足。
- **边界。** [实验附件](13-use-assessment/drift.py)从头复核论文中预先指定的三句话。自动关联任意散文、通用增量检查和维护成本下降都不是这次实验的结论。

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
python3 -B "docs/reports/06-call-sites/replay.py"
python3 -B "docs/reports/07-art-of-reference/replay.py"
python3 -B "docs/reports/08-type-judgments/replay.py"
python3 -B "docs/reports/10-checkable-refactoring/check_method.py"
python3 -B "docs/reports/11-trustworthy-rewriting/lab.py"
python3 -B "docs/reports/11-trustworthy-rewriting/supplement.py"
python3 -B "docs/reports/12-structure-discovery/check_models.py"
python3 -B "docs/reports/13-use-assessment/replay.py"
```

- 十份证明按目录顺序分别用 `#print axioms` 审计 15、10、1、9、7、4、3、9、4、3 个结果，共 65 项。检查 `#print axioms` 输出：不应有 `sorryAx`。允许 Lean 标准公理；各篇说明哪些推论只有纸笔证明。`Fees.lean` 还输出 `(0, 0, 8)`。
- 第 02 篇复算八个偶数上限及 AWK 的一次修改冲突。用浏览器直接打开本地 `demo.html` 可试三种交接；Node 脚本只用 DOM 替身核对事件及 3,069 种初测和编辑历史，不检验排版。
- 第 04 篇先核对设计 §8.1.2 的 AWK 文本与脚本中固定的片段一致，再运行 85 次，严格比较与整批优惠分别有 45、68 个反例。第 05 篇只用 Python 标准库，预期两态表分为 366 与 658，接口组合共 64 项；新增事件对照为 8 次与 4 次。第 06 篇默认只检查位置歧义、具名求值顺序和两种错误输入。
- 第 07 篇独立复算一次重接、729 张两位置调整表和 21,844 对目标与标记集合。`channels` 与 `markOneSide` 核对固定分组和两侧条件；两个最小数量的计数另见[第 07 篇推导](07-art-of-reference/REPORT.md)。
- 第 08 篇用 Python 的 `finally` 核对读取与关闭的四种组合。Lean 另验同型不同答、排除第 13 月和何时可以忘掉失败原因。
- 第 10 篇对 32,768 张表穷举反验。第 11 篇的 `lab.py` 检验自适应提问、交错历史、读写与持续修改；`supplement.py` 在 19,683 张部分未知的表上独立检查最少补项和下界。两个程序的检查目标不同。
- 第 12 篇对 256 个三元布尔函数、四张四轴表和 4,096 台确定机独立反验最优分工与历史分组。[三条 Lean 引理](12-structure-discovery/Structures.lean)原用 4.37.1，也能用上面的 4.36.0 复算。
- 第 13 篇用提问树反验 81 张分工表，再给 121 个批次的输入字母表补上零元，核对 341 批中的 220 个差异。[另加 `--amoeba`](13-use-assessment/REPORT.md#replay) 才会用本地实施树模拟两稿；默认只算数学模型。另可用同一实施树[重放六种文档与代码变化](13-use-assessment/REPORT.md#drift)，查看具体关联、反例和现有检查漏掉的一项变化。

第 09 篇的[两条 Lean 证明和两段 Agda 实验](09-hott/REPORT.md#replay)内嵌在报告中，不计入上面 65 项。Agda 实验另需 Agda 2.8.0 与 cubical 0.9；[换码模拟](09-hott/REPORT.md#91-在仓库根目录运行下面的-python-块)需要下面的实施工作树。

**需要实施工作树的复算。** 以下复算使用 `packages/{sdk,frontend,core}` 和 Lark 1.3.1。前四项用 `examples/retry/cases/orders.al`；第 06 篇的 `--amoeba` 另需 `packages/{python,lean,mermaid}` 的生成器源码，不调用目标工具。第 08 篇改用 `examples/reports/{positive,effects}.al`。1.3 至 1.8 的文档提交不包含这些产品文件。若只有文档，运行上一组即可，以下结果标记为未运行，不用独立模型代替。

```bash
set -e
python3 -B "docs/reports/01-inquiry/replay.py"
python3 -B "docs/reports/02-edit-proof/audit.py" --amoeba
python3 -B "docs/reports/06-call-sites/replay.py" --amoeba
python3 -B "docs/reports/07-art-of-reference/replay.py" --amoeba
python3 -B "docs/reports/08-type-judgments/replay.py" --amoeba
python3 -B "docs/reports/13-use-assessment/replay.py" --amoeba
python3 -B "docs/reports/13-use-assessment/drift.py" --demo

# 原配套测试；1.3 具名调用版的模拟测试为八项，样例测试为四项
PYTHONPATH="$PWD/packages/sdk:$PWD/packages/frontend:$PWD/packages/core" \
    python3 -B -m unittest discover -s "tests/integration" -p "test_simulation.py"
python3 -B -m unittest discover -s "examples/retry/cases" -p "test_cases.py"
```

第一项比较 528 种两层重试与两次单层模拟，另跑 121 种记录序列各四个 AWK 版本，核对异或、三方冲突和图投影反例。第二项额外比较 2,656 种终止响应前缀的结果和模拟发送数。第三项比较原版、双处改键、只改第二次查询值，独立约定应依次得到符合、不符、不符。第四项先比较两个入口各 81 对观察，再用两次超时后成功的输入检查共享预算；最后[从原题反查改稿](07-art-of-reference/REPORT.md#7-反查漏掉的保持项)，预期错解仅在日报有 9 例不符，修正后两方均无差异。第五项把 Python 与两种伪代码对照：保留出口版四行相符，提前返回版在 `TS` 和 `TT` 漏关；再核对留空、类型假设、共享和当前解析边界。五项都不证明真实网络的请求次数。

**第 12 篇的整稿复查。** 仍在仓库根运行，需上述实施工作树。以下只读原稿；`cmp` 无输出且退出 0 表示和封存文本逐字相同。另见[如何换输入](12-structure-discovery/REPLAY.md)。

```bash
(
    set -eo pipefail
    cd "docs/reports/12-structure-discovery"
    python3 -B check_seed.py
    python3 -B discover.py holdout/blind.al | cmp - holdout/first.txt
    python3 -B review.py holdout/blind.al workshop.al caller.al limits.al ../10-checkable-refactoring/cases.al | cmp - CARD.md
)
```

**外部材料与跨语言对照。** [第 10 篇复算](10-checkable-refactoring/REPORT.md#run)列出 `study.py`、`trial.py` 与三系统切片所需的种子、工具和快照。[第 11 篇复算](11-trustworthy-rewriting/LAB.md#1-怎样重放)可只取两份公开 C 源码，独立编译比较 C 与 Rust。三端对照与 RFC 条款实验另需本地种子、Lark 及锁定原件。取材与执行命令分开，默认不下载；缺输入时不要把未运行说成通过。

第 12 篇的[系统复算](12-structure-discovery/REPLAY.md)复用第 10 篇固定的 39 份公开材料与 27 份补丁；只跑 `queues.py` 需要 Python、快照与 Clang，不需要产品种子。

## 版本与证据边界

| 所指材料 | SHA-256 或定位方式 |
|---|---|
| 外部评阅 `Amoeba v1 设计文档评估 - Google Gemini.pdf` | `35141a5eee1457046d7cb1735a0f90859144252e99a64968a077146e526cfc4e`。不复制私人会话 PDF；第 01 篇按页记录相关断言、独立来源、纠错和反例。复算不读该文件。 |
| 第 01 篇评阅时的 `docs/amoeba-v1-design.md` | `git show 5a73251:docs/amoeba-v1-design.md`，`bf6d2a4e8576c6f08473f9eea87637bc15488d9e1c2bd51e5ce9d3d687a114fe` |
| 1.2 修订前的 1.1 工作区原文 | `dd93cac661701204c271c942534b06b4e7e7c0af14eddb6e8e9b8e3f9baca953`。1.1 是文档版本，不是 `5a73251` 的内容。 |
| 设计 1.2 原文 `6fff550:docs/amoeba-v1-design.md` | `ecaf4cb93679f3a23908f022b2cab69a3af4cc8d64784ebf56a7ba06e48814b1` |
| 设计 1.3 原文 `e657e63:docs/amoeba-v1-design.md` | `9a461319d4e09ac9504d65abd08b9b1d7d33576c81d399e2ab6205aa2ef85ebd`。第 07 篇的设计基线；当时另用的实施工作树指纹见[复算与限度](07-art-of-reference/REPORT.md#6-复算与限度)。 |
| 设计 1.4 原文 `4e7e524:docs/amoeba-v1-design.md` | `a158125b45cf1781e10fcd8d604bab7ee9c38d2227174a1a9815b2d7664b345a`。第 08、09 篇的设计基线；实施树文件指纹见[第 08 篇](08-type-judgments/REPORT.md#5-对设计的处置与复算)和[第 09 篇](09-hott/REPORT.md#replay)。 |
| 设计 1.5 原文 `42d5b38:docs/amoeba-v1-design.md` | `84ad4700789cdf79c1585d877deced09d3c61e2fdd25ff651ceed873b2b6a456`。第 10、11 篇的设计基线；本地种子另见[第 10 篇](10-checkable-refactoring/REPORT.md#run)和[第 11 篇](11-trustworthy-rewriting/LAB.md#8-复核记录)。 |
| 设计 1.6 原文 `8111081:docs/amoeba-v1-design.md` | `ea6c4668681361c6430d8f8824618df05085fcc5188c6f38a0954526b1341fed`。第 12 篇的设计基线；[首次运行摘要](12-structure-discovery/LOG.md)与[实施树指纹](12-structure-discovery/REPLAY.md)分列。 |
| 设计 1.7 原文 `9e43e12:docs/amoeba-v1-design.md` | `282e7dee90abe1088e29f335f83fee89af2375c81cb1b4e299ef81a2f5bf98cb`。第 13 篇的设计基线；[复算与实施树指纹](13-use-assessment/REPORT.md#replay)。 |
| 原研究的 `examples/retry/cases/orders.al` | `196ad67c11009701b501a2c20e8ccb26be06a3c1dd60f6788aa28cfe4dffba0e`。当时使用位置实参，对应 `6fff550` 版研究脚本。 |
| 1.3 复算的同一样例 | `5cf2784eb1c646193b5d335337a55ecca72b2b9a6435a75c480998ddea31b610`。第 01、02 篇的脚本按具名调用构造内层，原有判据和预期未改。 |

这些是研究附件，不是编译器新增功能。形式证明只约束明示模型，枚举只覆盖列出的域，执行记录只说明被调用的版本和观察口。尚未证明任意程序都能自动得到最简单的表达，也没有完成真实计价服务绑定或[独立读者迁移实验](../amoeba-v1-design.md#106-把问题交给下一位读者)。
