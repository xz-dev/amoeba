# 第 10 篇证据册　哪一处差异真的会传到下一步？

[返回方法与实验入口](REPORT.md) · [源清单、哈希与差分](sources.py) · [Amoeba 切片](cases.al) · [数学命题](Checks.lean)

**一个比“这两个系统像不像”更有用的发现：** 三套驱动在特定发送分支都可以按 `原接收队列号 % 发送队列数` 选队。这个结论跨越加一编码、有效位、反复减和取模。把“原号”换成“上次算出的出口”就失败：原号 0、2 现在都去两队中的 0 号，扩到四队必须分开。**今天可共享取模，不能为此丢掉明天要用的原号。** 下面逐段说明条件、证据和反例。

## 1. 先固定所比较的东西

| 名称 | 固定版本和入口 | 资料范围 |
|---|---|---|
| L | Linux [v6.18 / 7d0a66e4](https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/drivers/net/virtio_net.c) | `drivers/net/virtio_net.c`，下称 L 网卡 |
| F | FreeBSD [release/15.0.0 / 7aedc8de](https://github.com/freebsd/freebsd-src/blob/7aedc8de6446ad5a10d553b926423c689f0a3363/sys/dev/virtio/network/if_vtnet.c) | `sys/dev/virtio/network/if_vtnet.c`，下称 F 网卡 |
| O | OpenBSD [src 镜像 8eb219b3](https://github.com/openbsd/src/blob/8eb219b328bbae94f399e94ac9dfc51ec56dbb53/sys/dev/pv/if_vio.c)，以 2025-11-30 UTC 日末为查询截止 | `sys/dev/pv/if_vio.c` CVS 1.73，非发行版；[CVS 记录](https://cvsweb.openbsd.org/src/sys/dev/pv/if_vio.c) |
| P | FreeBSD [PR #2116](https://github.com/freebsd/freebsd-src/pull/2116) 取证时 open，base `1364d8fd9b25d6d3e9618e7be073a1a1b41aa19c`，head [57035fd5](https://github.com/freebsd/freebsd-src/blob/57035fd517131b3b5c05fb35e0516d6c89353b40/sys/dev/virtio/balloon/virtio_balloon.c) | 5 次提交，两文件。**不是 F 的发行驱动**；也不是另一个 `xz-dev` 版本 `4a2479d5…` |
| V | OASIS [1.4 CS01](https://docs.oasis-open.org/virtio/virtio/v1.4/cs01/virtio-v1.4-cs01.html) 的 [网络设备](https://docs.oasis-open.org/virtio/virtio/v1.4/cs01/tex/device-types/net/description.tex)和[传统内存气球](https://docs.oasis-open.org/virtio/virtio/v1.4/cs01/tex/device-types/balloon/description.tex) TeX；[1.2 CS01 原文](https://docs.oasis-open.org/virtio/virtio/v1.2/cs01/tex/content.tex)对照 | 行号用 TeX。CS 是委员会规范。用作共同坐标，不倒推 2007 年代码应已满足后来规范，不把 1.3 CSD01 称为 CS |

这是**同一虚拟设备族的两道独立题**。网络看访客接收已完成描述符至 IPv4 入口，另查一个有条件的发送选队片段；balloon 看访客内存归属及统计。二者都用 virtqueue，但一个吞吐导向的多缓冲队列不能替换至多一个在外缓冲的统计协议。没有检验完整 TCP、路由、物理 NIC、虚拟化宿主或整套驱动。文中“代码”指所列条件下源码的行为，“历史”指可以回查的差异或作者说法，“实验”指离线切片，“假说”需要实际干预。

## 2. 网络：从同一工作单元追到交接点

### 2.1 先比较接收，别先比函数名

固定有效、非分片、单缓冲、小 IPv4 单播包；普通 virtio-net、链路已起、队列就绪、无重置；排除 XDP/XSK、netmap、busy poll、VLAN/桥接、过滤改写、时间戳延后、LRO/GRO **合包**、RPS 迁移等旁路；不排除经过 GRO 接口。F 的示例取无 RSS、默认派发，O 取普通非监视接口。只研究成功进入 IP 的这条路径；丢弃和回压另列。为避免把描述符、包、聚合段和系统调用混为一谈，单位定成一个带可追踪标识的逻辑包。放开合包后要保存一对多/多对一的来源集合。

| 问题 | L | F | O |
|---|---|---|---|
| 收到就绪通知，谁下一步取包？ | `skb_recv_done` 调 `virtqueue_napi_schedule`，取得调度权才关回调并排入 NAPI；`__napi_poll` 调 `virtnet_poll` | `vtnet_rx_vq_intr` 进入 `vtnet_rx_vq_process`，检查活动队列，拿 RX 锁，本次调用 `vtnet_rxq_eof` | MQ 时 `vio_queue_intr` 查 TX、RX 的 used 索引，`vq_done` 指向 `vio_rx_intr`，拿每队 RX 互斥，直接进 `vio_rxeof` |
| 谁定这一轮的工作量？ | `virtnet_receive_packets` 以 `packets < budget` 为限；普通调度默认权重 64，接收数小于预算才试图结束，否则保留重轮机会 | `while (count-- > 0)` 从可调的默认 1024 起，`count > 0 ? 0 : EAGAIN`；仍有工作或重开竞争时回试，正常入口允许额外 4 次，仍有工作才排 taskqueue，续做入口传 0 | `while (virtio_dequeue(...) == 0)`，本处不是相同的固定包预算；收成列表，交 `ifiq_input`，回填，事件索引重开遇竞争可再扫 |
| 谁把包交给网络层？ | `receive_buf` → `virtnet_receive_done` → 记录 RX 号、`eth_type_trans`、`napi_gro_receive`。普通包可积在 normal list，达阈值或刷新时交网络核心，再按协议分发到 `ip_list_rcv` 或单包 `ip_rcv` → `ip_rcv_core` | `vtnet_rxq_input` → `if_input` → `ether_input` → `netisr_dispatch(ETHER)` → `ether_nh_input` → `ether_input_internal` → `ether_demux` → `netisr_dispatch(IP)` → `ip_input`。本条件可在调用链中继续处理 | `ifiq_input` 将列表挂入接收队列，通知 softnet 任务。`ifiq_process` 把整批摘走再解队列锁；`if_input_process` 持共享网络锁逐包调 `ether_input`，IPv4 分支调用 `ipv4_input` → `ip_input_if` |
| 哪一处最容易被名字骗？ | `napi_gro_receive` 不等于发生合包；一次 poll 也不等于一次硬件中断 | `netisr_dispatch` 不保证换线程。协议策略覆盖全局，Ethernet 明定 direct，IPv4 在 RSS 编译分支为 hybrid | `task_add` 不等于新建线程，也不保证换 CPU。`NET_LOCK_SHARED` 更不是“全栈一次只能处理一包” |

**回查路线。** 下列行号以固定 SHA 为准。间接调用由注册与消费两端配对，不靠字符串相同。

- L 网卡 30–31、751–773、2577–2660、2861–2867、2994–3032、3114–3148、6497、6557–6559。再查 [netdevice.h](https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/include/linux/netdevice.h#L2786) 2786、4190；[gro.c](https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/net/core/gro.c#L602) 602–638、[gro.h](https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/include/net/gro.h#L520) 520–544；[dev.c](https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/net/core/dev.c#L6121) 6079、6121–6221、6283–6312、6588、6745、6859、7580–7647；[af_inet.c](https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/net/ipv4/af_inet.c#L1881) 注册两入口，[ip_input.c](https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/net/ipv4/ip_input.c#L564) 564、648。参照 [NAPI](https://docs.kernel.org/6.18/networking/napi.html) 和 [Scaling](https://docs.kernel.org/6.18/networking/scaling.html)。
- F 网卡 300、1045–1054、2039–2102、2114–2214、2218–2301、4103–4111；[if_vtnetvar.h](https://github.com/freebsd/freebsd-src/blob/7aedc8de6446ad5a10d553b926423c689f0a3363/sys/dev/virtio/network/if_vtnetvar.h#L210) 210–217；[if.c](https://github.com/freebsd/freebsd-src/blob/7aedc8de6446ad5a10d553b926423c689f0a3363/sys/net/if.c#L4839) 4839–4841；[if_ethersubr.c](https://github.com/freebsd/freebsd-src/blob/7aedc8de6446ad5a10d553b926423c689f0a3363/sys/net/if_ethersubr.c#L732) 702、732–747、796–843、914–938、988；[netisr.c](https://github.com/freebsd/freebsd-src/blob/7aedc8de6446ad5a10d553b926423c689f0a3363/sys/net/netisr.c#L781) 151、781–789、1135–1156；[ip_input.c](https://github.com/freebsd/freebsd-src/blob/7aedc8de6446ad5a10d553b926423c689f0a3363/sys/netinet/ip_input.c#L139) 139–150、376、456。`EAGAIN` 是再查信号，不能由它断言队列非空。恰好在最后一次尝试取到空也会使 `count` 变成 0。
- O 网卡 759、785–786、806–830、865–868、905–911、1404、1495–1584；[virtio.c](https://github.com/openbsd/src/blob/8eb219b328bbae94f399e94ac9dfc51ec56dbb53/sys/dev/pv/virtio.c#L289) 289–301；[ifq.c](https://github.com/openbsd/src/blob/8eb219b328bbae94f399e94ac9dfc51ec56dbb53/sys/net/ifq.c#L700) 653–662、700–784、850–865；[if.c](https://github.com/openbsd/src/blob/8eb219b328bbae94f399e94ac9dfc51ec56dbb53/sys/net/if.c#L998) 241–245、998–1033、3630–3659、3729–3747；[if_ethersubr.c](https://github.com/openbsd/src/blob/8eb219b328bbae94f399e94ac9dfc51ec56dbb53/sys/net/if_ethersubr.c#L531) 405、531、598、715；[ip_input.c](https://github.com/openbsd/src/blob/8eb219b328bbae94f399e94ac9dfc51ec56dbb53/sys/netinet/ip_input.c#L339) 339–345。

**第一次分歧有三个坐标。** 论配置，接收发生前，在协商门槛和向量分配已分歧。论上述运行路径，固定从 RX 完成回调开始，L 先交给 NAPI，F、O 先在回调路径取包；再看 IP 前，O 显式交给 ifiq 工作项，F 本条件可直接调用，L 有批列表和可选迁移。论历史，三者不是同一个仓库从某个公共提交分叉；§3 给出了这个驱动族最早可指认的不同选择。问整个 BSD 与 Linux 网络栈何年彻底分道扬镳，不能用这张表作答。

**能否共用架构？** 对理想化的一包，给 `就绪、取得处理权、取出、交付或丢弃、补充容量、重新检查` 分配角色。保留“谁现在能动这个描述符”“已完成但还没人处理的集合”“谁负有唤醒责任”。不要求这些动作全序，也不把回填误认为已交付。共同安全目标可写为：每个编号只交付或丢弃一次、任何时刻有唯一可写所有者；若设备尚有工作但消费者准备休眠，必须还有可唤醒途径或已安排重查。第三条涉及重开竞争和内存次序，进展还需要公平调度与最终响应。三套路径都能提出这些**待证义务**；只画出共同角色，还没有三套并发模拟证明。最值得共用的是检查协议和观察接口，不能因此共用锁、预算或调度器。

### 2.2 不要把支持数、请求数、活动数和有效并行度写成一个数

V 网络 85、395–400、2019–2074：`MQ` 位 22 依赖控制队列。初始只用第一对；驱动启用前 MUST 配好队列，MUST NOT 请求 0 或超过设备上限。成功设置后设备须按流自动导向；有对应发包时 SHOULD 导向相应接收队列，单向流等情况下 MAY 随机选。**没有均匀分配的承诺。** 发送端放入命令与设备完成命令是两个时点。本文的选队模型只算控制的期望值，不代表协商或命令必成功。

令 `d` 为有效设备上限（1..32768），`c` 为各自可用 CPU 数，`v` 为 O 所见可用中断向量。比较公式时特设各系统的 CPU 计数相同，没有 SMT 筛减；L 取非 RSS 的 MQ 选择，F 关闭 ALTQ、未禁 MQ、默认上限；O 设备具备 MQ，满足门槛才协商。其余资源成功建立，不改 tunable。令 `q=min(d,c)`。

| 系统 | 期望队列对 | 哪个条件一变就不能照搬 |
|---|---|---|
| L | `q` | 驱动看 online CPUs。可调整 channels，RSS 另有命令；`virtnet_set_queues` 返回错误，probe 该调用点没有把返回值当成已确认活动数的证明。L 网卡 3765–3823、6664、6787–6796、6992–6996、7033、7064–7074 |
| F | 默认 `min(q,32)` | 编译 ALTQ 且未禁用它，或 `mq_disable` 会屏蔽 MQ；上限负数取 1，0 表示按 CPU，正数再限 CPU 与设备；控制命令出错显式落到 1。F 网卡 288–324、662–692、785–822、1045–1066、3387–3407、3647–3673 |
| O | `v>3 ∧ c>1` 时 `min(q,v−2,8)`，否则 1 | 配置和控制各占一向量，每对收发共一向量。`intrmap` 在有拓扑时跳过 `ci_smt_id>0`，调用 flags 为 0，不能擅自向下取二次幂；命令失败的返回不能用 `sc_nqueues` 代替。O 网卡 647–675、785–830、850–855、1902–1932；[if.h:530](https://github.com/openbsd/src/blob/8eb219b328bbae94f399e94ac9dfc51ec56dbb53/sys/net/if.h#L530)、[kern_intrmap.c:102–151,176–190](https://github.com/openbsd/src/blob/8eb219b328bbae94f399e94ac9dfc51ec56dbb53/sys/kern/kern_intrmap.c#L102) |

[Checks.lean](Checks.lean) 的 `sizes`：当 `q>0`，三个数相同**当且仅当** `q=1` 或 `q≤8 ∧ q+2≤v`。`d=c=4,v=4` 得 `(4,4,2)`；只把 `v` 提到 6 得 `(4,4,4)`。另取 F 自设上限 2，在 `v=4` 和 O 同答；改到 6，F 仍是 2。**一次同答掩盖了不同的调节机制。** `cases.al` 的 `FreeBSD选队` 只接收已归一化正上限，`OpenBSD选队` 复用名叫 `Linux选队` 的取小函数，不代表两套源码互调。

四维条件远比固定数字重要。[replay.py](replay.py) 在 `d,c ∈ {1,2,3,4,8,9,32,33}`、`v ∈ {1,3,4,5,6,10,11,35}` 的 512 组中，310 组三者相同，194 组只有 L、F 相同，8 组三者各异。算法挑 `(33,33,1)` 一次分出三种公式，**它只是表内鉴别式，不保证能以此向量配置把三台虚拟机都启动起来**。选实验时先过滤能实现的配置。首个实机候选应是在同样 `d,c` 下变向量，并同时观测控制命令、实际队列使用和 CPU 归属。

### 2.3 发现一个真的局部同构，再把它推翻到正确的范围

先把“无 RX 标识”和“编号 0”分开。L [skbuff.h:5113–5126](https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/include/linux/skbuff.h#L5113) 以 0 代表未记录，有号 `i` 存 `i+1`；L 网卡 2605 写入。O [mbuf.h:133,227](https://github.com/openbsd/src/blob/8eb219b328bbae94f399e94ac9dfc51ec56dbb53/sys/sys/mbuf.h#L133) 把有效性放在 `M_FLOWID`，编号放在 `ph_flowid`，O 网卡 1524–1528 在 MQ 下取 `ifiq_idx`。F 网卡 2061–2062 写 RX 号并标 `M_HASHTYPE_OPAQUE`。**这里只对应“缺失或一个编号”，不对应所有 hash 类型，也不对应结构体中无效位后的残留值。** 对未标记残值先商掉，对有效编号限共同范围，不跨 Linux 同字段改写成 TX 编号的时点。`rxInverse`、`codeInverse` 证明自然数表示的双向复原；落到 u16 仍须 `i+1` 不溢出。不能把内存布局说成同构。

设 `m>0`，只看标识仍有效的选队点：

- L [dev.c:3482–3516](https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/net/core/dev.c#L3482)、4594–4649：走通用选择，未命中 socket 旧选择、XPS 等，在无流量类别偏移下，`skb_tx_hash` 解码，反复减 `m`。不保证实际转发总走此分支。L 网卡 4012–4045 还可设亲和和 XPS。**无号时**该函数转去 hash 缩放，不是强制 0。
- F 网卡 2790–2804：有 hash 类型时 `flowid % npairs`，否则 `curcpu % npairs`。
- O [if.c:683,762–781](https://github.com/openbsd/src/blob/8eb219b328bbae94f399e94ac9dfc51ec56dbb53/sys/net/if.c#L762) → [ifq.h:482](https://github.com/openbsd/src/blob/8eb219b328bbae94f399e94ac9dfc51ec56dbb53/sys/net/ifq.h#L482) → `ifq.c:51–52,264,914–921`。默认 `priq_idx` 有号取模，无号令流号为 0。替换队列操作后不能套用。

[原 C 对照](sources.py) 从哈希固定的文件取 L 三个辅助函数与 `skb_tx_hash` 的有号分支、F 的选队条件和 O 的 `priq_idx`，用最小字段替身，穷举 `i=0..31,m=1..32`。1,024 组有号三路均为 `i % m`。无号时另查 F 的 `curcpu=1` 与 O，`m>1` 答案分别 1、0。未跑 L 无号哈希、完整对象、真实包转发和锁。数学上反复减保持余数，正 `m` 保证每步变小，退出值小于 `m`，故与取模相同。**证明复用可以从这一步开始，而不是从“统一三个驱动”开始。**

把该选择器作为消费者。只为固定 `m` 保留 `i % m` 即可。若将来支持一组正宽度 `M`，两个编号可合并当且仅当它们对每个 `m∈M` 同余；有限非空时等价于差被 `lcm(M)` 整除。必要性来自每个消费者，充分性来自整除。`M={2,4}` 只留模 2 不够；若还会读取原编号，则不能只看这一组余数。这是第 09 篇“投影后还答得出哪一问”的可计算推广，不需要引入新的类型语法。

## 3. 提交不是年表：逐次问它改变了哪项可观察关系

下面 22 份网络补丁逐份按驱动文件读增删，另 5 份在 §5。链接是提交，`sources.py` 有完整 SHA、路径、正负行锚和差异正文合并指纹。日期按补丁作者时间，可能不同于合入时间。按问题抽样，不是连续历史遍历、构建或因果二分。OpenBSD 早期在 `dev/pci`，2017 年[移动](https://github.com/openbsd/src/commit/418791d882518809b4dab78da7045da402cb9837)到 `dev/pv`，不能把新路径 1.1 当驱动诞生。

| 时间和提交 | 从旧到新，什么判断会改变？ |
|---|---|
| L 2007-10 [296f96fc](https://github.com/torvalds/linux/commit/296f96fcfc160e29c01819c0c7b20c2dc8320edd) | 引入时即分收发队列，回调调度 NAPI，注册权重 16。作者明确谈了收发间锁的好处，不等于证明 NAPI 在所有负载最优 |
| L 2007-11 [8329d98e](https://github.com/torvalds/linux/commit/8329d98e480250ef5f5a083f9c3af50510b5e65d) | 判断本轮是否结束，从 `!skb` 换成 `received < budget`。重启循环后局部指针不再代表预算状态 |
| L 2007-12 [6c0cd7c0](https://github.com/torvalds/linux/commit/6c0cd7c000dc0851035c5003bf9d47733d0b257b) | 权重 16 改可调、当时初值 128。作者称为了性能，没有在此给当前机器的测量；不能把 128 搬到 v6.18 |
| L 2008-03 [4265f161](https://github.com/torvalds/linux/commit/4265f161b6bb7b31163671329b1142b9023bf4e3) | 回调重开竞争，先拿调度权，再禁回调并排程；中间状态是协议的一部分 |
| L 2012-12 [986a4f4d](https://github.com/torvalds/linux/commit/986a4f4d452dec004697f667439d27c3fda9c928) | 增加 MQ、每队结构与亲和，默认仍为 1 |
| L 同日 [d73bcd2c](https://github.com/torvalds/linux/commit/d73bcd2c28e3c77d9f52d42a45a52455488e287e) | 增加 `ethtool` channels，管理员能在运行中改变队列数。支持与可调是两次改动 |
| L 2016-11 [44900010](https://github.com/torvalds/linux/commit/4490001029012539937ff02778fe6180613fa949) | 默认期望从 1 改 `min(设备,online CPU)`。说明提到旧决策担心小包 TCP 退化及管理成本；probe 新增的是设亲和 |
| L 2016-12 [a220871b](https://github.com/torvalds/linux/commit/a220871be66f99d8957c693cf22ec67ecbd9c23a) | 把上述亲和调用改成 `virtnet_set_queues`，作者指出访客与宿主数目可不一致。**只测局部变量会错过这次修复** |
| F 2011-11 [10b59a9b](https://github.com/freebsd/freebsd-src/commit/10b59a9b4add0320d52c15ce057dd697261e7dfc) | 导入时回调禁中断并排 `vtnet_rx_intr_task`，任务执行 `rxeof`，可再次排队。这里不是 L 的 NAPI |
| F 2013-07 [6632efe4](https://github.com/freebsd/freebsd-src/commit/6632efe40da2e4f78d75a2e4e7434fef14139e3e) | 由设备 taskqueue 改用 ithread，去掉 RX 首次排任务。提交明确说主要动机是更好支持网络多队列；不代表后来绝不延后续做 |
| F 2013-09 [8f3600b1](https://github.com/freebsd/freebsd-src/commit/8f3600b1087d7e23c2895a21d6ee02043bcc67d2) | 大改一次引入 MQ、限 CPU 和配置、取配置上限发命令、失败回 1、RX 号进 `flowid`、TX 取模。当时上限宏 8，有 legacy TX 等例外；不能分辨捆绑改动各贡献多少 |
| F 2021-01 [b470419e](https://github.com/freebsd/freebsd-src/commit/b470419ea52ae5c93ac9892b2ed48aba0e7b4047) | 调整 `max_virtqueue_pairs` 合法范围检查及请求数处理，无效值可取消 MQ |
| F 同日 [bd8809df](https://github.com/freebsd/freebsd-src/commit/bd8809df20beff55d28d556d891170290d44b28f) | 对未使用队列减少中断、间接描述符和 taskqueue 等资源；能配置的数与实际投入的资源分开 |
| O 2012-09 [25099c2d](https://github.com/openbsd/src/commit/25099c2d4bbeb4fcbff5b2b5c707aa0b59cbfcd0) | 导入 `dev/pci/if_vio.c`，`vio_rx_intr` 直接进 `vio_rxeof`，逐包 `ether_input_mbuf`。后来的 ifiq 批处理不能倒填 |
| O 2020-06 [447a2df6](https://github.com/openbsd/src/commit/447a2df6d38b05459fd3dc304660a3ede031834a) | 使用 `ifiq_input` 的返回触发 `if_rxr_livelocked`，不是只换函数名；引入反馈关系 |
| O 2024-09 [319dd760](https://github.com/openbsd/src/commit/319dd760053b941d54bf16e0b9f204ec71fbbbc3) | 每队数据进入 `vio_queue`，仍 `sc_nqueues=1`；为变更腾位置不等于并行已开启 |
| O 2024-11 [399b2cc5](https://github.com/openbsd/src/commit/399b2cc5683e5974f9adacfd68ba7164da0238a5) | 解内核大锁，改 `qstart` 和每队输入接口，仍为单队 |
| O 2024-11 [5e0634cb](https://github.com/openbsd/src/commit/5e0634cbc7d1742c13062d60aaf4068a995137f4) | 因报告的崩溃撤销上步；这是回退事实，不足以断言哪行导致崩溃 |
| O 2024-12 [ff0ccef3](https://github.com/openbsd/src/commit/ff0ccef3c10d0f4cfabce3e33cd26fe007d64b40) | 补缺块后再引入。同题两次出现，不能按标题去重 |
| O 2025-01 [dd246627](https://github.com/openbsd/src/commit/dd246627858a314208586651c5cbf1c888688bba) | CVS 1.64 才启 MQ，作者明说每对一向量另加配置、控制两个。当时还没有 1.73 的 8 上限 |
| O 2025-01 [c6d6c1ee](https://github.com/openbsd/src/commit/c6d6c1ee0dc192fdad3a329c8cc3bf690da9c752) | 1.68 在 MQ 下写 RX 队号和 `M_FLOWID`。作者指出此前 UDP 转发全发在同一队；需另验中途未被改写和实际出口 |
| O 2025-11 [636dc05f](https://github.com/openbsd/src/commit/636dc05f3c5f143cc6ed25716f673b58d64eca69) | 1.73 把 `v−2` 改为 `min(v−2, IF_MAX_VECTORS)`。附言未给为什么上限应为 8 的实测 |

**演化怎么比？** 给版本贴一行状态：`{每队所有者，调度交接，能协商，可配置，默认请求，已通知设备，身份传递，反馈，失败回滚}`，未知用 `?` 而非否。给每条父子边记录哪一格从什么变到什么，同时记录不应变的格及其证据。L 把支持、运行中可调、改默认、实际通知分成多步；F 的导入一次包含多个操作；O 先整理结构、解锁、回退、再解锁、启用、补传身份。共同的是问题和若干依赖关系，不是线性历史同构。可对齐 **F 的一部分**和 **O 的两次提交**；若把 L 的改默认与送命令压成一次，会抹掉曾经真实存在的中间错误。

对更大历史，先取文件改名、配置、调用者和测试相关的父边集合，再按父版本分别建模；合并提交按每个父分别比较。把“首次”写成：在已覆盖的祖先偏序中，满足谓词 `D` 且没有更早满足者的最小元素集合。只要求直接父不满足得到的是**引入边**，回退再引入也会入选。空白历史只能给上界。只有已验证单调的一段才能用二分找首次，O 的回退就是反例。先按语义操作对齐，再允许跳步、多对一、顺序交换；若两操作影响同一状态，先验交换后所有指定观察仍同答。这里未对整个 DAG 执行该算法。

## 4. 性能：有一个可推导的集中机制，尚无 OS 快慢排名

### 4.1 能证明哪一段？

假设八包按 `0,1,2,3,0,1,2,3` 进入，出口四队，O 选用 `priq_idx`，没有其他标记者。只撤去标记，出口计数 `[8,0,0,0]`；保留则 `[2,2,2,2]`。若入口全是 0，两案均 `[8,0,0,0]`；若出口两队，有号为 `[4,4]`。**有四条队列不蕴含用了四条。** 这支持 1.68 所述机制的可行性，不证明历史系统整条 UDP 路径或端到端收益。

令总到达率 `λ`，队 `i` 分到比例 `pᵢ`，独立稳定服务率 `μᵢ`。在固定分流、无丢包、无长期积压且资源不共享的简化模型下，需要 `λpᵢ ≤ μᵢ`，故 `λ ≤ min(μᵢ/pᵢ : pᵢ>0)`；稳定裕量另需严格余量。同速的四个独立消费者，最热占比从 1 变 1/4，**这一处上界**由 `μ` 变 `4μ`。宿主单线程、共享锁、缓存一致性、顺序约束、NUMA 或后续阶段可以使吞吐完全不变。以每轮固定代价 `h` 和每包代价 `s` 估算，满批 `b` 时每包约 `s+h/b`；加大预算能摊薄 `h`，也会让同 CPU 的其他工作等待。不能用 1024/64 预测相对速度。

O 还有一个易误读的闭环：`ifiq_input` 锁内取**入队前**长度，`>6144` 才反馈，`>10240` 才丢整批；反馈给 `if_rxr_livelocked`，满足 tick 与低水位条件才把当前水位减一，`if_rxr_get` 决定补给数量，网卡 1404 用它。故旧长 10240 来 2 可变 10242、丢 0 并反馈；旧长 10241 来 2 则保留 10241、丢 2 并反馈。`cases.al` 的 18 个输入只测非空批、非监视、无额外过滤的局部函数；不证明设备能达到这些队长。**队列变短可能是限制了补给或多丢了包，不等于更快。**

### 4.2 怎么找第一项值得解决的架构问题？

先问“哪个资源最早使本来可独立完成的工作被迫等待同一人？”不要按最热函数或最早的语法差异选重构点。

| 同样的症状：加队不增吞吐 | 先找的证据 | 最小干预与推翻条件 | 证据成立时第一项工作 |
|---|---|---|---|
| 宣称四队，真实没启用 | 主客两端队数、控制命令及 ACK、每队首次 used、向量和亲和 | 换受支持配置；若已启且多队有工作，该解释不足 | 先分开期望和确认状态，修协商/配置，不改协议处理 |
| RX 就集中 | 分流前后五元组分布、各 RX 包数、设备和宿主消费者 | 同总速率从单流换多流，固定 CPU；若 RX 已均匀，不能怪入口扇出 | 先查流到 RX 的映射或后端，不随意打散保序流 |
| RX 均匀而 TX 集中 | 同包在 RX、IP、出接口、选队前的标识和有效位、TX 直方图 | 受控保留/恢复元数据；若标识一直在且选队未用它，或直方图不变，换解释 | 先修生产到消费间的身份传递契约或实际选择器 |
| 队列均匀但 CPU 或锁集中 | 每队所在线程、CPU 迁移、运行队列等待、锁等待/持有、后端轮询线程 | 改一条亲和/消费绑定；若等待没变或用户进度不变，不能认定为瓶颈 | 分开队列和执行者的归属，先查串行共享状态是否语义必需 |
| 吞吐可用而尾延迟突升 | 每轮工作、队龄、重排程、丢弃、其他任务等待、合包比例 | 固定 offered load 改一个 budget/批大小；若只减队长但丢包上升，不算改善 | 先决定谁能独占多久、在哪儿回压；不要直接删锁 |

**实机对照设计，未执行。** 先比较相同服务（本地 UDP 接收和 UDP 转发分开，不把 XDP 旁路混入）；同宿主、VMM/后端、vCPU/NUMA、MTU、实际队列、特性、过滤和包长，记录无法对齐项。分别跑固定线长小包和较大包、单流与多流、低载与饱和曲线；明确帧开销。用外部包 ID 贯通已接收、被丢、未完、重复与乱序，校验计数守恒。记录有效交付 pps、每有效包 CPU 周期、p50/p99、丢包、队龄、宿主消耗；不要只算成功包的好看延迟。用同步时钟或在同一时钟内量驻留。抓取开销另设关闭探针组。预热、交错随机次序、重复独立轮次，给配对差、置信区间与预先约定的最小实际收益；改变中介量和结果后回退复现。无法控制的差异留作混杂。参照 [Coz](https://arxiv.org/abs/1608.03676) 的进度点与干预思想，不把用户态暂停其他线程的方法直接套进内核。

[replay.py](replay.py) 还算了一个故意简单的诊断题：RX、标记、TX、执行者四处任一会把四种 ID 压成一种，只观察末端种类数。四种互斥单因的基线全同，最少三次单项修复可以分辨；加入“RX+标记”“标记+TX”两种双因，做完全部四次单项干预这两案也分不开。补试联合恢复 RX 与标记可分。**这是实验设计反例，不是模拟真实速率。** 多故障下单改无收益，不足以宣布该点无因果作用。若不能动系统，优先多观测一段中间身份。

## 5. Balloon：把规范也当成可能错的输入

### 5.1 固定表面和作者历史

P [驱动](https://github.com/freebsd/freebsd-src/blob/57035fd517131b3b5c05fb35e0516d6c89353b40/sys/dev/virtio/balloon/virtio_balloon.c)、[头文件](https://github.com/freebsd/freebsd-src/blob/57035fd517131b3b5c05fb35e0516d6c89353b40/sys/dev/virtio/balloon/virtio_balloon.h)、[vmmeter.h](https://github.com/freebsd/freebsd-src/blob/57035fd517131b3b5c05fb35e0516d6c89353b40/sys/sys/vmmeter.h#L88)；L [驱动](https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/drivers/virtio/virtio_balloon.c)、[UAPI](https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/include/uapi/linux/virtio_balloon.h#L34)、[show_mem.c](https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/mm/show_mem.c#L32)。V 的传统设备 ID 为 **5**。以下“为什么”先给删掉会失去的区别；除有提交或注释的地方，均不是读心式的动机判断。

| P 的提交 | 根据差异能排除的误解 |
|---|---|
| [c21ff795](https://github.com/freebsd/freebsd-src/commit/c21ff79594d946103c54c7a3d631c2af35441127) | 加特性、统计队列、首投和重投；不是客体自主周期推送 |
| [28b72b71](https://github.com/freebsd/freebsd-src/commit/28b72b71924a6736424a403c15b5f7a6a8ff2adf) | 加访客低内存回收；该步清 `GUEST_LOWMEM` 和 `WANTSIZE`，想避免旧目标立刻撤销回收 |
| [83015205](https://github.com/freebsd/freebsd-src/commit/830152059de4981b083fd820fdb3308f63e89ffd) | 加固启动及重开通知竞争；回收后又设 `WANTSIZE` 和超时，**头版本不能解释成永远等下一次宿主请求** |
| [128584fd](https://github.com/freebsd/freebsd-src/commit/128584fd88017e35bdf350a45ddbf3db69453bff) | 作者说分别计超额，但 [这版实现](https://github.com/freebsd/freebsd-src/blob/128584fd88017e35bdf350a45ddbf3db69453bff/sys/dev/virtio/balloon/virtio_balloon.c#L725) 只先截掉 inactive 的负差，free 的负差还能抵消它 |
| [57035fd5](https://github.com/freebsd/freebsd-src/commit/57035fd517131b3b5c05fb35e0516d6c89353b40) | 分别比较后才减，拓宽再按页转字节。不是纯重命名；36/256 个小输入改变 |

L 的历史给出另外三类依据：[最初补丁](https://github.com/torvalds/linux/commit/9564e138b1f6eb137f7149772438d3f3fb3277dd)记录从配置区换队列、64 位和字节口径；[上下文修复](https://github.com/torvalds/linux/commit/1f34c71afe5115e77a49c4e67720a66e27053e54)说明当时 `all_vm_events` 可能睡眠，不能在中断里收集；[首投初始化](https://github.com/torvalds/linux/commit/fc8653228c8588a120f6b5dad6983b7b61ff669e)说明宿主可能读取未初始化或陈旧数据。[按实际项数发](https://github.com/torvalds/linux/commit/9646b26e85896ef0256e66649f7937f774dc18a6)不表示运行中可变更子集；[AVAIL](https://github.com/torvalds/linux/commit/5057dcd0f1aaad57e07e728ba20a99e205c6b9de)、[CACHES](https://github.com/torvalds/linux/commit/4d32029b8ddb7be4d1699c6d8e1675ff5476d149)的旧说明也不能替代当前算式。上述额外历史链接不计入自动核验的 27 份。

### 5.2 逐字段、逐队列、逐特性

L 头用**位号**，P 头用**掩码**，先归一成 `1 << bit`。`STATS_VQ` 的 1 与 0x2 正好相符。统计 `tag` 则是普通编号，不应再移位。V 行 15–130、142–223、267–367、410–465、599–617 是主要依据。

| 对象 | 需要保住的区别、规范强度 | L / P 实现与边界 |
|---|---|---|
| `num_pages: le32` | 设备目标，不是现在交出去的数量 | L 462–476 向上对齐到访客页，避免反复充放；P 553–564 读配置，legacy 显式 `le32toh` |
| `actual: le32` | 已有页数；改变数量后 MUST 更新，可多次操作后一次更新；不能用目标冒充已完成 | L 533–537 写 `vb->num_pages`；P 567–576 写当前数。配置即使 legacy 也要求小端；P modern 走配置访问器，这不是把总线层端序也验证了 |
| PFN 数组、队 0 inflateq / 队 1 deflateq | 地址除 4096，历史单位与访客页大小无关；通知方向决定交出/取回。不能在 inflate ACK 前使用或请求 deflate | L 231–238 每访客页拆成若干 `cpu_to_virtio32` PFN；P 416–426、448–468 每 `vm_page` 在所见循环写一个 `物理地址 >> 12`。只在 4 KiB 小端切片对齐；不据此宣判其他平台。数组元素端序原文争议见 #228 |
| bit 0 `MUST_TELL_HOST` | 驱动 SHOULD 接受；协商后回用前 MUST 等 deflate ACK。没协商 MAY 提前回用，仍 MUST 经 deflateq 通知 | L 183–195、306–339；P 462–468、481–512 走先通知、等使用完成再释放的保守次序。能做得更早不等于必须更早 |
| bit 1 `STATS_VQ` / 队 2 `statsq` | 允许设备发起取样。协商后驱动至多一份在外，初始化后须投，发现已用后须补投 | L 434–459、594–633 由回调排 work；P 263–281、384–390、802–831 首投后回调排空、补投、重开竞争再查。调度点不同 |
| bit 2 `DEFLATE_ON_OOM` | 区分宿主调节和访客稳定性需求；是否授权和何时触发不是同一件事 | L OOM notifier；P `vm_lowmem` 中只收 `VM_LOW_PAGES`，线程处理。详见下节 |
| bit 3 `FREE_PAGE_HINT` / 队 3 `free_page_vq` / `free_page_hint_cmd_id: le32` | 分清迁移轮次和陈旧提示，设备给 ID，驱动只读。保留值 STOP=0 暂停不因它释放，DONE=1 结束并可释放；非保留值开始新轮 | L 645–671 读取、编码、提交，头文件含同槽弃用别名 `free_page_report_cmd_id`，不是第五字段。P 该切片未提供 |
| bit 4 `PAGE_POISON` / `poison_val: le32` | 指明初始化填充值；不立即写入时 SHOULD 清位。若期待保留初值，不协商 poison 则 MUST NOT 接受 reporting | L 1016–1034 写零或重复字节，1183–1186 校验特性依赖；P 无此字段 |
| bit 5 `PAGE_REPORTING` / 队 4 `reporting_vq` | 归还已报告空闲页与迁移提示不同。ACK 前 MUST NOT 用，未协商 poison 时须当作未初始化，协商时报告前须填值 | L 名为 `F_REPORTING`，200–221、602–604、1035 起，注册报告回调；P 无。不能凭同为“free”并到队 3 |
| `tag: le16`、`val: le64`，packed | 标签让顺序可变、单位由指标定义。V 允许任意顺序和子集，要求各缓冲同子集，设备 MUST 忽略未知标签、接受任意顺序。现代小端，legacy 统计用访客原生端序，首份值设备 SHOULD 忽略 | L 342–347 `cpu_to_virtio16/64`；P 753–791 modern 显式 `htole16/64`，legacy 原值。两头文件说明 packed 为兼容布局，不是新结构对齐的最佳实践 |

**统计状态与未决。** 区分“缓冲地址”“一轮投递”“主动权”和“样本新鲜度”。`未投 → 已填并投 → 设备用毕 → 驱动发现并收回 → 已填并再投`。V 的过程叙述有 “empty buffer”，不能据此覆盖后面每份 MUST 初始化和同子集的要求。L 在工作函数中先更新数组再 `virtqueue_get_buf`，P 先 dequeue 后采样；若要把二者都抽成上图，须另外证明通知、所有权和可见性保证，不能按规范理想顺序重写源码。`replay.py` 的监视器只查投递计数和标签集合：换序可，等长换标签不行，双投不行，只到 used 仍欠补投。没建 DMA、重复标签、并发、reset、入队失败和公平性。设备不再取样与驱动该补未补不是同一个错误。[QEMU 文档](https://www.qemu.org/docs/master/interop/virtio-balloon-stats.html)还区分 `-1`、`last-update=0` 和轮询停后保留旧值；计时器在访客响应后才重置。零、未知、旧值不能合并。

**低内存不是一个布尔值。** L 29–31、306–339、909–922、1008–1012：OOM 通知优先级 80，请求最多 256 个 4 KiB 单位，受持有数、数组和实际取页限制，回报按访客页数换算。P [vm_pageout.c:2074–2092](https://github.com/freebsd/freebsd-src/blob/57035fd517131b3b5c05fb35e0516d6c89353b40/sys/vm/vm_pageout.c#L2074) 有周期限制；驱动 254–257、845–859 标记并唤醒，580–714 的线程在有页时取 `min(current,256)` **访客页**。回收后设 WANTSIZE 与 `hz`，目标仍大时可等待后重查，提前唤醒也可能发生，不能承诺恰好一秒或永不回充。4 KiB 页时同为最多 1 MiB，不代表事件时点同构。[L 最初理由](https://github.com/torvalds/linux/commit/5a10b7dbf904bfe01bb9fcc6298f7df09eed77d5)是外部控制可能来不及；[改回 notifier](https://github.com/torvalds/linux/commit/da10329cb057e49be7f099eb7864d16f7705f798)提到 shrinker 缺优先级和收到的副作用报告。不能据此断言 P 的 VM 回调等价于 Linux shrinker。

### 5.3 统计逐项反查

V 标签原文 369–400；L 350–423；P 725–792。下表 L 中 `E` 需 `CONFIG_VM_EVENT_COUNTERS`，`H` 另需 `CONFIG_HUGETLB_PAGE`，假设统计特性已协商。P 声明 0..9，实际写 0..7；L 扫到 16 个静态写点不表示任一次发 16 项。`NR` 是数组上限，`S_NAMES` 是名字宏，不是标签。`sources.py` 按数字宏与写点分别查，遇材料变化先核对快照。

| tag：用途 | L 取值 | P 取值 | 对应结论或区分办法 |
|---|---|---|---|
| 0 SWAP_IN：换入字节 | E `PSWPIN` 页转字节 | `v_swappgsin` 页转字节 | 量纲相同；页大小、累计时段、重置点另核 |
| 1 SWAP_OUT：换出字节 | E `PSWPOUT` | `v_swappgsout` | 同上。不能用净差代替两种方向的活动量 |
| 2 MAJFLT：重大缺页次数 | E `PGMAJFAULT` | `v_io_faults` | 都在计事件，触发集合未证相同 |
| 3 MINFLT：轻微缺页次数 | E **`PGFAULT`** | **`v_vm_faults`** | 均非源码显式的仅 minor 数；标签一致反而能掩盖同类偏差 |
| 4 MEMFREE：空闲字节 | `i.freeram` 来自 `NR_FREE_PAGES` | `vm_free_count()` | 当下空闲，不是可用估计；VM 口径仍需对齐 |
| 5 MEMTOT：总量字节 | `i.totalram` 来自 `totalram_pages()`，未协商 OOM 时充放还会调 managed 数 | `vm_cnt.v_page_count` | P 此处未减气球占用。不要直接映成宿主 RAM；对照 L 276–300 |
| 6 AVAIL：不致交换可启动应用的估计 | `si_mem_available()` | `vtballoon_mem_available()` | 都是估计，公式不同，见 §5.4 |
| 7 CACHES：无额外 I/O 可快回收字节 | `NR_FILE_PAGES` | `vm_inactive_count()` | P 注释明说近似；inactive 不保证干净或全是文件页，未计 ARC。L 文件页也非逐页可回收证明 |
| 8 HTLB_PGALLOC：大页成功分配次数 | E+H `HTLB_BUDDY_PGALLOC` | 仅声明 | 缺项不是零 |
| 9 HTLB_PGFAIL：大页分配失败次数 | E+H `HTLB_BUDDY_PGALLOC_FAIL` | 仅声明 | 同上，不能由成功数恢复失败数 |
| 10 OOM_KILL：杀进程事件 | E `OOM_KILL` | 无 | 以下六项超出所核 V 标签表，不是该版要求 |
| 11 ALLOC_STALL：分配停顿 | E 各 zone 的 `ALLOCSTALL` 事件求和 | 无 | 次数不等于停顿时间 |
| 12 ASYNC_SCAN：后台扫描 | E `PGSCAN_KSWAPD` 转字节 | 无 | 区分后台扫描和分配者路径 |
| 13 DIRECT_SCAN：直接扫描 | E `PGSCAN_DIRECT` 转字节 | 无 | 工作量不是回收收益 |
| 14 ASYNC_RECLAIM：后台回收 | E `PGSTEAL_KSWAPD` 转字节 | 无 | 与 12 配对，不能由它推出时延 |
| 15 DIRECT_RECLAIM：直接回收 | E `PGSTEAL_DIRECT` 转字节 | 无 | 与 13 配对，计数窗口要相同 |

**如何发现“双方都叫 minor”仍然可疑？** 追到增量点。L [memory.c:6365](https://github.com/torvalds/linux/blob/7d0a66e4bb9081d75c82ec4957c50034cb0ea449/mm/memory.c#L6365) 的注释明确 `PGFAULT` 包括成功与失败；重大事件另见 4734。P [vm_fault.c:1699](https://github.com/freebsd/freebsd-src/blob/57035fd517131b3b5c05fb35e0516d6c89353b40/sys/vm/vm_fault.c#L1699) 在入口增加 `v_vm_faults`，1967 的 hardfault 分支又增加 `v_io_faults`。若一次走过两点，两个数都加，不能按互斥分类把它们相加。也不能贸然以差值修正：失败、覆盖路径、快照非原子和回绕都要查。另一个 [4a2479d5 版本](https://github.com/xz-dev/freebsd-src/blob/4a2479d5d5f8ba664cc76c36535b92823667f17c/sys/dev/virtio/balloon/virtio_balloon.c#L916) 的确写了截零差值、条件总量和 `vm_oom` 路线；这正是不能混用版本的例子。

### 5.4 从猜测到原函数差分

定义 `p(x)=max(0,x)`，`f,t` 为空闲数及目标，`i,j` 为 inactive 数及目标。先用有符号数学整数表示差值，最后再查 C 位宽。

- P 第四提交：`p(f−t + p(i−j))`；第五提交：`p(f−t)+p(i−j)`。二者不同**当且仅当** `f<t 且 i>j`。负空闲余量能抵消正 inactive 余量。第五版与“先总和后截零”则在两个差一正一负时不同。`Checks.lean` 的 `previous`、`headroom` 用自然数截断减法证明这两条。
- L：`p(F−R + C−min(⌊C/2⌋,W) + K−min(⌊K/2⌋,W))`。`F` 是空闲，`R` 是保留，`C` 是 active file 加 inactive file，`K` 是按页可回收 slab 加其他可回收内核页，`W` 是各 zone 低水位之和。**没有** `R=t, C=i, W=j` 的跨系统定理。
- 生成假说：给每个差值一个“是否先截零”的开关，最后统一截零。四种公式共用 256 个输入，`distinguish` 自动选到 `(0,1,1,0)` 和 `(1,0,0,1)`。两行分别辨出一个开关；每次至多有一项正一项负时出现区别，单个例子分不完。第五版与第四版、汇总截零、仅看空闲分别有 36、72、96 个不同。**这是四种候选内的位置识别，不是系统自动发现了所有可能公式。**
- 独立回查：把原文件两个 P 函数和 L 函数体抽出，P 前版只改函数名；冻结头文件宏和类型，以假计数器代替 VM，LP64、4 KiB、无溢出。L 的单 zone 替身人为设 `F=f,R=t,C=i,W=j,K=k`，另外两项置零。枚举五个数各 0..3，三函数各跑 1,024 次。P 独立输入仍只有 256 个；实际 C 返回分别为字节、字节、页。归一后最小辨别组之一 `(0,1,1,0,2)` 给 `[0,4096,8192]` 字节。它是能送进替身的算术输入，不宣称是三台机器同时可达的 VM 快照。

[P amd64 页定义](https://github.com/freebsd/freebsd-src/blob/57035fd517131b3b5c05fb35e0516d6c89353b40/sys/amd64/include/param.h#L95)、[ptoa](https://github.com/freebsd/freebsd-src/blob/57035fd517131b3b5c05fb35e0516d6c89353b40/sys/sys/param.h#L217) 与 L `pages_to_bytes` 都要求关注移位前类型；例如 `2²⁰` 页左移 12 正好 `2³²` 字节。P 先在 `u_long` 累加再转 `uint64_t`，这里没有证明 32 位所有组合下累加也不溢出。

### 5.5 两份实现都不能替规范做裁判

1. **10 与 6。** 1.2 `content.tex` 5680、5720 和 1.4 `description.tex` 290、330 均有 packed 的 10 字节项和缓冲大小 MUST 为 6 的倍数。[#45](https://github.com/oasis-tcs/virtio-spec/issues/45) 关闭讨论的是早期“每项 6 字节”，不是后一句已消失的证据。若按两驱动 `sizeof(entry)×n` 无尾填充，两个条件同时成立等价于 `3∣n`，所以不是所有子集都不可能。P 发 8 项 80 字节，L 依配置发 4/14/16 项 40/140/160 字节，均不满足该字面倍数。应记录“按此读法不符、请求规范澄清”，不能替作者偷偷改成 10，也不由此推出互操作失败。
2. **权限交叠。** V 179–198 先说目标小于实际时 MAY 用页，又说未协商 OOM 且目标小于等于实际时 MUST NOT 用页。例 `目标=1,实际=2,未协商` 同时命中两句。可能是特殊限制覆盖一般许可、`use` 指不同阶段，或比较方向需勘误；[#228](https://github.com/oasis-tcs/virtio-spec/issues/228) 亦提出疑问。MAY 不是 MUST，不能说原文强制同时执行和不执行，也不能替它颠倒不等号。检查器应并列给出条款、触发赋值与各读法结果。

**自动解释的边界。** 去掉标签后，条目可乱序时同一串数不能唯一恢复指标；去掉 `actual` 就不能由目标区分进度；去掉重查就要另证没有遗漏通知。这些是给定观察下的辨别理由，替代方案还可能用固定顺序、序列号、另一处状态等。为什么恰好 16 位标签、为什么是 256 或 8，往往有多种同样符合观察的答案。可以自动生成替代模型、淘汰不满足约束者、检索同时代记录；不能把唯一剩下的**已列候选**当成唯一可能历史。
