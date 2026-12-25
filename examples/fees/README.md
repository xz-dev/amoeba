# 逐笔计费与查询事件

## 准备环境

在仓库根目录运行。使用 Python 3.14 和 Lark 1.3.1。

```sh
export PYTHONPATH="$PWD/packages/sdk:$PWD/packages/frontend:$PWD/packages/core:$PWD/packages/tools:$PWD/packages/cli"
```

## 声明与实际返回分开查

[交付单样例](contracts.al)允许一张单既有运费又有取货码。参数处的 `:` 限制传入值；参数表后的 `:` 只限制正常返回。`:=` 只给类型起名字，既不创建订单，也不执行函数。`∩` 要求同一个值满足两边，`∪` 允许满足任意一边或两边。记录可以多给字段，调用不能多给键。

在仓库根目录，先读声明，再用已获准的本地模拟查一个输入：

```sh
source=examples/fees/contracts.al
amoeba check "$source" --entry 查错返 --json
amoeba simulate "$source" --entry 查错返 --scenario examples/fees/hundred.json
amoeba simulate "$source" --entry 待定 --scenario examples/fees/hundred.json
amoeba simulate "$source" --entry 查百元 --scenario examples/reports/empty.json
amoeba simulate "$source" --entry 查旧别名 --scenario examples/reports/empty.json
```

`check` 列出两个返回点，未运行也未证明。输入 100 时，`查错返` 走到 `return false`，不满足自然数要求，退出 1。`待定` 的 `omit` 同样退出 1，但没有正常结果，不是错返。`查百元` 返回 `true`。在允许修改的副本中只把免运费的 `≥` 改成 `>`，结果仍是布尔值，却不再满足满百免运费。`查旧别名` 第一次传入有效；通过旧别名把金额写成布尔值，第二次传入失败。标注不冻结对象。

加 `--json`，从 `signatures` 查看声明，沿 `type_bindings` 查定义，按 `contracts` 核对本次检查的路径和时点。场景实参仍为标量，记录由程序构造。检查不宣称穷尽所有输入。当前三个后端不能保留这些检查，会拒绝带标注的程序，不输出无检查的译文。参见[配套方法](../../skills/amoeba/references/types.md)。

## 哪句话需要重读？

客服想解释百元运费，开发者想用免零稿替换旧稿。先看[三句话](assessment/claims.md)和[两份做法](assessment/fees.al)，猜一猜：只增加一个允许零元的入口，哪一句会先错？[原题](uses.json)只给现有依据和样本的筛选办法，不列未来输入。可配合[推演 Skill](../../skills/amoeba/SKILL.md)使用。以下命令用已安装的 `amoeba`，也可以换为上面环境里的 `python3 -B -m amoeba_cli`。

```sh
work=$(mktemp -d /var/tmp/amoeba-assess.XXXXXXXX)
cp -R examples/fees/assessment "$work/project"
amoeba assess examples/fees/uses.json --root "$work/project"
```

默认只预览，退出 1。确认只在本地模拟、允许保存读数后执行：

```sh
amoeba assess examples/fees/uses.json --root "$work/project" --allow-simulation --out "$work/base.json"
```

三句都相符。另在副本里新增一个入口，重开同一题：

```sh
printf '\n补单样本() { return [0] }\n' >> "$work/project/fees.al"
amoeba assess "$work/base.json" --root "$work/project" --allow-simulation
```

两处百元判断不变。新增批次读数 `[8, 0]` 只推翻“换稿”，退出 1。`[]` 是空批，不能代替 `[0]`。从原副本另试：只改 `≥` 为 `>`，现状过期、要求未履行，网店两稿却仍同答。只改 `return 8` 为 `return 9` 时，两稿仍相等；需要独立保护金额就加上 99 元的要求。以上都是模拟，不能批准切换真实服务。

**自己的材料。** 以 `uses.json` 为例，每个用途只关联获准披露的一行原文、条件、最低依据与入口。`current` 描述当下，`history` 保留固定时的模拟读数，`requirement` 是已采用的要求，`proposal` 仅预览。若原要求中只有一处数字与预期相同，单独改这个数只提示拟议值。也可用 `proposals` 显式关联其他拟议行和值。`comparison` 比较两份单参函数的标量返回。`scope` 将已确认的范围行对应到顶层无参样本函数的名称后缀。只需给当前规则；遇到未经确认的新文字就停在待查。

目前只读指定根内一个 UTF-8 文档和一个无导入的 `.al` 文件。`minimum: return` 只核登记的返回值。要求 `all_inputs`、`events` 或 `external` 时不能凭这些读数放行。只从可信题主取得原题和保存文件；摘要用于识别变化，不认证作者。`--out` 只新建根外文件，保留读数须有披露许可；引用丢失或有歧义时不另存。重开不继承模拟许可。

`--json` 的 `uses` 从原句查定义、条件、读数、变化和缺口，`reverse` 从定义反查使用处，`unlinked_lines` 列出未核的非空行。行号从 1 开始。退出 0 只表示所查相符；1 包括待查与反例，2 表示输入错误。不能仅凭退出码判断原因。

重开已存笔记时，原件丢失只报告缺口与可用旧依据。预览不会另存一份删掉旧读数的新基线。若一个样本缺名或重名，查 `unresolved` 的候选起始位置（从零计的 Unicode 码点）和 `gaps`，其他样本的反例仍有效。无法划清声明边界时须先修复模型。

## 不让工作稿自己挑验收题

`question.json` 固定三笔普通订单、独立预期、应保持的两笔和 `current.al` 的内容摘要。原稿故意把满百写成超过一百，`correction.al` 只改这个比较。用已安装的 `amoeba` 在仓库根目录试：

```sh
q=examples/fees/question.json
amoeba replay "$q"
amoeba replay "$q" --allow-simulation --case 99 --case 101
amoeba replay "$q" --allow-simulation
amoeba replay "$q" --allow-simulation --candidate examples/fees/correction.al
```

| 操作 | 应当看到 | 退出码 |
|---|---|---|
| 只预览 | 0/3，不运行模拟 | 1 |
| 只查两端 | 2/3，漏了 100，不能通过 | 1 |
| 完整核对原稿 | 3/3，100 元预期 0，实际 8 | 1 |
| 完整核对改稿 | 3/3 全符，99 和 101 仍收 8 和 0 | 0 |

没有安装时用上面的 `PYTHONPATH`，把 `amoeba` 换为 `python3 -B -m amoeba_cli`。加 `--json` 可查原题和运行版本、每个入口的名字查找、来源、原始模拟事件、未消费响应和缺口。`--external`、`--timeout-field` 只说明模拟环境。默认从头复算，不读取上次答案；执行授权只对这次受控模拟有效。

### 怎么确认还是原来的题？

不指定版本时，`replay` 把你选的文件当作本次原题。若要验同一题，先从题主核过的原件独立保存摘要，不要在收到候选后从候选提供的文件重新取值。预览也会显示 `原题 SHA-256`，JSON 中为 `version`。下面假设刚取得的是可信原件：

```sh
q=examples/fees/question.json
pin=$(sha256sum "$q" | cut -d' ' -f1)
work=$(mktemp -d /var/tmp/amoeba-replay.XXXXXXXX)
amoeba replay "$q" --question-sha256 "$pin" --candidate examples/fees/correction.al \
    --allow-simulation --json > "$work/checked.json"
amoeba replay "$q" --question-sha256 "$pin" --candidate examples/fees/correction.al \
    --allow-simulation --derivation "$work/checked.json"
```

改预期或删保持项会改变原题版本，指定旧摘要时退出 2。提供 `--derivation` 时必须另给原题摘要。工具从原题重建前提、每个情境及候选和应保持的原版观察。不会按旧报告选择入口、读取报告提到的路径或执行它的命令。CLI 直接重算；Python 宿主也能用 `reuse=Rechecks()` 复用自己已核的确定性观察，不采纳外来缓存。

`direct_status` 是按原题复算的结果，`derivation` 只核这份有限重放推导，不检查任意证明。少一个情境、漏保持项证据或混用不同版本时，列出 `gaps`，即使直接重算相符也不通过。已确认的业务反例仍然保留。附加报告打不开或格式错误时，`derivation.status` 为 `invalid`，原题复算的结果与实查范围仍可读。原题本身不合法或摘要不符时则停止，退出 2。

**自己出题。** 用可信的原题文件，不从待查程序生成预期。`source` 相对原题目录，`baseline` 逐个列出主文件和显式导入闭包在该目录内的相对路径与原始字节 SHA-256。重放要求导入路径直接指向实际文件，不接受链接改指：只核对文件集合会漏掉两条链接互换目标。改了基线须重新核实来源，再批准新题。`cases` 中每个编号指定入口、按定义顺序的整数或布尔实参和模拟响应序列。`expected` 独立给出各编号的标量返回值，`preserve` 指定改稿还要与原稿同答的编号。缺预期不删行。空题、重复键、基线不符等输入错误退出 2。

候选只提供一个 `.al` 文件的内容，放在原主文件的位置试算，不能打开新增依赖、替换原题或改动磁盘。本题的标量预期只比较返回值；即使全符，也没有证明事件等价、命中真实服务或修复外部实现。要把事件与剩余响应也列为保持项，见[读取与关闭](../cleanup/README.md)。

**只查调用关系。** 在同一 Python 环境运行：

```python
from pathlib import Path
from amoeba_session import capture

snapshot = capture(Path('examples/fees/batch.al'), externals=('记录查询',))
print(snapshot.direct_calls('订单费用'))
```

`capture` 为独立运行固定显式导入的文件内容，`direct_calls` 只展开所选入口，其他顶层定义只需可辨认的声明头和边界。`bound` 指向声明，不表示执行过。`lookups` 的 `candidates` 为空表示这次在该范围没有找到名字，不代表其他版本也找不到。完整分析可向 `snapshot.analysis('订单费用', lookups=记录)` 传入空列表收集查找。

## 改动后，哪些读数需要重算？

一次性命令仍从头查。要对照多版，先在上面的临时副本中保存 `base.json`，确认每一版均获准本地模拟。以下示例从仓库根目录启动同一个 Python 进程。两次提示之间，可在获准副本 `project/fees.al` 末尾添加 `补单样本() { return [0] }`。先用未改的副本，第二次加该入口，第三次撤销。不要改原题或在复查期间编辑文件。

```sh
python3 -B -i -c 'from pathlib import Path; import sys; work = Path(sys.argv[1])' "$work"
```

```python
from amoeba_recheck import Rechecks
from amoeba_assess import assess

cache = Rechecks(verify=True)

def check():
    note, root = work / 'base.json', work / 'project'
    result = assess(note, root, allow_simulation=True, reuse=cache)
    print(result['reuse'], result['uses']['换稿']['readings'])
    cold = assess(note, root, allow_simulation=True)
    assert result['uses'] == cold['uses']

check()  # 每版手动调用一次
```

这三版各需新算 3、1、0 项。每个单笔用途算一项，每个样本的两稿对照算一项。新增样本得到 `[8, 0]`；另两处用途仍相符。查 `hits` 看命中数；`verify=True` 对每次命中另做一次冷算，数在 `verified`，不含示例末尾显式跑的整题。`unfixed` 表示无法固定而没有复用。每版都会重新查名字、范围、权限和保持项；重算数不是运行时间。两个结果一致仍要核独立原题。

同一实例也可传给 `amoeba_replay.replay(..., reuse=cache)` 和 `run.inquire(..., reuse=cache)`。`cache.generate(snapshot, 'python', 入口名)` 只对所选入口及依赖在内存生成，不写出、不执行；另两种目标是 `lean`、`mermaid`。只在一个可信调用者的进程内使用。换人或撤权时执行 `cache.revoke()`，不转交实例。核验失败抛 `ReuseMismatch` 并停用对应类别；有权时从 `cache.differences` 查两份结果或失败类型。没有获准保存的内容不写入笔记。

## 没有运行日志，怎样追查为什么改？

先给仓库根目录和文件名。不用先写调查笔记、模型或预测。比如，从本仓库的设计稿查起：

```sh
amoeba inspect --root . --evolution docs/amoeba-v1-design.md
```

默认显示本地 Git 在该路径上最近一次改动的提交说明、各父本和至多十条历史线索。用 `--rev` 选一次提交，`--patch` 看相对每个父本的差异，包括被删的注释。合并提交可能被 Git 的路径历史简化掉，可以直接给它的提交号。不自动追踪改名，不把最早看到的版本当作首次引入。

下面把 1.6 的改动连到同版研究的第 3.3 节。保存链接是可选的：

```sh
work=$(mktemp -d /var/tmp/amoeba-history.XXXXXXXX)
amoeba inspect --root . --evolution docs/amoeba-v1-design.md --rev 8111081 \
    --document 'docs/reports/11-trustworthy-rewriting/ROADMAP.md#33-如何查从哪一次开始不同' \
    --inference '可能是为了避免把纠错误当成忠实翻译' --out "$work/why.json"
amoeba inspect "$work/why.json" --root . --patch
```

`why.json` 只留文件、完整提交号、链接和主动补充的文字。分支和工作树再变，仍从原提交读取。`--inference` 记事后推断；`--decision` 另记已知的取舍，例如放弃哪个方案及理由。都不是提交原话。旧注释可以解释当时为何保留一个分支，不一定说明后来为何删除，更不代表今天必须如此。

`--document` 可重复。仓内文件按所选版本核对，章节由读者核实。想读全文，在仓库根用 `git --no-lazy-fetch --no-replace-objects cat-file blob 81110819f3d9cb09c8a3df010faed2f96df0732b:docs/reports/11-trustworthy-rewriting/ROADMAP.md`。同样可换成报告里的父提交号和源码路径。HTTP(S) 只记链接，不访问、不保证内容不变。只填允许披露的文字和不带凭据的链接。

这里需要支持 `--no-lazy-fetch` 和 `--attr-source` 的本机 Git 及本地 `.git` 目录。缺父本或关联文档时列出缺口，退出 1，不写新笔记；修订或源码读不到、笔记未固定版本、输入不合法时退出 2。不回退到工作树，也不联网补取。`--json` 中 `history` 表示沿革，`real_observation` 仍为 `not_observed`。下文的 `--record` 只在另查已有运行证据时使用。

## 陌生代码：先把两处疑问分开

把 [original/](original/) 当作只读业务目录。你不必安装 AWK，也不必执行 [fees.awk](original/fees.awk)。还不知道 `next` 的含义时，先在业务目录外记下问题和原文：

```sh
work=$(mktemp -d /var/tmp/amoeba-notes.XXXXXXXX)
printf '%s\n' '{"question":"这里会跳过什么？","regions":[{"file":"fees.awk","text":"next"}]}' > "$work/question.json"
amoeba inspect "$work/question.json" --root examples/fees/original --out "$work/spot.json"
amoeba inspect "$work/spot.json" --root examples/fees/original --json
```

`located` 只说明找到了原文。重开时核对 `question`、`regions` 中的原文、字节范围和版本。没有预测就省略 `predictions`，不要填空数组。返回的 `predictions: []` 和 `real_observation: not_observed` 表示既没有预测，也没有实测。

再看 [notes.json](notes.json) 中的四种解释：恰好 100 元时收费吗？遇到免收订单时，后面的订单还处理吗？

```sh
amoeba inspect examples/fees/notes.json --root examples/fees/original --out "$work/saved.json"
amoeba inspect "$work/saved.json" --root examples/fees/original --json
```

前两次输入 `99`、`101`，四种解释各自给出相同预测。输入 `100` 可以区分 `>=` 和 `>`；先给 `101` 再给 `99`，可以区分 `next` 与 `exit`。这些是人写下的预测，不是实测；退出 0 只表示能定位原文并读回笔记。

- 只读取 `regions` 点名的文件。`text` 是选区原文，允许重叠和跨文件。重复片段需给 `start`，从 0 开始数 UTF-8 字节。选区终点不含在内；不转换换行。`structure`、`meaning` 是可选线索。
- `predictions` 保留原始输入和同一组解释各自的预测。未知写 `null`，只有已知答案不同才报告可区分。
- `--out` 只新建业务目录外的文件，写入选区、范围、项目位置和整文件摘要。只在获准保存所引原文时使用。重开已保存笔记，版本改变时报告失效并退出 1，不自动换绑。文件不可读、选区有歧义或输出已存在时退出 2。

## 直接运行项目或测试

用现有工具运行项目或测试，或取已有运行记录。保留实际版本、入口、输入、输出和观察点；若超时或异常退出，保留失败原因。用[外部绑定](#从普通伪代码反查外部原文)定位实现，再[复核已有观察](#有入口记录哪些位置仍是未知)。不需要先调用 `amoeba preview`。确认一份记录是在核对证据，不是在批准运行。

### 可选：只查看一条命令

现有 `preview` 只读指定的 UTF-8 文件。下面在 Bash 中预览两行输入，最后一行也有换行。不需要安装 AWK：

```bash
amoeba preview --root examples/fees/original --source fees.awk \
    --stdin $'101\n99\n' -- /usr/bin/gawk --sandbox -f /input/fees.awk
```

`--` 后每一项都是目标参数。`--json` 等 Amoeba 选项写在它前面。预览原样显示参数和标准输入，只给可公开的测试数据，不要传密钥。调用终端仍会解释你写的引号和变量。Amoeba 不再拼接命令，不查找或启动目标，也不从项目里读命令。

`preview` 只显示文件版本、原样参数和输入。它不推测工作目录、超时或运行环境。`plan_sha256` 只标识这份描述，不能当作执行证据。预览退出 1 表示没有执行观察，输入错误退出 2。

## 从普通伪代码反查外部原文

[这份对应](mapping.json)只问普通单笔。它从 `按金额计费` 的定义和 `订单费用` 内调用它的位置出发，两端都指向原文中的门槛和费用。用 `--model` 明确选定模型，不沿导入找其他模型，也不运行模型或原件：

```sh
work=$(mktemp -d /var/tmp/amoeba-links.XXXXXXXX)
amoeba inspect examples/fees/mapping.json --root examples/fees/original \
    --model examples/fees/batch.al --out "$work/saved.json"
amoeba inspect "$work/saved.json" --root examples/fees/original \
    --model examples/fees/batch.al --json
```

只想定位时，像本例一样省略 `predictions`，不用编造竞争解释。`links[0]` 是定义，`links[1]` 是调用。`reverse["门槛"]` 列出 `[0, 1]`，可查回二者的模型原文、文件和位置。`regions` 中每个有名字的选区用唯一的 `id` 引用。嵌套函数和类方法也能选。同名定义或同一函数内多次同名调用时，在 `links` 的相应项加 `start` 指定定义或调用位置。两端都用 UTF-8 字节半开范围，包括原文件的回车和换行。

重开时模型或选区所在文件改变，旧关联标为 `stale`。只在笔记列出的原件中搜索原文；移到新文件时另加 `--search 子目录/新文件.awk`，可重复。零处表示在已查文件里找不到，多处保留全部；即使只有一处也需人工确认。旧笔记和历史位置不变。要采用新位置，核实上下文后修改未固定版本的笔记，再另存为新文件。`located` 说明能定位，不能证明该处执行过或行为相符。

### 为什么只撤回日报的证据？

如果适配器已核实某个入口的**完整依赖范围**，可以给对应的 `links` 项加 `dependencies`。例如，一次查询实际要经过客户端和传输库，发送次数还依赖工具、构建配置与探针：

```json
{"definition":"日报","regions":["日报入口"],"dependencies":["client.py","transport.py","tool.lock","build.cfg","probe.py"]}
```

只列根目录内获准读取的相对文件，包含间接依赖；不必重复列该项选区文件和模型文件。相关工具、假设或环境不在目录里时，可以列能准确反映版本的现有清单。工具只核对内容指纹，不执行这些文件，也不把额外依赖当作可展示的源码。`--out` 保存路径与版本，重开时会重读。

使用 `--json` 的 `links[i].binding` 作为该目标观察和预期的 `binding`，两份都填 `target: i`。只允许引用这一目标的选区。`dependents` 从文件反查模型位置；`invalidated_by` 解释什么改变了。传输库一改，依赖它的观察失效，即使日报入口没动。月报若有独立的局部绑定且没有该依赖，仍可单独核对。失效不代表已经发生业务差异，必须在新版本取得观察才能下结论。

`dependencies: []` 表示已核实没有额外依赖，不表示未知。不能确认完整范围时，省略它，保留整份笔记绑定，只把历史记录当作当时的观察。未登记的外部变化不会被自动发现，不能据此证明今天的实现仍然相同。参考[按目标失效测试](../../tests/integration/test_external_dependencies.py)。

### 只改门槛，和同时改实现

[实际绑定测试](../../tests/integration/test_bound_threshold.py)在临时目录运行一个独立的 Python 计费入口，取整数元 99…121 的观察。先按满 100 免收核对 23 行。独立要求改到 120 后，同一实现、同一批观察只有 100…119 的预期变了。改实现时若把 `≥120` 写成 `>120`，旧观察已不适用。新版本全部 23 行重查，恰在 120 元发现反例。若改为整批满额免收，还必须查 `[60,60]`，不能只验单笔。

`amoeba_evidence.inspect(..., reuse=Rechecks(verify=True))` 每次都重读范围、版本和确认。仅复用已确认且输入不变的逐对比较，另用冷算核实命中。`recomputed` 数的是比较次数，不是外部调用次数。比较函数不启动程序。适配器只在核实旧规则与新规则在本行确实等价时保留该行的依据。

## 有入口记录，哪些位置仍是未知？

`generate --json` 的 `generation_source` 描述生成行来自哪些模型字符（Unicode 码点），不证明执行。`inspect --model` 的 `implementation_location` 描述候选实现位置（UTF-8 字节）。历史观察、独立预期另存为两个仓外文件，不写入上述定位。`inspect` 不启动程序，也不保存你的确认决定。

以下是**虚构测试数据**，演示如何读取已获准查阅的历史材料，不是这份 AWK 的运行结果。在受控副本中使用。将两个文件的 `binding` 换成取得材料时对应的 `inspect --json` 的 `binding`。不能把旧日志改贴到今天的绑定版本。

`observation.json`，只确认入口有一次返回，未探测任何内部位置：

```json
{"kind":"observation","binding":"绑定摘要","source":"测试日志@1","entry":"fees","input":"100\n","probe":"入口探针@1","hits":[],"output":"8\n"}
```

`expectation.json`，另一来源独立规定了同一入口的预期：

```json
{"kind":"expectation","binding":"绑定摘要","source":"独立要求@2","entry":"fees","input":"100\n","expected":"0\n"}
```

```sh
amoeba inspect examples/fees/mapping.json --root examples/fees/original \
    --model examples/fees/batch.al --record observation.json --record expectation.json
```

先检查每份文件的来源、版本、输入、探针范围及独立性，确认无误才在同一命令分别加 `--confirm-record <该文件的摘要>`。摘要用来识别文件，不担保提供者可信。对真实记录只提供获准披露的字段，不要写入凭据。更改内容须重新确认，下一次不带确认选项就只显示线索。

- 只有入口记录：`real_observation` 为 `historical`，内部两处仍是 `unknown`，不表示没有执行。只有实际探测过门槛时，才能在对应的记录中给 `hits` 写入 `["门槛"]`。
- 两份都确认：按同一绑定、入口和输入逐字比较输出。上述例子会给出反例，不能据此断定原因。同源记录不能充当独立检查；不同来源是否真正独立仍须人核实。
- `records` 列出逐份状态，`comparisons` 用两份摘要关联对照。版本失效、反例或同源对照退出 1，格式错误、确认摘要不匹配退出 2。单纯查看记录退出 0 不代表验收通过。改写、删除或损坏一份记录时，`record_issues` 列出缺口，不把旧确认转给新内容。未匹配的摘要不能用来猜文件或目标；其他有效对照与反例仍保留。

### 这次运行的输出能作证吗？

仍用上面的命令和两份仓外文件。以下是**构造的反例**，不是 AWK 实测。假设只采集了标准输出：进程正常结束，却对 100 元收了 8 元。要核对 `订单费用` 内的调用，填本版定位编号 `"target":1`，不编造任何内部命中：

```json
{"kind":"observation","binding":"绑定摘要","source":"测试日志@7","entry":"fees","input":"100\n","probe":"结算输出@1","target":1,"hits":[],"output":"8\n","execution":{"status":"exited","exit_code":0,"argv":["fees","--single"],"cwd":"/work"}}
```

独立预期要点名同一探针和核对目标。`target` 从 0 开始，只在当前 `binding` 内有效。两份都省略它时，只对照入口，不推断要核对哪个模型位置。

```json
{"kind":"expectation","binding":"绑定摘要","source":"独立要求@2","entry":"fees","input":"100\n","probe":"结算输出@1","target":1,"expected":"0\n"}
```

- 两份都核过后，`review.status` 为 `counterexample`。从 `links[1].checks` 取摘要，在 `records` 查入口、命令、目录、输入、退出码、输出和预期，按 `comparisons` 查差异。反向从 `target` 回到 `links[1]` 的调用点。没有核对 `links[0]` 的定义，两处内部覆盖仍为 `unknown`。
- 若要求门槛处必须有观察，给预期加 `"required_hits":["门槛"]`。此时上面的记录不足。只有探测到该位置才给观察填 `"hits":["门槛"]`。`model_links` 和 `links[i].observations` 只反查命中选区关联的模型位置。即使两处都关联这个选区，核对目标仍只有 `#1`。
- 把 `execution` 换成 `{"status":"timeout","reason":"超过 2 秒"}`，同一段输出只算失败现场，不参与业务对照。`exited` 必须给整数 `exit_code`，非零为 `abnormal_exit`。正常退出但没采到输出时省略 `output`，不能用 `""` 代替；空字符串表示确实观察到空文本。
- `unavailable`（工具不可用）、`skipped`（跳过）、`no_samples`（空样例）、`not_run`（例如只有命令文本）都填 `hits: []`，不填输出和退出码。`argv`、`cwd`、`reason` 可省略，不查找命令或目录。只给可公开的内容，不传环境变量和凭据。`--out` 不保存运行记录或确认。
- 只在当前绑定、入口、原始输入、探针相同且必查位置齐全时对照。旧格式没有进程状态，只能与旧格式预期对照，不能推断退出码。缺项看 `review.gaps`，不能借另一条记录补命中。只核本次提交的材料，不推断整套测试已覆盖。
- `view_only` 表示只查看尚未确认的材料或未配对的旧记录，退出 0 只表示读取成功。确认新格式材料或已有对照后，`supported` 表示所查项相符，退出 0；`pending` 表示未决，退出 1。已发现的反例优先，仍列其他缺口，退出 1。

## 四个候选，哪一笔能分开？

[观察摘录](awk-observations.json)来自同一轮外部隔离实验，不是 `simulate` 的结果。原件与三份只改比较符、跳转词的副本，各用四个新进程。每行末尾都有换行。16 次进程都正常退出，标准错误为空。观察点只有标准输出；不能据此给 `next` 或 `fee += 8` 标记命中。

| 输入 | 原文 `>= next` | `>= exit` | `> next` | `> exit` | 累计相容数 |
|---|---:|---:|---:|---:|---:|
| 99 | 8 | 8 | 8 | 8 | 4 |
| 101 | 0 | 0 | 0 | 0 | 4 |
| 100 | 0 | 0 | 8 | 8 | 2 |
| 101 后接 99 | 8 | 0 | 8 | 0 | 1 |

逐条用 `inspect` 对照各自版本的[事前预测](notes.json)，核对目标是 `整批费用`。16 条记录都与各自的预测相符。筛选时换一个问题：哪种解释能说明**原文**的输出？`100` 专查等号；`101` 让两种比较都成立，下一笔 `99` 专查是否继续。两份 `exit` 都按预测输出 0，恰好因此解释不了原文的 8。只在这四份里辨认出原文，不能反推业务意图。

摘录的 `binding` 指原实验，不要把它改贴到新目录。[回归测试](../../tests/integration/test_settlement.py)只核副本指纹、输入、输出、退出码和相容数，不运行 AWK。

## 晚一笔入账，能按单笔求和吗？

[结算模型](settlement.al)只比较有限非负整数列表的最终运费。`逐笔` 把原件的规则交给[单笔计算](correction.al)，用 [整批费用](batch.al) 求和。`先计后减` 先按笔数计费，再对 `H` 判真的每笔减 8，需要能重读列表。`H` 须纯、总能返回且只看本笔；当且仅当它在允许金额上等同于满百判断，结果才与逐笔一致。`漏等号` 传入另一个实际操作，单笔 100 就能反驳合并。

```sh
amoeba simulate examples/fees/settlement.al --entry 入口 --scenario examples/reports/empty.json
```

按顺序看四批：空批全为 0；`[100]` 暴露漏等号（0 对 8）；`[100,99]` 暴露提前结束（8 对 0）；`[60,60]` 暴露整批凑单（16 对 0）。后两种错法在所有单笔上都能答对。

`延迟入账` 每步写入上笔暂存的 `q`，本笔费用 `f(x)` 先留着，结束时补记。与上一步立即结算相比，差是 `q + f(x) − q = f(x)`。初态为 0，读过 99 可达 8。金额小于、等于、大于 100 时，后继分别为 8、0、0，仍在这两行内。划分依据是程序只按门槛选择常数，不是三个样本能代表任意计费程序。累计值不参与分支；若改成整批凑单，就不能再这样消去前缀。

这些是整数模型的结论，不是额外的 AWK 实测。若观察扣款和退款，先扣 8 再退 8 不等于没有扣款。

## 两边都收 8 元，为什么仍然错？

只核普通单笔，金额和运费都是整数元。[原题](question.json)要求 `99→8、100→0、101→0`。下面用已安装的 CLI、出厂前端和 Python 目标，在仓库根目录运行。测试脚本会执行本次生成的 Python；AWK 一侧只读[历史摘录](awk-observations.json)，不会重跑。

```sh
python3 -B tests/cross_target/test_fee_comparison.py
```

输出六行 JSON，前后三行分别用 `current.al` 和 `correction.al`。先看 100 元：

| 核对对象 | 独立要求 | 模型模拟 | 生成的 Python | 历史 `> next` 实现 |
|---|---:|---:|---:|---:|
| 原稿 | 0 | 8 | 8，反例 | 8，反例 |
| 只改参考程序的源码 | 0 | 0 | 0，相符 | 8，反例 |

两端按**同一笔金额**配对，不共享版本、入口或原始输入。`actual.record` 中的一行 `100` 对应 `reference.record` 的 `args: [100]`。前者保留 AWK 副本指纹、原绑定、整批目标与标准输出，后者保留生成物指纹、模型定义、代码位置和原始 JSON，取 `result` 比较。两份版本不互相覆盖。旧实验检验 `> next` 的预测，所以收 8 元符合预测。这道题检验独立业务要求，所以同一个 8 元是反例。没有发现内部命中，不能认定错因。

[对照脚本](../../tests/cross_target/test_fee_comparison.py)是本题的适配器。它从原题取输入和预期，独立核对记录来源、版本与单位后，调用 `amoeba_evidence.compare_outputs`。这个 Python 接口只比较可信调用方提供的单个标量情境，不接受运行命令。参考端的调用来源未知时传 `reference_calls=None`；已核实的调用按 `(版本, 入口)` 给出。参考程序只是换标签或转调同一入口时，`independence` 为 `not_independent`。来源未知为 `unknown`。两端都相符且来源独立时才通过。来源关系不改写逐侧结论，缺观察也不能抹去另一侧已有的反例。记录本身不能证明来源可信。

### 收 8 元的译文反而更忠实吗？

只看 `> next` 版本，答案是**是**。在 100 元这行，`current.al` 如实保留了错误；只把比较符改成 `≥`，工作稿就符合这条要求，但不再忠实于原行为。上面同一条命令的每行还包含：

- `mapping`：按[原件清单](translation.json)回查金额、门槛、跳转、加费和结算与 `运费` 的关系。这里按指纹在临时目录恢复原件字节，只为定位。它与实验中 `整批费用` 的旧绑定分别保留，不据此补记内部命中。
- `fidelity`：这一输入下是否与原实现同答。`actual.status`、`reference.status` 分别回答是否符合独立要求。新要求另立版本，不覆盖原来的观察。拟议要求不能当成已批准的预期；原题缺预期时仍能比较两端。
- `delivery`：只看这一行的修正条件。`99`、`101` 必须保持，`100` 可以改变。只改 `.al`，没有独立的替换实现记录，修正仍为 `pending`。即使拿另一份已测的 `>= next` 副本作候选，三行全符也不意味着线上实现已更新。

`amoeba_evidence.review_translation` 只接受适配器已核过的情境。要求事件时，没装探针是 `missing_events`；确认事件列表为空才说明没有事件。测试中的同源、跳过、错绑和缺观察分别报告，不会用某一侧的缺口抹掉另一侧的反例。缺历史摘录仍能查译文；参考程序不可用时仍能查历史收费。只有原题本身被替换时，这份固定演练才拒绝把新题当作旧题。

## 两笔 99 元能共用一个计价接口吗？

[把两种答复分别代回调用者](membership.al)。若只传金额，而且完全听从 `H`，普通 99 元要收 8，只允许假；会员 99 元要免收，只允许真。纯函数对同一金额不能同时给两种答复。

让会员先返回后，两种假设答复下会员都收 0，且 `记录查询` 没发生，响应仍在。普通 99 元查询一次，需要假；普通 100、101 元也各查询一次，需要真。[测试](../../tests/integration/test_batch_fees.py)分查金额、实参、次数与余项，不从零元倒推未查询。没有接入真实会员服务。

## 逐笔计费

[batch.al](batch.al) 的场景只提供模拟响应，订单写在 `入口()` 里。

```sh
python3 -B -m amoeba_cli simulate examples/fees/batch.al --entry 入口 --external 记录查询 --scenario examples/reports/four_successes.json
```

普通订单单笔满 100 元免收，否则收 8 元。会员直接免收。`记录查询` 只用来观察查询对象和次数，是否免收由本地比较决定。示例的两笔普通订单分别为 100 和 99 元，合计收费 8 元，查询两次。

在副本中把第二笔改为会员，再观察金额和查询事件。再把会员判断移到查询之后：金额即使不变，计价方也多收到了一笔会员金额。运行[独立对照](../../tests/integration/test_batch_fees.py)可核对 8 笔订单的每次访问。

`整批费用` 每次以 `记录=当前记录` 调用传入的操作。`订单费用` 接收记录，再取出金额。若直接传入 `按金额计费`，它只接收 `金额`，首次调用时会指出错键，不会自动按位置接上。这里没有连接实际计价服务。
