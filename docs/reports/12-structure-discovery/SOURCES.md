# 方法的来历和边界

这里记录直接影响第 12 篇算法的选择。按问题核读原论文，不拿实验中另一种语言的命中率推算 Amoeba 的能力。以下“这里”均为本研究的移植或拒用理由。

## 找两段做同一件事的程序

1. [Komondoor 与 Horwitz，SAS 2001，§2.1，图 1–2](https://research.cs.wisc.edu/wpis/papers/sas01.pdf#page=2)。先按语句或谓词的语法结构给依赖图节点分组，允许忽略名字、字面值，再从同组节点对找相配的依赖切片。`bison` 示例的相同操作被别的语句隔开。这里采纳“从全体位置起步、保留来源”，不把词法上不连续当成不相同，也不把常量抹去后的命中当作等价。原型先以已有调用边界为种子，不能因此声称已经识别所有非连续切片。
2. [Horwitz、Reps 与 Binkley，TOPLAS 1990，§4.1](https://research.cs.wisc.edu/wpis/papers/toplas90.pdf#page=18)。系统依赖图的两遍可达性计算先不向下进入被调过程，再从已标记节点向下但不任意回到其他调用者。需要上下文的直接理由：`a=h(x); b=h(y)`，计算 a 的输入不能沿同一个 h 回到 y。这里用原模拟器执行实际调用；静态调用闭包只解释可能涉及哪些定义，不从它推断每条边实际发生。
3. [Su 等，Code Relatives，FSE 2016，§4、图 3、算法 1](https://www.cs.columbia.edu/~jebara/papers/CodeRelatives2016.pdf#page=4)。DyCLINK 记录跨方法的动态指令依赖，LinkSub 用排名和指令序列近似匹配。这里借其跨方法思路，改为对比不同长度的依赖区域在边界上的行为；不要求两端有相同数量的内部节点。没有执行过的分支不会自行留下动态证据。
4. [Jiang 与 Su，ISSTA 2009，§2.2 定义 2.1、§4.3.2](https://dl.acm.org/doi/pdf/10.1145/1572272.1572283#page=2)。寻找固定的输入排列，随机测试可发现写法差别很大的候选。论文讨论如何取得输入输出以及副作用的假设。这里始终要求同一套参数对应贯穿全部输入；输出次序、布尔与整数、事件等不能任意重排。一次有限命中不代表普遍等价。

## 什么时候值得拆、合、留

5. [Parnas，1972，Changeability 与 Conclusion](https://www.cs.tufts.edu/comp/150FP/archive/david-parnas/criteria.pdf)。用 KWIC 比较按处理步骤和按需要隐藏的决定分工。层次关系与模块是否能独立变化是两回事。这里将一段调用链的中间结果额外接给第二个消费者，检查能否撤回原来的折叠建议。
6. [Fokaefs 等，ICSM 2009，§§3、4.1](https://users.encs.concordia.ca/~nikolaos/publications/ICSM_2009.pdf)。从方法、字段和调用关系形成实体集合，以 Jaccard 距离聚合，再检查抽取条件与设计影响。同步等因素会阻止移动，能给一个簇起名字不代表值得创建新类。这里先分共享读取与涉及写入的联系，再看方法之间的连通块。共享配置不一定要求共享可变状态；没有直接共享字段也可能共用同一外部资源。
7. [Junionello 与 de Mello，Towards Heuristics for Supporting the Validation of Code Smells，§§3–5、表 4](https://arxiv.org/pdf/2110.02916)。对于中间人，转交职责和有无实质处理是不同问题。这里把纯转交与带有决策的单用协作分开。适配公开键、保留独立政策、兼容旧接口本身可以有价值，不机械地按代理方法占比删层。
8. [Sangal 等，OOPSLA 2005，§§2–3、5](https://groups.csail.mit.edu/sdg/pubs/2005/oopsla05-dsm.pdf)。实际依赖关系与设计者允许的关系分别记录；依赖结构矩阵可用来显露跨边界联系和规则违反。这里给出方法与资源的对照和实际消费者，不以一条边的存在推断本不应该存在。
9. [Zimmermann 等，ICSE 2004，§§3–4、6](https://thomas-zimmermann.com/publications/files/zimmermann-icse-2004.pdf)。从版本记录构造事务，用关联规则推荐相关改动。这里把共同变化当作寻找问题的线索，不能当作必须合并的理由；一次仓库统一改名与两条规则长期绑定都可能产生共变。历史若仅是手选的若干提交，不从中估计共变概率。

## 没有显式模块时，能不能算出候选接口

10. [Ray 等，Mapping into LUT Structures，Lemma 1](https://people.eecs.berkeley.edu/~alanmi/publications/2012/date12_lut.pdf)。对固定变量划分，Ashenhurst–Curtis 分解用不同余因子的数量决定二值中间线的下界。这里把布尔真值表换成有限输入和有类型的整段观察，比较的是“固定左边，换遍右边，后果是否仍一致”。每个读者和承诺保留的改动可以另外提供结果列。信息宽度不衡量代码可读性或耗时。不是把这一已有判据当作新发明，也不是要求把程序编译成硬件。

## “关节”究竟在哪里

这里把跨学科问题落实成五个会改变判断的动作，不声称原作者研究过 Amoeba。

11. [柏拉图《斐德若》265d–e，Jowett 译本](https://classics.mit.edu/Plato/phaedrus.html)。同一段对话把散在各处的事物收在一个概念下面，又要求沿自然形成的关节切分。软件中的“关节”需另给标准。我们也做两个方向：把不同长度的调用区域放到同一个问题下，再反向问看似单一的对象是否容许分别变化。**若要求变了，好的切口也可能变**；不存在只看括号和名字就能读出的唯一正确切法。
12. [Peirce，How to Make Our Ideas Clear，1878，第二节末、第三节开头](https://www.peirce.org/writings/p119.html)。用可设想的实际后果澄清概念。把“同一个职责”改写成可回答的反事实：删掉前一次操作、换一个调用者、动一个阈值，哪一处会显出区别？实际跑过的几次并不穷尽可设想的后果。`limits.al` 中只差第六个值的程序就是对有限采样的反驳。
13. [Simon，The Architecture of Complexity，1962，Nearly Decomposable Systems](https://www2.econ.iastate.edu/tesfatsi/ArchitectureOfComplexity.HSimon1962.pdf)。近可分系统中，房间内与房间间的热平衡受不同时间尺度支配。借它追问：只看两步独立，第三步还独立吗？`延后` 的精确反例是我们设计的有限时域试验，不是对热方程或近似独立的估计。锁、队列和超时尤须说明观察时间。
14. [Roughgarden，Communication Complexity (for Algorithm Designers)，Lecture 1，§7](https://theory.stanford.edu/~tim/w15/l/l1.pdf)。单向通信中，甲只有 x，乙只有 y；甲发一条只依赖 x 的消息，乙据消息和 y 算出答案。若两份 x 对某个 y 给出不同后果，甲不能发同一消息。用这个模型检验模块接口，可把“为什么要保留一位标识”变成一个有下界和实现的设计问题。允许回问、预共享其他信息或概率误差后须重新定题。
15. [Rushby，Noninterference, Transitivity, and Channel-Control Security Policies，1992，定义 2 附近](https://www.csl.sri.com/users/rushby/papers/csl-92-2-long.pdf)。从动作序列删去不应影响某一观察者的动作，再比较输出。本文把方向反过来：先不知道哪些方法可以分开，就枚举删一件事能改变哪一次答复，再反求最细的独立组。只研究确定性、完整历史域、固定观察和对称的分组，不声称处理非传递政策或系统安全验证。与按字段聚类不同，这项试验能区分“共写但没人读”和“另一个使用者真的看到了”。

**设计取舍。** 这些论文提供了不同的候选来源，不是彼此等价的判定器。结构搜索能看见未运行的分支，却未必知道消费者是否在意；动态同答能跨词法边界，却会受采样欺骗；从后果求出的最小接口能解释该保留什么，却可能难以命名，也不自动满足现实的事务和维护约束。因此把候选与反驳放在同一张结果页，而不是把上述信号加权为一个“代码质量分”。
