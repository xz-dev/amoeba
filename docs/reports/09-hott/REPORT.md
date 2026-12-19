# 09　返回类型没变，为什么成功变成了拒绝？

[研究索引](../README.md) · [设计 1.5 §5.3.3：参数表后的冒号](../../amoeba-v1-design.md#533-参数表后的冒号说明什么) · [§8.3.1：检查调用者](../../amoeba-v1-design.md#831-返回类型没变为什么还要查调用者) · [第 08 篇：第一章逐节核对](../08-type-judgments/REPORT.md#chapter) · [HoTT Book](https://homotopytypetheory.org/book/)

**建议先用现有模拟器和 Lean 检查返回值的用法，把 Cubical Agda 留作独立的证明实验。** 返回标注借的是普通类型论。HoTT 研究相等的证据能携带什么信息；立方类型论（Cubical Type Theory）是一族让这类证据参与计算的演算。它们不要求 Amoeba 增加语法或更换验证器。本文是研究记录，文献核至 2026 年。

**最值得借的是一个问题：换表示时，除了值，还得把哪些判断、操作和证据一起带走？** 在 Amoeba 的重试样例里，互换成功和拒绝的编码，所有重试次数仍对。旧的成功判断在 81 组输入中错了 80 组。把判断也随编码迁移，81 组全对。立方类型论还能让检查器从这次对应直接算出新的判断，并证明旧判断不能原封不动地留下。

先看[实验](#experiment)，再看[为什么要发明 HoTT](#history)和[全书逐章](#book)。关心这套数学怎样算起来，读[立方类型论](#cubical)、[换码实验](#agda)和[整份接口的证据迁移](#sip)。最后给出[哪些结论可以复用](#reuse)、[书后进展](#progress)、[补充调查逐页核对](#pdf)和[复算入口](#replay)。

<a id="experiment"></a>
## 1. 一个签名，三份不同的承诺

从 `examples/retry/cases/orders.al` 的查询开始。按已经选择的标法，可以把函数头写成下面这样，也可以省去参数标注，只写返回标注。这里的类型名仅作示例：

```text
查询订单(月份: 月份号, 超时最多重试: 自然数): 响应
```

这行只承诺：输入符合约定，**如果正常返回**，交回的值属于 `响应`。它不承诺一定有回复，也没定义哪个码算成功。后面有三个可分别查错的问题：

1. **它给什么？** 正常返回的是超时 `T`、成功 `S`、拒绝 `D` 中的哪一种？
2. **它怎样得到这个结果？** 是否只在超时时再查？第二次查的仍是六月吗？是否把最后一次已消费的响应交给了调用者？
3. **更换供应方以后，原来的调用者还能这样理解它吗？** 如果供应方把成功从 `S` 改为 `D`，谁改解码器？旧证明还能用在哪一问？

### 1.1 做一次对照，只换编码

样例只读 `结果.超时`，最后原样交回结果。模拟器用 `T` 判超时。下文的 `ok` 是实验另加的下游判断，不是样例中已有的放行代码，也不是在报告线上故障。

约定外界给出同一串**业务事件**，新适配器用置换 `e` 编码它们。实验令 `e(T)=T, e(S)=D, e(D)=S`。这不是说现实里拒绝就是成功，也不是暗改验收预期。我们有意让旧解码器和新协议错配，看哪项检查先报警。

| 交给同一段重试循环 | 消费 | 剩余 | 返回码 | 旧判断 `码 == S` | 按对应协议解码 |
|---|---|---|---|---|---|
| 原编码 `T S D D` | `T S` | `D D` | `S` | 成功 | 成功 |
| 新编码 `T D S S` | `T D` | `S S` | `D` | 不成功 | 成功 |

外界的第二个事件都是成功。循环确实不需要知道成功和拒绝的区别，**调用者**需要。更短的反例只需第一次就成功。上表特意保留一次重试，让控制流也接受检查。

固定本月为 6、预算为 3、每次查询消耗一个响应。枚举长为 4 的全部 `3⁴=81` 串，足以覆盖这个循环在该预算下的全部停止前缀。每串只运行一次，复用对应行比对六种置换。下表写的是通过数，不是概率。

| `e(T) e(S) e(D)` | 事件、剩余和结果按 `e` 对应 | 完成次数相同 | 固定旧成功判断相同 |
|---|---:|---:|---:|
| `T S D` | 81 | 81 | 81 |
| `T D S` | 81 | 81 | 1 |
| `S T D` | 27 | 27 | 53 |
| `S D T` | 27 | 27 | 27 |
| `D T S` | 27 | 27 | 27 |
| `D S T` | 27 | 27 | 55 |

**为什么恰是 1 和 27？** 交换 `S,D` 后，只有 `T T T T` 仍以超时结束；其余 80 串都在某次非超时处停下，旧判断恰好颠倒。若置换不固定 `T`，第一位只有一种可能让两边都立即停下，后面三位任意，共 27 串。另两种首位分别让一边继续、另一边停下。第一项检查核对事件名、实参、响应顺序、未消费项和返回值，响应码按 `e` 比较。另对每次事件独立检查 `月份=6`。不比较源位置，不证明真实服务契约。

这还给出一个不依赖枚举的结论。设 `timeout` 是是否超时的判断，`run` 在响应充分时返回已消费前缀、最终码和剩余串。`e` 逐项作用于串和结果。下面两句互为充要条件：

```text
对所有自然数预算 r 和长度至少为 r+1 的 xs，run(r, e(xs)) = e(run(r, xs))。
对所有响应 x，timeout(e(x)) = timeout(x)。
```

充分性：比较首项。若终止，两边在同一位置停；若继续，两边删掉首项、预算同减一，归纳即可。必要性：取预算 1，令任意 `x` 作第一项，再补一项。若超时判断不同，两边消费长度分别是 1 和 2。**只测预算 0 反而看不出任何置换有问题。** 这个论证只涉及该循环和响应模型；不推出客户端内部发送次数、幂等性或扣款安全。

### 1.2 真正要检验的是使用结果的那一行

把 `old : R → Bool` 看成旧判据，`new : R′ → Bool` 看成独立提供的新判据。对任意选定的编码对应 `e : R ≃ R′`，逐个检查：

```text
new(e(x)) = old(x)                         （调用者的意思没变）
new(y)    = old(e⁻¹(y))                    （若允许生成新判据，怎样生成）
```

第一行可以用来**验收别人独立写的适配器**。若两边都由同一张错表生成，只证了内部自洽。业务方至少要独立指认一个能区分成功与拒绝的实例。固定超时以后，三元素上只剩两种置换；再指明哪个码表示成功，最后一个码也随之确定。这一条就够，是因为假定三态穷尽、彼此不同、对应可逆。若供应方新增“处理中”，先重开对应问题。

为什么第二行用逆？交换两次恰好复原，用错方向也看不出来。另取三循环 `T ↦ S ↦ D ↦ T`，只看解码器。新码 `D` 来自旧 `S`，逆查得到成功；正查却到 `T`。要让整个程序也正确，还得改超时判据，这正是上表第四行失败的原因。

第 [06 篇](../06-call-sites/REPORT.md)和[设计 §6.5.1](../../amoeba-v1-design.md#651-同样成功查的是同一件事吗)把独立检查放在**请求键和值**上。这里把它放在**返回值的消费者**上。第 [07 篇](../07-art-of-reference/REPORT.md)问还能不能只改月报。三问可以接成一次复核：传对了什么，收到后怎样解释，下次能只改哪一处？

<a id="history"></a>
## 2. 为什么会有这条研究路线

### 2.1 一条线索来自数学家对证明的担心

Voevodsky 在 [2014 年 IAS 自述](https://www.ias.edu/ideas/2014/voevodsky-origins)里讲了两次不同的失败。一篇自己写的论文被多个研讨班使用多年，直到 Deligne 逐步检查讲义，才暴露一个无法按原陈述挽救的引理。另一篇合著中的问题，别人给出反例之后，他仍很久没有被说服。反例能动摇结论，却没有自动定位原证明中错的那一步。

他想继续做高维数学，又不愿靠作者声誉承担越来越长的推导。证明助手必须足够精确，也必须容许数学家使用熟悉的结构和变换。比如两个群由不同底集实现，人们经常沿同构迁移一个定理。机器若只认识底层编码，每换一次表示就要重写大量无关细节；若机器不问沿哪个同构搬，又可能把指定元素搬错。

这和 Amoeba 有一个具体交点。重试反例推翻的是“这份成功证据适用于这个调用者”，不是“循环每次都错”。工具应当指出**第一个没有保持的判断**，而不只报“两份程序不同”。

### 2.2 另一条线索来自一个逻辑问题：相等的证据也有区别吗

[原书导论第 2 页](https://hott.github.io/book/hott-online-82-g578b85c.pdf#page=14)把来路追到 Russell 用类型避开逻辑悖论、Church 把类型和 λ 演算结合。到了 Martin-Löf，重点转为怎样用构造表达数学，给出的构造又怎样计算。

- **1970 年代。** Martin-Löf 的构造性类型论把证明、构造和计算放在同一框架。`a : A` 是一项判断；`a ≡ b : A` 表示按规则即可认同；`p : Id_A(a,b)` 则是系统内部的一件对象，可以对 `p` 本身再提问题。参见原书 §1.1、§1.12 和第 1、2 章史注，以及 [Awodey 的回顾 §1](https://arxiv.org/html/1010.1810v1)。依赖函数和冒号早于 HoTT。
- **1994 / 1998。** [Hofmann–Streicher 的 LICS 反模型](https://lics.siglog.org/1994/HofmannStreicher-Thegroupoidmodelref.html)把类型解释为群胚，把等同证据解释为可逆箭头。同一对端点可以有不同箭头。由此不能从所研究的内涵式规则推出一般的相等证明唯一性 `UIP`。[长文](https://homotopytypetheory.org/references/hofmann-streicher-the-groupoid-interpretation-of-type-theory/)发表于 1998 年。不能推出一般 UIP，不等于每个类型都违反 UIP。
- **约 2006 年，两路独立相遇。** 类型像空间，项像点，等同证据像路径，证据之间的等同像路径的连续变形。Awodey–Warren 把群胚的想法推广到同伦代数中；[2007 年预印本的定理 3.1、§4.1](https://arxiv.org/html/0709.0248v1)说明路径对象、代换稳定性等条件，期刊卷期为 2009 年。它给出相等类型的解释，不是任何模型范畴都自动支持全书。Voevodsky 自述从 2005 年探索通往单价模型的想法，2009 年 11 月公开讲述该模型；[2010 年项目书 §4](https://www.math.ias.edu/Voevodsky/files/files-original/Dropbox/For_the_web_site/univalent_foundations_project_for_website.pdf)明确把从路径到等价的典范映射本身是等价作为公理。早期探索、模型报告和公理表述是三件事。
- **2008 年起。** [Lumsdaine](https://arxiv.org/abs/0812.0409)与 [van den Berg–Garner](https://arxiv.org/abs/0812.0298)独立研究迭代相等类型的高维结构。它们带有弱高阶范畴结构，后一工作还明确证明得到弱 ω-群胚。“弱”指结合、单位等律可以由更高的相等证据协调，并非降低严谨程度。从前要解释逻辑，现在也能从逻辑本身构造几何对象。
- **2011–2013。** 第 6 章史注把高阶归纳类型的一般想法追溯到 2011 年 Oberwolfach 讨论。它让人不只**解释已有的路径**，还能**规定要生成哪些路径**。与此同时，[Kapulkin–Lumsdaine 的单纯集模型](https://arxiv.org/abs/1211.2851)整理 Voevodsky 的构造，给出带单价宇宙的模型和相对一致性结果。模型存在不提供求值算法。

### 2.3 为什么最后写成了一本给人读的书

[IAS 2012–13 专题年](https://www.math.ias.edu/sp/univalent)由 Awodey、Coquand、Voevodsky 组织。[原计划](https://www.math.ias.edu/sp/univalent/goals)分为证明助手、单价性的计算、高阶结构形式化和与集合论基础的关系四组。它们至今仍是理解这条路线的好问题。

据[出版公告](https://homotopytypetheory.org/2013/06/20/the-hott-book/)和[原书前言](https://hott.github.io/book/hott-online-82-g578b85c.pdf#page=6)，Aczel 提议先为纸笔类型论约定术语和写法。大家试着写实例，有些结果已在证明助手里做完，反而要再写回人能理解的推导。工作组就这样写成了书。2013 年 6 月公告，[8 月上 arXiv](https://arxiv.org/abs/1308.0729)。它不是一整套已由同一内核验完的代码。

**这比借一个符号更贴近 Amoeba。** 拿机器可查的一小步，写成人能读懂、能改错的一行；再看机器能否从这一行恢复必要条件。比如读者把 `S` 的意思改掉，能否找到受影响的调用者，而不必学习 `PathP`？若不能，抽象还没完成。

<a id="book"></a>
## 3. 顺着全书走一遍

核对的是[用户所指的在线本 `first-edition-82-g578b85c`](https://hott.github.io/book/hott-online-82-g578b85c.pdf)，492 个 PDF 页面。各章链接按这个文件的物理页定位。[官网](https://homotopytypetheory.org/book/)说明第一版滚动勘误，跨版本请优先按节号、定理号定位。以下 `=` 在讲书时指等同类型，`≡` 指判断相等；**Agda 程序的 `_≡_` 则是路径类型**。

[导论第 3–10 页](https://hott.github.io/book/hott-online-82-g578b85c.pdf#page=15)给出两种读法。把类型当空间，能直接研究路径，这是同伦类型论（HoTT）。拿这种语言和单价宇宙来组织数学，使结构的同构能支撑替换，这是单价基础（UF）的目标。书中专门提醒：单价性**扩大相等能表达的内容**，不是把不同的等价压成同一条。它也不强迫所有论证都拒绝经典逻辑；关键是排中和选择到底对哪些类型提出。

全书的线索是：第 1 章给语言；第 2–4 章问“相同”要提供什么；第 5–7 章学会生成对象、生成相等、限制能看见的差别；第 8–11 章让这些规则接受数学检验；附录 A 回头问机器究竟按什么规则检查。

### [第 1 章　类型论](https://hott.github.io/book/hott-online-82-g578b85c.pdf#page=29)：返回标注究竟承诺什么

§1.1–1.4 区分判断、函数、宇宙、类型族。给定 `x : A`，若表达式 `body` 满足 `body : B(x)`，就能定义依赖函数 `f : Π(x:A). B(x)`。应用后 `f(a) : B(a)`。`B` 不看 `x` 时就是普通函数。这里的 `Π` 读作“为每个输入给一个结果”。

| 要表达的事 | 需要的数学对象 | 不必引入什么 |
|---|---|---|
| 每次正常返回都是响应 | 普通 `A → R` 的结果部分 | 不需要单价性；有副作用的程序还要另述计算语义 |
| 预算 `r` 下，完成次数在 `1…r+1` | 依赖输入的结果族，或返回普通值另证后置条件 | 不必在运行时塞一个证明字段 |
| 交付某个结果和它符合约定的证据 | `Σ(y:R). Good(x,y)`，第二项依赖第一项 | 不是“只知道有一个合格结果” |
| 成功带订单，拒绝带理由 | 不交叠的和类型，或标签配上依赖标签的载荷 | 不推出必须有 `try` 语句 |

§1.5–1.10 的积、依赖对、和、布尔、自然数、递归是这些表示的积木。§1.11–1.12 才将命题和等同放回同一语言。**返回值随输入变，不等于返回类型随输入变。** `费用(订单)` 返回 0 或 8，仍可以总是自然数。若返回的是“这张订单允许的费用”及其根据，类型才引用这张订单。

把已有[设计 §8.7](../../amoeba-v1-design.md#87-同样的-99-元为什么不能用同一个答案)再推一步。只给纯函数 `H` 金额 `z`，同金额各上下文允许的答案要取交集 `K(z)`。数学上可把合格实现写成 `Π(z:可达金额). Σ(b:Bool). b ∈ K(z)`。普通 99 要假，会员 99 要真，`K(99)` 为空，这个函数就填不出来。**给返回类型加再漂亮的标注也补不回没传的会员位。** 调用者先处理会员，才改变了函数面对的问题。现有 [Lean 的 `atPort` 和 `insufficientKey`](../05-local-checks/Local.lean)已覆盖这个核心推理。

方言的 `f(x: A): B` 把“在参数条件下，结果应有这个类型”放在定义附近；不以 `->` 标注返回。这是设计取舍，非书中逐字语法。若再问“不写 `type` 怎么定义类型”，宇宙 `A : 𝒰` 只解释**类型也能被谈论和传入**，并没有规定如何区分别名、新身份、构造子和递归。可以少一个关键字，不能少掉这些不同的承诺；此处不替方言定案。

### [第 2 章　同伦类型论](https://hott.github.io/book/hott-online-82-g578b85c.pdf#page=71)：同一对端点可以有两条不同的路

先看 §1.12 的路径归纳 `J`。固定起点 `a`，要给**每个终点 `x` 和每条 `p : a = x`** 构造 `C(x,p)`，只需给出 `C(a,refl)`。不能先把 `x` 锁死为 `a`，再声称所有自环都是 `refl`。例如下面会用到的圆上，走一圈和原地不动就不同。

§2.1–2.4 从路径的反向、拼接、函数对路径的作用，走到依赖搬运。若 `p : x = y`，`P` 为类型族，就有 `transport P p : P(x) → P(y)`。普通函数用 `ap` 把相等输入送到相等输出；依赖函数的两个结果不一定同型，须先搬到同一边再比较。§2.7 定理 2.7.2 正是这样比较依赖对：先对上第一项，再沿那条对应比较第二项。

§2.9 的函数外延性把全输入逐点相等提升到函数相等。§2.10 公理 2.10.3 说，在单价宇宙 `𝒰` 中，典范映射

```text
idtoeqv : (A =𝒰 B) → (A ≃ B)
```

本身是等价；其逆通常写作 `ua`。中文也译“单值性”，本文称**单价性**。它不是“任意两个相同字段的类型自动合并”。不是判断相等，不是把 `S` 证明成 `D`，也不是规定每对类型至多有一种对应。

最小例子：布尔类型到自身有恒等与取反两种等价。分别沿其宇宙路径搬 `true`，得到 `true` 和 `false`。如果两条路径一样，就会得到相同的结果。**两端的类型名字完全一样，选择哪条路仍是数据。** §2.14 把这个观察推广到携带运算的结构；§2.15 用“怎样使用”描述对象。

Amoeba 应用：一个字段叫 `状态`，类型也仍叫 `响应`，不能据此命中旧的业务判断。要知道旧、新标签怎样对应。若只关心超时，交换 `S,D` 不影响结论；若要放行订单，则要再问成功判据。

### [第 3 章　集合与逻辑](https://hott.github.io/book/hott-online-82-g578b85c.pdf#page=119)：知道有解，能否替人挑一个

§3.1、§3.3 的“集合”指任意两点之间的相等证据至多一种；“纯命题”指任意两个见证相等。§3.7 的命题截断 `∥X∥` 只保留 `X` 有见证这件事。它不会自动给出一个通用的 `∥X∥ → X`。若已经知道 `X` 是纯命题，推论 3.9.2 则允许恢复唯一意义上的选择。

例 3.1.9 用布尔取反证明宇宙不总是集合。定理 3.2.2 用无不动点的互换说明，不能对所有类型统一给出 `¬¬A → A`。引理 3.8.5 再用“两元素类型及其所有可能身份”构造选择反例。它们没有否定普通有限表的查找，也不等于否定只针对纯命题的经典逻辑。

对照[设计 §4.7.2](../../amoeba-v1-design.md#472-有共同改法能自动选一个吗)：两个可互换的副本任选一个都合规，工具看见的数据在互换下不变，单选结果却必须跟着换。确定且尊重这一对称性的选择不可能存在。可以返回候选集、提供额外角色，或明确接受按编号选。**有可行方案、交出一份方案、交出一份不靠隐藏编号的方案，是三种接口。** 第 07 篇已证明其有限模型，不必诉诸高阶同伦才能检查它。

### [第 4 章　等价](https://hott.github.io/book/hott-online-82-g578b85c.pdf#page=143)：有两个转换函数还差什么

§4.1 定理 4.1.3 表明，朴素的“逆函数加两份逆律证据”整体未必是纯命题。它足以用来建立等价，却不适合原封不动地充当“这个函数是等价”这项性质。§4.2–4.5 比较半伴随等价、两侧可逆和可缩纤维。对 `f : A → B`，`fib_f(b) = Σ(a:A). f(a)=b`。每个纤维可缩，就是每个目标都有一个中心，且纤维中所有点都能与这个中心认同。对集合，这回到每个目标恰有一个原像。

**直接用来审查适配器。** 把响应降成“是否超时”：真这一格只有 `T`，假这一格有 `S,D`。这是有用的满射，却不是可逆翻译。反过来把每个“非超时”都补作“成功”，只能保证降回布尔值不变，不能还原拒绝。§4.6–4.8 区分满射、嵌入、等价和按纤维分类；§4.9 解释单价性如何推出函数外延性。它们都不给出两个任意程序的等价判定器。

### [第 5 章　归纳](https://hott.github.io/book/hott-online-82-g578b85c.pdf#page=163)：一种返回情况增加时，谁有义务处理它

§5.1–5.5 从自然数到树形的 W 类型、同伦初始代数。一个归纳定义不只列出构造子，它规定怎样对所生成的对象做递归、证明性质，以及这些操作在构造子上怎样计算。§5.6–5.8 讨论可接受的定义、索引族和相等类型。向量的长度是索引，不能用长度 2 的数据冒充长度 3。

对 Amoeba，若将来增加“处理中”，先找**消费响应**的定义：重试是否继续，计费是否触发，图上有哪些出口，哪些证明做过穷尽分类。困难不在枚举上多一行，而在原先把其余情况都叫作成功的地方。`omit`、模拟响应耗尽、正常返回拒绝分属不同层，不能凑成一种业务枚举。对任意 `while` 还得另找递减量或保留未决；对语法树的归纳不能证明业务循环终止。

### [第 6 章　高阶归纳类型](https://hott.github.io/book/hott-online-82-g578b85c.pdf#page=193)：允许合并时也规定怎样使用合并后的东西

**商是什么？** 把整数按相差 12 的倍数分组，得到钟面。13 点和 1 点属于同一组。“下一小时在哪格”可以在钟面上算；“已经过了几天”不行。不是算得不够聪明，输入已经没这个区别。要知道天数，就保留日期或原来的小时数。

§6.1–6.8 让定义能生成点、路径、路径之间的路径。圆由一点 `base` 和一条 `loop : base = base` 生成；二维球面可以给一个点和一条从常值路径到自身的二维路径；环面还规定两条环路按两个次序走可以认同。§6.8 的推出（pushout）把两边沿公共部分接起来，定义接合后的映射时须说明公共部分怎样对上。§6.9–6.10 的**集合商**除代表、关系给出的路径，还明确要求路径之间相等。引理 6.10.3 给出可复用的检查方法：若目标 `B` 是集合，函数 `f : A → B` 能经商 `q : A → A/R` 定义，当且仅当它在所有 `R` 相关的代表上同答。

```text
先合并 S 和 D，再问 timeout：可以。     timeout(S) = timeout(D)
先合并 S 和 D，再问 ok：不可以。          ok(S) ≠ ok(D)
```

这里的“商”无需先找到排序、归一化或唯一代表。若审计要保留两段不同来源，即使它们在某一观察下同答，也得把来源作为另一个可查对象保存。集合商不替你保留每一条合并理由，更不是自动生成版本历史。§6.11–6.13 继续研究代数、展开引理和高阶定义的合法性；不是任意加一条等式就有一致的演算。

### [第 7 章　同伦层级](https://hott.github.io/book/hott-online-82-g578b85c.pdf#page=235)：把“忘掉什么”说准确

§7.1–7.3 递归定义层级：`−2` 是可缩，`−1` 是纯命题，`0` 是集合，`1` 允许两点之间有多种路径，但路径构成集合。Hedberg 定理 7.2.5：若相等可判定，则该类型是集合，逆命题不能白拿。截断的价值在于一种保证：要映到相应层级的目标，可以通过截断。§7.4–7.7 将这套思路推到余极限、连通性、分解和模态。

**容易误借的地方：** `T/S/D` 已是集合；对它做 0-截断，仍能区分三个码。把它缩成是否超时是**另选关系做商**。把一整条日志只显示条数是**投影**。把“存在一份合规日志”从日志本体中分离，才靠近**命题截断**。三者都在减少信息，但允许的下游操作不同。可直接借的是在每个摘要旁说明能回答哪些问题，不是给每层图贴一个同伦维数。

### [第 8 章　同伦论](https://hott.github.io/book/hott-online-82-g578b85c.pdf#page=273)：为什么绕一圈能算出整数

这是“合成”的意思：不先挑圆的坐标、拓扑和连续函数实现，从生成圆的规则出发。§8.1 的证明值得走完，因为后面的立方实验只换了其中一件东西。

1. 在基点挂上一摞整数。规定沿 `loop` 正绕一圈，整数加一。加一有逆，所以是等价；单价性把这个等价变成宇宙中的路径。圆的递归原则给出整族 `code : S¹ → 𝒰`。这是螺旋覆盖的类型论写法。
2. **编码：** 给一条 `p : base = x`，沿 `p` 搬运整数 0，得到 `code(x)` 的元素。走反方向就是减一。
3. **解码：** 在基点把整数 `n` 变回正绕或反绕相应次数的路径。要扩展到整个圆，必须验证绕过接缝时，加一与多走一圈一致。这是构造里真正要做的工作。
4. **证明两次往返。** 只证明“绕 n 圈读出 n”还不够，可能漏了另一种读数相同的环路。把问题推广到所有终点 `x`，才可对起于 `base` 的路径归纳。定理 8.1.9 得到 `(base = x) ≃ code(x)`；推论 8.1.10、8.1.11 给出 `ΩS¹ ≃ ℤ` 与 `π₁(S¹) ≅ ℤ`。一般同伦群还要取迭代环路空间的 0-截断，不能总把它和环路空间本身画等号。

§8.2–8.8 进一步讨论悬挂、纤维长正合列、Hopf 纤维化、Freudenthal、van Kampen、Whitehead 等结果。§8.9 引理 8.9.1 提炼编码—解码法。这里的 `code` 是一族随位置变化的类型，不是一张预先知道全部路径的查表。

[§8.10 定理 8.10.4](https://hott.github.io/book/hott-online-82-g578b85c.pdf#page=318)把直觉说得更一般：在连通且已选基点的空间上，覆盖对应于带基本群作用的集合。白话说，记住基点上有哪些东西，以及绕各个圈回来会怎样重排它们，就能刻画覆盖。取底空间为圆，就只要给出一个集合和一个可逆的重排。由此才有理由试下面的三态版。

**对 Amoeba 的检验：** 若把整数那摞东西换成三个响应，绕一圈互换 `S,D`，两圈后恢复原码。现在只读得出奇偶，且从 `T` 出发连奇偶都读不出。一个能观察到变化的编码未必完整；把它当完整的版本历史会丢失信息。反过来，若只问成功判据是否被颠倒，奇偶就够。这是下面实跑的例子，不是把重试的 `while` 当作数学上的圆。

### [第 9 章　范畴论](https://hott.github.io/book/hott-online-82-g578b85c.pdf#page=321)：结构到底包括什么

§9.1–9.4 的预范畴有对象、箭头和复合。单价范畴还要求从对象相等到对象同构的典范映射是等价。§9.5 的 Yoneda 引理刻画所有合适的、彼此自然相容的探测，不是“测了若干调用点就能判定实现相等”。§9.8 定理 9.8.2 对**标准的结构概念**给出结构同一性原理，§9.9 的 Rezk 完备化让预范畴以普遍方式进入单价范畴。另见[作者的论文及 Coq 证明说明](https://arxiv.org/abs/1303.0584)。

回到三种结构。在相同三元素集合上，允许的自同构数依次是：

| 承诺保留 | 还有哪些重命名合法 | 数量 |
|---|---|---:|
| 仅有三个码 | 任意置换 | 6 |
| 再有 `timeout` | 固定 `T`，其余可换 | 2 |
| 再有固定的 `ok` | 还要固定 `S`，于是也固定 `D` | 1 |

因此同一个置换可以是底层集合的等价、重试接口的等价，却不是固定成功语义的接口等价。若新接口携带的是**搬过的** `ok′`，就要比较两个不同结构，不能沿用第三行的自同构结论。哪些观察算在结构里，仍由业务要求决定。

### [第 10 章　集合论](https://hott.github.io/book/hott-online-82-g578b85c.pdf#page=355)：集合足够时就停在集合

§10.1–10.4 从同伦意义的集合发展集合范畴、基数、序数和良序。§10.5 另造累积层级 `V` 来表达元素隶属；定理 10.5.11 在书中所述宇宙和选择公理条件下给出 ZFC 模型。它没有把所有类型变成传统集合，也不意味着工程代码必须选择一种新的数学基础。

Amoeba 的响应表、已知键的允许集、预算差值、有限冲突对用普通集合、函数就能说清。`{日报, 月报}` 和 `{甲, 乙}` 都有两个元素，不会因此知道哪一个是月报。需要的是对应，不能用基数代替。此章对当前实现没有新增机制的要求。

### [第 11 章　实数](https://hott.github.io/book/hott-online-82-g578b85c.pdf#page=387)：同名对象也可能要求不同前提

§11.1–11.4 从有理数出发，分别研究 Dedekind 分割和 Cauchy 完备化。后者同时生成数和“在给定精度内接近”的关系。书中有从 Cauchy 实数到 Dedekind 实数的嵌入；引理 11.4.1 给出足以让两者吻合的额外条件。不能不问构造背景就互换。§11.5–11.6 再研究紧致性和超现实数。

这对现有费用例子的借鉴很有限，却提供了一个有效反问：数学整数元、十进制定点、二进制浮点，哪几种运算和比较能原样搬？`99.995` 元若先按十进制四舍五入到分就是 `100.00`，先比较原数则没满百。这里甚至无需浮点误差就能分叉。现有例子假设整数元；这个反例只在扩展输入时适用。不建议为此引进实数构造。

### [附录 A　形式系统](https://hott.github.io/book/hott-online-82-g578b85c.pdf#page=439)：能读、能检查、能求值各凭什么

§A.1–A.2 用两种风格呈现形式规则，还区分补全省略信息的 elaboration 与检查推导。§A.3 加入函数外延性、单价性和高阶归纳类型。[§A.4 推论 A.4.6、A.4.7](https://hott.github.io/book/hott-online-82-g578b85c.pdf#page=454)中关于基础系统的典范性和检查可判定性，不能直接搬到扩展系统。[下一页](https://hott.github.io/book/hott-online-82-g578b85c.pdf#page=455)把能否补充计算规则、恢复典范性列为当年的开放问题。**这正是从原书读到立方类型论的入口。**

对 Amoeba，允许只写返回标注，不等于检查器能从 `omit` 唯一恢复所有参数类型，更不等于可以把某个猜测存成事实。可以把“读到了什么、根据什么补出了什么、独立检查通过了什么、执行得到了什么”分开；不需要把全部推导语法都加给作者。

<a id="cubical"></a>
## 4. 立方类型论究竟多给了什么

### 4.1 证明一个结果，与直接算出一个结果

在[书的 §2.10，印刷页 90](https://hott.github.io/book/hott-online-82-g578b85c.pdf#page=102)，`ua(e)` 有一条**命题层的计算律**：沿它搬 `x`，结果等于 `e(x)`。这比“存在一个搬运”强，已经给出对应及其行为定理。但是把 `ua` 当成没有归约规则的公理常量，求值器看到 `transport (ua e) x` 时，可以停在那里。你能用定理改写它，不等于它自己化简。普通加法和原有归纳规则并未因此停止工作。

若只需要 `e(x)`，直接调 `e` 就好。立方路线的价值出现在**同一条等价要穿过一个复合的依赖表达式**时。比如把响应类型从 `R` 换成 `R′`，`R → Bool` 的判断、接受判断的更大结构、结构上的定理都要跟着换。返回的值要正向编码，接受这个值的判断器要逆向解码。立方类型论给路径和搬运以计算规则，让它们能穿过这些构造。

`blank.pdf` 最后一页举的取反例子，可在 [v0.9 的布尔库](https://github.com/agda/cubical/blob/v0.9/Cubical/Data/Bool/Properties.agda#L50-L64)核对：沿取反路径搬 `true`，`nfalsepath` 只用 `refl` 就通过。同一个文件又证明了 `isSetBool`。这两件事并不矛盾：`true` 到自身的路径在 **Bool 内**，取反和恒等两条不同的路径在**以 Bool 为点的宇宙内**。

### 4.2 为什么叫“立方”

以本次运行的 Cubical Agda 为准，参见 [2.8.0 手册](https://agda.readthedocs.io/en/v2.8.0/language/cubical.html)和 [CCHM §§3–7](https://arxiv.org/html/1611.02108v1)。

- **维度 `i : I`。** 有端点 `i0,i1`。一个方向是一条线，两个独立方向给一个方形，三个给一个立方体。这里的 `I` 不是浮点时间、布尔开关或业务版本号。Agda 的区间有反向、交、并等 De Morgan 运算，属于自己的 sort。
- **`PathP A a b`。** `A` 沿 `i` 可以变化；起点必须是 `a : A i0`，终点必须是 `b : A i1`。当 `A` 不变时回到普通路径。端点由检查器核对，不是任意 `I → A` 都能冒充给定两点间的路径。
- **`transp`。** 沿类型变化把起点的数据带到终点。广义形式还指定在哪些面上必须不变。传一个值是一种情况，把判断器整体传过去是另一种。
- **`hcomp` 和填充。** 给同一类型中的底和相容侧面，`hcomp` 给对面；填充还给中间各层。想象已知方形底边和左右边，求一条能接上的顶边。不是给出四条互相矛盾的边，再请机器证明它们相容。更不是替业务猜缺失值。
- **`Glue`。** 以一个类型为底，在指定的面上用已知等价贴上另一个类型。库中 `ua e i` 在起点用 `A` 与 `e : A ≃ B`，终点用 `B` 与恒等等价。`Glue` 的计算规则知道这条对应，因此能够在搬运时使用它。`e` 仍是输入。

**圆的 `loop` 与这里的 `i` 不是同一件事。** `loop` 是某个类型里的闭路。`i` 是在演算里描述路径的坐标，端点不同，不自动成环。原书 §6.3 作为高阶归纳类型构造的可缩区间，也不同于 Agda 的原始维度对象。书中相等类型已有 `refl` 和 `J`，不是所有路径都靠外加公理。CCHM 在更丰富的原始规则上证明单价性；Cubical Agda 中，`ua` 是库里的定义。

最短的收益是函数外延性。已知每个 `x` 都有 `p(x) : f(x) = g(x)`，那么在维度 `i` 处给出函数 `x ↦ p(x)(i)`。令 `i` 取两端，恰是 `f`、`g`。没有从几个测试猜出全称结论；逐点的证据早已给齐。

### 4.3 哪些定理真正改变了计算能力

| 工作 | 它给出的结果 | 不要扩大为 |
|---|---|---|
| [Bezem、Coquand、Huber，TYPES 2013，2014 出版](https://drops.dagstuhl.de/entities/document/10.4230/LIPIcs.TYPES.2013.107) | 在构造性元逻辑中做立方集模型，解释积、和、等同、宇宙、圆与命题截断等 | 已经给所有 HoTT 实现写了求值器 |
| [Cohen、Coquand、Huber、Mörtberg，CCHM](https://drops.dagstuhl.de/entities/document/10.4230/LIPIcs.TYPES.2015.5)，[预印本 2016](https://arxiv.org/abs/1611.02108)，文集 2018 | 在具体立方演算中证明函数外延性与单价性；原文 §7.2 定理 9、推论 11 说明 `unglue` 和单价性的关系 | 所有类型等价自动变成判断相等 |
| [Huber，典范性](https://arxiv.org/abs/1607.04156) | 对其系统，只有维度名变量的上下文中，自然数项判断相等于某个数码，特别包括闭项 | 任意有副作用或一般递归的程序都终止 |
| [Coquand、Huber、Mörtberg，2018](https://arxiv.org/abs/1802.01170)；[Cubical Agda](https://doi.org/10.1017/S0956796821000034) | 发展若干高阶归纳类型的构造语义和计算；Agda 的变体将组合拆为同质组合与广义搬运 | 随意写一组业务等式都能安全作新归约规则 |
| [Sterling、Angiuli，LICS 2021](https://arxiv.org/abs/2101.11479) | 对一种**笛卡尔**立方类型论证明正规化，得到判断相等可判定及类型构造子单射性 | 所有立方实现、所有证明搜索和所有程序等价都可判定 |
| [Bocquet，2023，2025 修订稿定理 66](https://arxiv.org/html/2311.05849v2#Thmthm66) | 对其 HoTT 初始模型证明闭布尔项有到真或假的等同证据，即同伦典范性 | 原公理项必定按定义化简成布尔字面量 |

这几行研究的演算不全相同。**可带证据改写、可按定义化简、检查器能判相等、实际算得完**要分别问。还有第五问：能否替人找到证明？

[Doré、Cavallo、Mörtberg 的 2026 年论文](https://arxiv.org/abs/2402.12169v5)和实验工具 [cubetac](https://github.com/maxdore/cubetac)、[dedekind](https://github.com/maxdore/dedekind)专门研究怎样拼合已知立方块来满足给定边界。论文用约束求解做启发式搜索，也在[定理 3.23](https://arxiv.org/pdf/2402.12169v5#page=19)证明其简化语言中一般的 Kan 求解问题不可判定。给定相容的开盒子运行 `hcomp`，和给定目标边界要求自动找到一整段构造，不是同一问题。没有搜到解，不得报告无解。

<a id="agda"></a>
## 5. 实验：让检查器搬一个返回值，再搬一个判断器

使用 [Agda 2.8.0](https://github.com/agda/agda/releases/tag/v2.8.0) 和 [agda/cubical v0.9](https://github.com/agda/cubical/tree/v0.9)，按库的[兼容表](https://github.com/agda/cubical/blob/v0.9/README.md)配对。只在临时目录检查，未改变 Amoeba 的依赖或后端。以下是完整的 `Return.agda`，不是拟议中的 Amoeba 源码。

把第 8 章螺旋覆盖中的 `ℤ` 换成 `R`，把“加一”换成 `flipSD`。`Reply` 是圆上的类型族。基点只有一个，走完一圈还是同一个类型，但内部两个标签换了位置。`Across f g` 问：沿**指定的那次**换码，能否把旧判断 `f` 接到新判断 `g`？

```agda
{-# OPTIONS --safe --cubical --guardedness #-}
module Return where

open import Cubical.Foundations.Prelude
open import Cubical.Foundations.Equiv using (_≃_)
open import Cubical.Foundations.Univalence using (ua; ua→; ua-gluePt)
open import Cubical.Functions.Involution using (involEquiv)
open import Cubical.Data.Bool using (Bool; true; false; true≢false)
open import Cubical.Data.Empty using (⊥)
open import Cubical.HITs.S1.Base using (S¹; base; loop)

data R : Type where T S D : R

flipSD : R → R
flipSD T = T
flipSD S = D
flipSD D = S

twice : ∀ x → flipSD (flipSD x) ≡ x
twice T = refl
twice S = refl
twice D = refl

e : R ≃ R
e = involEquiv {f = flipSD} twice

Reply : S¹ → Type
Reply base = R
Reply (loop i) = ua e i

ok timeout : R → Bool
ok S = true
ok _ = false
timeout T = true
timeout _ = false

moved : R → Bool
moved = subst (λ x → Reply x → Bool) loop ok

value : subst Reply loop S ≡ D
value = refl

meaning : moved D ≡ true
meaning = refl

Across : (R → Bool) → (R → Bool) → Type
Across f g = PathP (λ i → Reply (loop i) → Bool) f g

necessary : {f g : R → Bool} → Across f g → ∀ r → f r ≡ g (flipSD r)
necessary p r i = p i (ua-gluePt e i r)

sufficient : {f g : R → Bool} → (∀ r → f r ≡ g (flipSD r)) → Across f g
sufficient = ua→ {e = e} {B = λ _ → Bool}

retryOK : Across timeout timeout
retryOK = sufficient λ { T → refl ; S → refl ; D → refl }

fixedFails : Across ok ok → ⊥
fixedFails p = true≢false (necessary p S)

movedOK : Across ok moved
movedOK = sufficient λ { T → refl ; S → refl ; D → refl }
```

### 5.1 哪些东西是算出来的，哪些是证明出来的

- `value` 和 `meaning` 只写 `refl` 就通过。检查器确实把这两个**具体**表达式算到足以认定端点相同。`moved` 的定义没有为 `D` 手写一个分支。搬一个输入为 `R` 的函数时，输入要逆向解释。这次交换恰是自己的逆。
- `necessary` 让参数沿 `ua-gluePt` 一起移动。起点得到 `f(r)`，终点得到 `g(flipSD(r))`。`sufficient` 用库中已有的 `ua→` 从逐点判据造回相容路径。两项给出可构造的双向蕴含，没声称两段证明按定义互逆。见[库的实际定义](https://github.com/agda/cubical/blob/v0.9/Cubical/Foundations/Univalence.agda)。
- `retryOK` 证明超时判据可保持原样。`fixedFails` 比“这次没找到证明”更强：假如旧成功判据可保持，代入 `S` 就得到 `true = false`。`movedOK` 证明搬过的判断可行。`Across ok moved` 是两端判断不同的一次迁移，不是说绕圈后旧判断自己保持不变。
- 两组工作相互补充。Agda 核对三态模型中的数学推导；Python 运行工作树里真正的解析、分析和模拟。没有证明 Python 模拟器实现了这份 Agda 模型，也没有连接订单服务。

**两个故意做错的对照。** 在另一个模块导入 `Return`、`Prelude`、`loop` 与 `true`，写 `wrong : ok (subst Reply loop S) ≡ true` 和 `wrong = refl`，Agda 报 `false != true`。另试把任意类型 `A,B`、任意等价 `e` 与元素 `x` 的 `transport (ua e) x ≡ equivFun e x` 直接写成 `refl`，得到 `UnequalTerms`；改用库里的 `uaβ e x` 通过。原因是抽象的 `B` 上还留有一次搬运，[库里 `uaβ` 用的是 `transportRefl`](https://github.com/agda/cubical/blob/v0.9/Cubical/Foundations/Univalence.agda#L208-L209)。后一个失败否定的是这份 `refl` 写法，不是否定等式。前一个失败另有 `fixedFails` 证明其不可行。

<a id="sip"></a>
### 5.2 更有用的实验：不用圆，把整份接口上的证据一起搬

只想换码，不需要先造一个圆。直接把公开接口定义为“响应类型、是否超时、是否成功”。新接口的 `accept` 由人按新协议单独写，不调用 `moved`。再请库的[结构自动化](https://github.com/agda/cubical/blob/v0.9/Cubical/Structures/Auto.agda)和[结构同一性原理](https://github.com/agda/cubical/blob/v0.9/Cubical/Foundations/SIP.agda)工作。下面完整的 `Interface.agda` 复用上一段的三态定义和证明。

```agda
{-# OPTIONS --safe --cubical --guardedness #-}
module Interface where
open import Return
open import Cubical.Foundations.Prelude
open import Cubical.Foundations.SIP using (sip; TypeWithStr)
open import Cubical.Structures.Auto using (autoUnivalentStr)
open import Cubical.Data.Sigma using (_×_; Σ; _,_; fst; snd)
open import Cubical.Data.Bool using (Bool; true; false)

Ops : Type → Type
Ops X = (X → Bool) × (X → Bool)

API = TypeWithStr ℓ-zero Ops

accept : R → Bool
accept D = true
accept _ = false

old new : API
old = R , timeout , ok
new = R , timeout , accept

change : old ≡ new
change = sip (autoUnivalentStr Ops) old new
  (e , necessary retryOK , λ { T → refl ; S → refl ; D → refl })

reuse : (P : API → Type) → P old → P new
reuse P = subst P change

Example : API → Type
Example (X , slow , good) = Σ X (λ x → (slow x ≡ false) × (good x ≡ true))

sample : Example new
sample = reuse Example (S , refl , refl)

check : fst sample ≡ D
check = refl
```

**分工在哪里？** 人给出 `e`，说明两个操作分别怎样保持。`autoUnivalentStr` 识别这份由函数和积组成的结构，`sip` 将保结构的等价变成整份接口的相等路径 `change`。此后，`reuse` 对同一理论中任意写成 `P : API → Type` 的性质或构造都适用，不必逐个为它们再写一份迁移函数。

`Example` 要交出一个**具体码**和它**不超时、且成功**的两项证据。用 `S` 和两份自反证明交付旧样例。检查器接受迁移后的整个依赖对，且仅用 `refl` 就核实新样例的码是 `D`。没有给 `reuse` 编写如何换码、如何重做两项证明的分支。这正是第 1 章的 `Σ`、第 2 章的搬运和第 9 章的结构同一性合用时多出的能力。

**反向试验。** 保持 `e`，把 `sip` 的两端都指定为 `old`，复用同一组逐点证明。检查器在 `S` 分支报 `true != false`。`old ≡ old` 本身当然有自反证明；失败的是**指定交换 `S,D` 的那条路**。这也解释为什么不能只存一对版本名。

**边界。** `P` 能用的是抽象接口，不是任意外部脚本。若性质还指名某个原始字节、数据库行、某次真实请求，必须先把相关数据和对应纳入结构，或在外部另证。上面的 `sample` 不保证真实供应方会发来这个码。

### 5.3 与 Lean 4 的差别在哪里

用普通 Lean 4 可以表示显式双射，写返回值依赖输入的函数，做商，证明适配器保持 `timeout`，再给出不保持 `ok` 的反例。**这些业务结论不需要 Cubical。** 差别在于能否把两个不同的对应直接当成同一对类型间、计算结果不同的内建相等证明。

Lean 的 [`Eq` 是命题](https://lean-lang.org/doc/reference/latest/Basic-Propositions/Propositional-Equality/)，[同一命题的证明在定义上无关](https://lean-lang.org/doc/reference/latest/The-Type-System/Propositions/)。用 Lean 4.36.0 检查下面两个命题，均无需公理。第一个说明：只为正确编码过的输入恢复判断，证明 `decode` 在 `encode` 之后复原就够了。第二个给出内建相等的限制。

```lean
theorem preserve {A B : Type} (encode : A → B) (decode : B → A)
    (back : ∀ x, decode (encode x) = x) (old : A → Bool) (x : A) :
    (old ∘ decode) (encode x) = old x :=
  congrArg old (back x)
#print axioms preserve

theorem noTwoDecodings (d : (Bool = Bool) → Bool → Bool)
    (p q : Bool = Bool) (hp : d p true = true) (hq : d q true = false) : False :=
  Bool.noConfusion (hp.symm.trans hq)
#print axioms noTwoDecodings
```

`hp` 与 `hq` 可以直接串起来，正因为 `p` 与 `q` 在这里不能给出两个不同分支。若把参数改成**两份转换数据**，恒等和取反就能区分。不要给普通 Lean `Eq` 硬加全宇宙单价公理；也不要把这个限制误读为 Lean 不能验证换码。一个系统把对应保留为显式数据，另一个让它也能作为宇宙路径参与依赖计算。

<a id="reuse"></a>
## 6. 回到 Amoeba：什么时候可以把旧结论带到新版本

### 6.1 先分清四种关系

| 实际拿到了什么 | 可以怎样复用 | 可推翻它的例子 |
|---|---|---|
| 可逆的表示对应 `e` | 迁移值；要迁移判据，再检查 `new ∘ e = old` | 交换 `S,D` 保留重试而颠倒旧成功判断 |
| 丢信息的投影 `q` | 仅复用在每个纤维内同答的观察 | `S,D` 都非超时，却只有一个成功 |
| 在约定观察下的单向精化 | 在假设一致时，允许从模型到实现继承对所有允许行为成立的安全性质 | 拒绝全部请求也可能没有违规轨迹；进展要另证 |
| 当前行为相符，另承诺能继续编辑 | 每种指定编辑要交出同一份能同时满足所有入口的改稿 | 两个预算合成一处，月报能降，日报不能同时不动 |

**返回值至少要分几类？** 在三态样例上，把所有约定的确定观察组成一行，答案完全相同才合并。任何能恢复这些答案的摘要都不能再合并两行，否则同一个摘要要给出两种答案；反过来，保留行号就能查回所有答案。只问预算耗尽后还重不重试，所有行都答“不”，一类够。还有预算、只问重试，要分 `T` 和 `{S,D}` 两类。再问成功，三类都要保留。这里只算这几问，不包括原码透传、审计或新增观察。它是[设计 §4.5](../../amoeba-v1-design.md#45-事实需要分清改法可以共用)的直接应用，不是依赖 Cubical 的新定理。

表中最后一行是[设计 §4.7](../../amoeba-v1-design.md#47-怎样验收一份可继续修改的抽象)的单向量词 `∀编辑 e，∃改稿 b，∀情境 x`。复跑 [07 的对照](../07-art-of-reference/replay.py)：改前 162 例相同；一起降为 1，月报 0/81 不符、日报 9/81 不符；只降月报，两个入口 0/162 不符。这里甚至没有可逆换码，不能直接套单价性。

返回的是共享对象时，写别名能否在另一端读到、冻结后谁还能写也可能属于观察。返回的是一次请求时，事件顺序、键和值、状态演化或是否终止也可能重要。要证明这种程序可替换，先把需要的语义说出，再证明关系在相关上下文中保持。把两次执行各自投影成最后一个整数，无权替外部调用和对象身份背书。见[设计 §4.1–4.3](../../amoeba-v1-design.md#41-人决定观察什么)和[别名、冻结与副本](../../amoeba-v1-design.md#532-另取一个名字还是另做一份副本)。

### 6.2 一个能查多次迁移的判据：绕一圈，谁必须回到原处

第 07 篇的 [`transport`](../07-art-of-reference/Edits.lean)已问过：不同途径到达同一视图，带来的行动是否一致？这里把对象换成**某个消费者正在复用的判断**，并给出一项小规模可行的检查。下面是集合和可逆映射的推导，不是新发现的 HoTT 定理，也不是工具已经具备的功能。

设版本之间每条允许的转换都有明确逆，且逆向和复合也都是允许的路线。路径 `p` 沿途复合为 `e_p`。固定源版本 `A` 上的判据 `f`，沿 `p : A → B` 得到 `f_p = f ∘ e_p⁻¹`。则：

> 向每个可达版本搬运 `f` 时结果与所走路线无关，当且仅当每条从 `A` 回到 `A` 的允许闭路 `c` 都满足 `f ∘ e_c = f`。

必要：比较闭路与不动。充分：若 `p,q` 到同一版本，先走 `p` 再沿 `q` 返回。把 `f ∘ e_q⁻¹ ∘ e_p = f` 两边右合成 `e_p⁻¹`，即得 `f_q = f_p`。注意**只要求这条判断回来不变**。不要求每个对象原封不动，更不要求把所有路线抹成同一条。

在有限版本图上，从源点沿一棵生成树先给每个可达版本算一份判据。再对每条非树边 `e : U → V` 检查所有 `x` 是否满足 `f_V(e(x)) = f_U(x)`。在三态例子中，每条非树边只需查三行。发现反例就给出两条到达 `V` 的路线和一个区分它们的输入；全部通过则沿任意路线逐边代入即可。版本有限不代表输入有限，不能穷举时仍须证明或保留未决。若各版本已独立写了判据，还须直接比对这些判据，不能让树生成的答案自己当预期。

**最小反例：** 两条路线都回到同一签名，一条不换码，另一条交换 `S,D`。询问 `timeout` 时两条路线都能用；询问 `ok` 时，给出一次 `S` 就能区分。若只保存源、目标类型名，区别已经被抹掉。若只缓存已证实沿所有路线不变的超时性质，则没必要为每条路线存一份。

这个判据有三个边界。第一，所有路线都一致也可能一起错，需要独立业务锚点。第二，有损映射没有逆，改查纤维内同答、模拟关系或精化。第三，若要保留证据自身的高阶差别，上述普通集合中的逐点等式未必提供全部相干性。网络发送、真实扣款和丢弃历史一般都不属于这里的可逆边。

### 6.3 先做哪件事，做到哪里停

1. **把返回判据放进原有的独立对照。** 对已有的 `T,S,D`，在请求键值之后，再问每个结果触发什么。保留“只换码”“换码并更新消费者”“超时也换错”三个对照。若实现已在外部边界统一解码，就检查该边界，别在每个调用处重复一张表。
2. **需要跨版本复用时，才交出对应。** 一份最小记录可以只写：旧观察、新观察、使用的对应、同答依据或首个反例。只保超时就只沿用重试结论；未验证成功语义就明确报未决。已有 §5.2.1 从原题反查和 §9.7 变更复核可以承接，不必增加关键字。
3. **只有反复迁移依赖结构时，再比较工具。** 选两个真实的表示、两个消费者和一次换表示后的修改。先用显式映射与 Lean，另用 Cubical Agda 的 `ua`、`PathP`。固定同一批反例，比较独立需要填写的对应、改一次波及几处、错误能否落到消费者、干净环境检查成本。少掉的是重复推导而非业务条件，才值得扩大实验。若只是换三个码，显式函数更容易读。

举例，理想的诊断可以是：**“重试次数的依据仍可用。放行依据不可用：旧 `S` 经这条转换得到 `D`，现有调用者把它判为不成功。请核对供应方的成功码或此处的解码。”** 这不是现有 CLI 输出。它给读者的是一处可改的位置，而非一条高维类型错误。

<a id="progress"></a>
## 7. 书以后，哪些事情真的做成了

除了第 4 节的计算路线，还有四条相互影响的线。这里区分原定理、新证明、机器核验和实际求值。

### 7.1 从经典结果的新证明，走到能反哺其他数学的办法

- **圆与黏合。** [2016 年 Blakers–Massey 机器证明](https://arxiv.org/abs/1605.03227)研究把两边沿公共部分黏合后，能从局部连通性推出多强的整体结论。随后 [Anel、Biedermann、Finster、Joyal](https://arxiv.org/abs/1703.09050)明确说其证明受 HoTT 启发，把结果推到任意高阶拓扑斯和相应模态。这是比“把一个旧定理录入电脑”更强的实例。不要倒推任意软件模块拼起来就自动正确。
- **从留空的 `k` 到算出的 `−2`。** [原书定理 8.10.1](https://hott.github.io/book/hott-online-82-g578b85c.pdf#page=317)只得到某个 `k`，使 `n ≥ 3` 时 `πₙ₊₁(Sⁿ) ≅ ℤ/kℤ`。作者写明当时尚未核实 `k=2`。这正是“若能运行证明就好了”的历史现场。[Brunerie 2016 年博士论文](https://arxiv.org/abs/1606.05916)给出 `π₄(S³) ≅ ℤ/2ℤ` 的合成证明。[Ljungström、Mörtberg，LICS 2023](https://arxiv.org/abs/2302.00151)完成修改版的 Cubical Agda 形式化，并在一串简化定义中把一个整数实际算到 `−2`。`2` 和 `−2` 在整数中生成同一个子群，给出同一个商。算完的是简化项，不是原始定义。[可读证明入口](https://agda.github.io/cubical/Cubical.Papers.Pi4S3.html)。
- **从一个空间到一整套运算。** [2025 年合成上同调论文](https://arxiv.org/abs/2401.16336)把[原书定理 8.10.3](https://hott.github.io/book/hott-online-82-g578b85c.pdf#page=318)中只有第 `n` 个正维同伦群可以非平凡的空间 `K(G,n)` 用作工具，发展一般阿贝尔群系数、杯积以及分次交换环等形式化，计算球面、环面、克莱因瓶等例子。文中也列出在 Cubical Agda 实际难以求值的闭表达式。
- **从低维实例到一般结论。** [Barton 等，LICS 2026，定理 40](https://drops.dagstuhl.de/entities/document/10.4230/LIPIcs.LICS.2026.16)在 Cubical Agda 形式化了 Barton–Campion 的构造性版本：球面同伦群可有限呈示。有限个生成元和关系不意味着只有有限个元素，整数群就是反例。[论文 §§5–6](https://drops.dagstuhl.de/storage/00lipics/lipics-vol380-lics2026/LIPIcs.LICS.2026.16/LIPIcs.LICS.2026.16.pdf)还报告，一般证明用于求 `π₂(S²)` 某个有限呈示的生成元个数时没有算完。定理用截断表达存在；考察特定闭证明能否正规化，不等于有一个一般的去截断函数。
- **第 11 章的 Cauchy 实数也进入了检查器。** [Brough 2026 年预印本](https://arxiv.org/abs/2604.24782)报告了书中 Cauchy 实数构造在 Cubical Agda 中的形式化，作者称无额外公设或留洞。这里按预印本报告，不宣称重跑了整座库或完成了全部分析学。

### 7.2 语义模型在回答“这些规则在哪里成立”

从单纯集出发，[Shulman 2019 年的工作](https://arxiv.org/abs/1904.07004)证明每个 Grothendieck `(∞,1)`-拓扑斯都有能解释带严格单价宇宙的 HoTT 的模型呈现。[Awodey、Cavallo、Coquand、Riehl、Sattler，2024 首稿、2026 刊本](https://arxiv.org/abs/2406.18497)在笛卡尔立方集的 Kan 纤维化上加等变条件，构造 HoTT 模型；与通常空间同伦理论的比较在经典逻辑下成立。[Cavallo、Sattler，LICS 2026](https://arxiv.org/abs/2605.15080)进一步区分了反向运算的地位：在文中指定的自对偶区间和不带相关严格计算等式的系统中，加反向是保守扩展；对有严格规则的系统，另有模型构造。不能把这些结果写成“每一种 Cubical Agda 扩展都已经在每一种模型中解释完毕”。

### 7.3 为何又研究有方向的箭头

等同路径总有逆；一般函数、依赖、精化和外部作用未必有逆。[Riehl–Shulman](https://arxiv.org/abs/1705.07442)在合成高阶范畴论中另加有向区间，研究 Segal 类型、Rezk 类型和依赖 Yoneda 引理。[Gratzer、Weinberger、Buchholtz，LICS 2026](https://drops.dagstuhl.de/entities/document/10.4230/LIPIcs.LICS.2026.52)在扩展的单纯类型论中构造由 ∞-范畴组成的 ∞-范畴，并得到直化与反直化对应。这里有额外的有向和模态结构，不是单凭书中第 2 章就能完成。

Amoeba 眼下值得记住的是方向：`实现满足规格`、`丢弃日志只看总数`、`向外部发送过一次` 都不能因为画成连线就当作可逆相等。现成的关系、状态机和轨迹包含已经适用。

例如[设计 §4.3](../../amoeba-v1-design.md#43-副作用本身是可分析的数据)要表示“发出什么请求，收到哪种回答后怎么继续”。[Interaction Trees](https://arxiv.org/abs/1906.00046)直接表示事件和后续计算，能讨论递归、不终止与弱互模拟。立方搬运能帮忙换**响应表示及消费它的函数**，不会自动给出两棵交互树的互模拟。另有[带守卫的立方类型论](https://arxiv.org/abs/1606.05223)专门研究递归对象的路径相等；它有额外规则，不能把 `--cubical` 当成任意 `while` 的证明器。

### 7.4 离 Amoeba 最近的三份程序设计工作

| 原始工作 | 真正可借的做法 | 不能省掉的条件 |
|---|---|---|
| [Homotopical Patch Theory，§§3–8 和结论](https://www.cs.cmu.edu/~rwh/papers/htpt/jfp.pdf) | 上下文作点，补丁作路径，补丁交换律作更高路径；将补丁语法与解释器分离 | 必须能解释双侧逆。作者为此限制上下文、保留历史等；真实付款不能靠写个逆箭头撤销 |
| [The Marriage of Univalence and Parametricity](https://arxiv.org/abs/1909.05027)及[配套 Coq 代码](https://coqhott.github.io/univalent_parametricity/) | 在易证明与易计算的表示间转移程序和定理，还可补充具体运算的对应 | 类型对应不是业务运算对应；某些迁移需要额外证据才能有效计算 |
| [Internalizing Representation Independence with Univalence，POPL 2021](https://arxiv.org/abs/2009.05547)及[Cubical Agda 索引](https://agda.github.io/cubical/Cubical.Papers.RepresentationIndependence.html) | 矩阵、队列、多重集等例子中，底层表示未必双射。可从保持操作的关系出发，在适当商上建立等价 | 必须先证明操作尊重关系。若观察顺序、成本、共享或编辑位置，就可能根本不该取这个商 |

若只选一篇接着读，选最后一篇。它回答的是：两份实现内部状态数都不同，怎样还让**只用公开操作**的客户复用结论？先看[库里的队列结构](https://github.com/agda/cubical/blob/v0.9/Cubical/Structures/Queue.agda)：空队列、入队、出队及其定律。再对照[本次双判据接口](#sip)。两者都把实际操作放进了结构，区别是本次底层已经双射，论文还处理要先取商的情形。

**反面经验也有实证。** [Chen、Nordvall Forsberg、Tsai，CPP 2026](https://fredriknf.com/papers/tt-qiirt_cpp2026.pdf)用 Cubical Agda 把类型正确性做进语法表示。基础语法不必手写搬运、公设和自定义重写，但深入元理论后，大量搬运负担重新出现。不能从一个三态例子推断把整棵 Amoeba 语法树都改写成这种表示会省工。

<a id="pdf"></a>
## 8. 补充调查逐页核对

补充材料是 10 页的 `blank.pdf`，题头《HoTT Book 简介》。下表按本地 PDF 页号回应其中的问题。对话用来确定问题，数学依据仍回到原书、论文和工具文档。

| 页 | 有用的线索 | 核对后的修正或扩展 |
|---|---|---|
| 1 | 由返回类型读到 HoTT | [链接 `#page=33`](https://hott.github.io/book/hott-online-82-g578b85c.pdf#page=33)确为印刷页 21，§1.1 末和 §1.2 开始，含式 (1.2.1)。`f : A → B` 描述函数本身的类型，`f(x) :≡ Φ` 给定义，在 `x:A` 下检查 `Φ:B`。不是 `f(x):B` 的语法命令。 |
| 2 | 球面可由点和环路生成 | 圆的一条生成环路不等于所有环路只有一条。§6.4 给生成规则，§8.1 才证明绕圈次数完整刻画环路。印刷页 33 则在[另一个 PDF 页面](https://hott.github.io/book/hott-online-82-g578b85c.pdf#page=45)，含依赖对的结构例子和 §1.7。 |
| 3 | 商与截断 | 对话第 3 页区分了同伦商与集合商，这个限定应一直保留到第 5 页。只写代表和路径，未必得到集合商。§6.10 还要求 0-截断，[库中第三个构造子是 `squash/`](https://github.com/agda/cubical/blob/v0.9/Cubical/HITs/SetQuotients/Base.agda)。并非所有高维信息都能事后恢复。 |
| 4 | 钟面、端点黏合、邮箱 | 钟面便于理解等价类。把拓扑区间的两端黏合得到圆；对已经可缩的类型做集合商不会留下那条非平凡环路。大小写是否能合并是业务前提，不是邮箱字符串的普遍规律。 |
| 5 | 普通语言是否只能先规范化 | 不必。[Lean 的商](https://lean-lang.org/doc/reference/latest/The-Type-System/Quotients/)已经可凭尊重关系的证明定义函数，不要求先选唯一代表。Blakers–Massey 的进一步推广确有作者明说受 HoTT 启发，见 §7.1。 |
| 6 | 两个布尔副本、HIT 和公理 | 双向无损至少有两种布尔对应，不能从形状猜哪项代表真。单价性是有明确陈述和模型的数学假设，不能类比成可以跳过检查的 `unsafe`。 |
| 7 | 合成推理与可计算性 | 合成指直接用结构与消去原则推演。公理式 HoTT 也能检查证明、做普通计算；有些搬运缺归约规则。典范性不是性能保证。 |
| 8 | “J 就是局部可缩” | 固定 `a` 时，可缩的是所有 `(x, p : a = x)` 组成的总空间。终点要随路径变化，不能据此把固定端点的所有自环都变成 `refl`。函数自动尊重类型论相等，也不表示任意实函数按经典分析意义连续。 |
| 9 | 覆盖、纤维和编码—解码 | `fib_f(b) = Σ(a:A). f(a)=b` 包含对应证据。圆的例子之所以读出所有整数，靠的是精心选的后继等价与双向证明。三态实验只能读出部分信息。 |
| 10 | 哪个工具真的能跑 | 本文试了 Cubical Agda。`agda/cubical` 是库；[cooltt](https://github.com/RedPRL/cooltt)是研究笛卡尔立方类型论的正规化及 elaboration 实现；[1Lab](https://1lab.dev/) 是把可查定义与文字并置的数学资料库，当前采用 [Mikan](https://1lab.dev/Mikan.html)。CCHM 和 Cartesian 是演算路线，不是同一层的工具名。没有跨系统基准，就不按快慢排名。 |

### PDF 链接分别能证明什么

- **第 2 页。** 书的[Chalmers 副本](https://www.cse.chalmers.se/~coquand/BOOK/main.pdf)有 444 个 PDF 页面，[Oregon 副本](https://www.cs.uoregon.edu/research/summerschool/summer14/rwh_notes/hott-book.pdf)有 486 个，均不是本次 492 页版本。另两份是 [Rijke 2019 年暑校讲义](https://hott.github.io/HoTT-2019/images/hott-intro-rijke.pdf)与 [Barras、Sozeau 2022 年 MPRI 课件](https://wikimpri.dptinfo.ens-paris-saclay.fr/lib/exe/fetch.php?media=cours:upload:2-7-2-2021-cours-hott.pdf)，适合入门。页码和式号应回到指定版本的原书查，不要从镜像页数猜。
- **第 6 页。** 除重复的书籍副本，还有 [Mörtberg 2021 年演讲](https://staff.math.su.se/anders.mortberg/slides/topos2021.pdf)和[立方方法综述](https://www.cambridge.org/core/journals/mathematical-structures-in-computer-science/article/cubical-methods-in-homotopy-type-theory-and-univalent-foundations/ECB3FE6B4A0B19AED2D3A2D785C38AF9)。它们解释计算动机，不是跨验证器性能测试。[2013 年 5 月进展报告](https://homotopytypetheory.org/2013/05/20/homotopy-theory-in-type-theory-progress-report/)开头说已计算 `π₄(S³)`，正文却明说只做到某个 `ℤ/kℤ`，还缺 `k=2`。和[原书表 8.2](https://hott.github.io/book/hott-online-82-g578b85c.pdf#page=319)、§8.10 注记对读，才看得出后来的形式化究竟补上了哪一步。

### 选择工具的实际分界

读可核验的数学写作，还可看 [UniMath](https://unimath.github.io/UniMath/) 在 Rocq 上的实践，以及 1Lab 让正文中的术语直接连到定义的做法。对 Amoeba，后者甚至比换证明器更容易让读者受益。只要目标是比较两组明确映射，继续用当前工具；需要让“选定的等价”本身进入类型路径、让依赖结构沿它求值时，再开独立的 Cubical 实验。不存在从本实验到新增编译后端的必然一步。

<a id="replay"></a>
## 9. 复算和证据范围

设计基线 `4e7e524`（1.4）。研究时本地还存在未随该提交发布的 `packages/`、`examples/`、`tests/`。下列模拟需要有这些文件的工作树；只有该提交时，仍可独立检查上面的 Agda 和 Lean 小例子。核查时前端的 `function` 规则是 `NAME "(" params ")" block`，SDK 的 `Function` 存位置、名、参数和正文，`Return` 存位置和表达式。模拟器把走到末尾未返回与响应耗尽分开报告。§5.3.3 是 1.4 后的设计决定，不是这份前端已支持的语法。

研究输入的 SHA-256 如下。前两项只用于核对材料版本，不必分发私人对话。工作树会变化，下面记录其中一次完整复算所用的文件。

```text
cc3e26b2202cd2773a76fe663a1ff1dbfd7d20ef16215acfd36805ed17b6b949  blank.pdf
89bfbed17259573dcdc1c1f0e14347030aa42902baba7e0a395fcd7493594aac  hott-online-82-g578b85c.pdf
5cf2784eb1c646193b5d335337a55ecca72b2b9a6435a75c480998ddea31b610  examples/retry/cases/orders.al
f740adf110bbc32bb41d0ef2bee18dad4c1de9810c6320de25c5fac636e59907  packages/frontend/amoeba_frontend/__init__.py
d9175f7c750070b56758a670cf4cbe88147734568c9e4c76346ecdc06f8dd0b6  packages/sdk/amoeba_sdk/__init__.py
8924103d921591f20ae6f4113f82134d3f7d505078cb614b5b1d568aadfc2be5  packages/core/amoeba_core/__init__.py
77ce5c239c6695f7ebff940c307178a31aa6dd94107449ce9da0dc0bb97bd695  packages/core/amoeba_core/simulation.py
```

### 9.1 在仓库根目录运行下面的 Python 块

使用现有 Python 环境，复算时为 Python 3.14.11、Lark 1.3.1。不要开 `-O`。不改源码，不发真实请求。`e` 只改变输入响应和比较中约定要改的响应码；固定成功判断单独从原始语义读取。

```python
from itertools import permutations, product
from pathlib import Path
import sys

sys.path[:0] = ['packages/' + p for p in ('sdk', 'frontend', 'core')]
from amoeba_core import analyze, simulate
from amoeba_frontend import parse
from amoeba_sdk import Environment

source = Path('examples/retry/cases/orders.al').read_text(encoding='utf-8')
program, errors = parse(source, 'orders.al')
env = Environment('demo', frozenset({'客户端.查询'}), frozenset({'超时'}))
info = analyze(program, env)
assert not errors and not info.diagnostics
codes = 'TSD'
runs = {w: simulate(info, '本月订单', [6], w) for w in product(codes, repeat=4)}
assert all(not r.error and not r.pending for r in runs.values())
assert all(r.result == r.events[-1].response for r in runs.values())
assert all((ev.name, tuple(k.name for k in ev.keys), ev.args) == ('客户端.查询', ('月份',), (6,))
           for r in runs.values() for ev in r.events)
assert runs[tuple('TTTT')].result == 'T'
assert simulate(info, '本月订单', [6], 'TTT').error.code == 'responses_exhausted'

def observe(r, convert):
    return (convert(r.result),
            tuple((ev.name, ev.args, convert(ev.response)) for ev in r.events),
            tuple(map(convert, r.remaining)))

for perm in permutations(codes):
    e = dict(zip(codes, perm))
    inv = dict(zip(perm, codes))
    related = count = fixed = moved = 0
    for w, old in runs.items():
        new = runs[tuple(map(e.get, w))]
        related += observe(new, lambda x: x) == observe(old, e.__getitem__)
        count += len(new.events) == len(old.events)
        fixed += (new.result == 'S') == (old.result == 'S')
        moved += (inv[new.result] == 'S') == (old.result == 'S')
    print(''.join(perm), related, count, fixed)
    assert related == count == (81 if e['T'] == 'T' else 27)
    if e['T'] == 'T':
        assert moved == 81
        assert fixed == (81 if e['S'] == 'S' else 1)
```

现有材料的交叉检查：

```bash
python3 -B "docs/reports/06-call-sites/replay.py" --amoeba
python3 -B "docs/reports/07-art-of-reference/replay.py" --amoeba
lean +leanprover/lean4:v4.36.0 "docs/reports/05-local-checks/Local.lean"
lean +leanprover/lean4:v4.36.0 "docs/reports/07-art-of-reference/Edits.lean"
```

第 06 篇的 `--amoeba` 还要读取工作树中的 Python、Lean 和 Mermaid 生成器。`atPort` 和 `insufficientKey` 无公理依赖。第 07 篇的 `factor`、`transport` 等在一般类型上使用 `Classical.choice` 等；它们证明存在性，不是直接运行的搜索算法。这里的三态枚举不依赖经典选择。一次耗尽的 `TTT` 没有正常业务返回值，不能补成第四次超时。

### 9.2 检查第 5 节，不接触业务程序

把第 5 节的两段 `agda` 块依次存为 `Return.agda`、`Interface.agda`。在同一目录放解压后的 `cubical-0.9/`，目录内保留 `cubical.agda-lib`。使用 Agda 2.8.0：

```bash
agda --no-default-libraries -i . -i "cubical-0.9" "Return.agda"
agda --no-default-libraries -i . -i "cubical-0.9" "Interface.agda"
```

两项检查都返回 0。这里保留库自己的选项；换成 `--no-libraries` 会一起忽略库的立方模式标志。第 5.3 节的 `lean` 块可交给 `lean +leanprover/lean4:v4.36.0 --stdin`。以上检查都不需要改 Amoeba 或安装新后端。

**证据到此为止。** 核查过原书和所引论文、程序文档，实际运行了这里列出的局部实验。没有重做外部论文的整套形式化，没有测大项目性能，也没有证据表明把这些符号暴露给方言作者能降低阅读成本。这里得到的可直接使用的东西，是一个能区别“还能重试”和“还能正确放行”的反例，以及判明旧结论能否迁移的方法。
