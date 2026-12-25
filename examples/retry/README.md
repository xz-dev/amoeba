# 用一次订单查询分清调用和重试

## 给未参与实现的读者

先只打开 [orders.al](cases/orders.al)，看 `本月订单` 调用的那一行。假设现在是六月：这里的 `3` 控制什么？哪一种响应会让程序再查一次？请先说出预测，再向下读定义。

试着让月份保持不变，把超时后允许的重试改成一次。假如前两次都超时，第三次本来会成功，程序会查几次？假如第一次就被拒绝呢？这两题用来检验代码本身是否说清了意图。下面只使用模拟响应，不连接业务系统。

## 在仓库根目录试运行

使用下述 Python 和 Lark 环境，无需安装目标后端。以下是 Bash 命令：

```sh
export PYTHONPATH="$PWD/packages/sdk:$PWD/packages/frontend:$PWD/packages/core:$PWD/packages/tools:$PWD/packages/cli"
input=(examples/retry/cases/orders.al --entry 本月订单 --external 客户端.查询 --timeout-field 超时)
python3 -B -m amoeba_cli check "${input[@]}"
python3 -B -m amoeba_cli simulate "${input[@]}" --scenario examples/retry/timeout-success.json
```

默认先显示结果，再按顺序列出每次调用及源码位置。`timeout`、`success`、`denied` 分别表示超时、成功、拒绝。`check`、`simulate`、`generate` 都可以在子命令前或后加 `--json` 取得原来的机器报告，例如：

```sh
python3 -B -m amoeba_cli simulate "${input[@]}" --scenario examples/retry/timeout-success.json --json
```

`check` 只读入和检查。默认 `--scope entry`，只检查指定入口和它的静态依赖。检查全部显式导入和所有定义时写 `python3 -B -m amoeba_cli check "${input[@]}" --scope all`。`simulate` 视 `客户端.查询` 为受控请求，用 `超时` 读取响应是否为 `T`。模拟输入只提供入口实参和响应；`cases/cases.json` 是独立验收表，不作为运行时配置。首轮数值只支持自然数，拒绝负数字面量和减法下溢。输出的 `snapshot` 标识本次源码与外部声明，位置以 Unicode 码点计，行列从 1 开始。`events` 只列已收到响应的请求。

## 从一段订单程序得到另一段

[把程序当数据](../program/README.md)：用另一份 Amoeba 程序查出 `查询订单` 的定义与使用处，引用原件里的 `1`，只改变循环条件。先读差异，再另行模拟。试一组返回相同、消耗次数不同的响应。

## 次数一样，为什么放行错了？

先固定业务事件：超时、成功、拒绝、拒绝。六月订单最多重试三次。第二次已成功，应该放行，两次查询都必须用 `月份=6`。供应方交换成功和拒绝的码后，旧循环拿到 `T D S S`，消耗 `T D`，余下 `S S`。它仍只查两次，却交回 `D`。若下游只认 `S`，就会拒绝这次成功。

沿用上面的 `PYTHONPATH`，或使用已安装 CLI、出厂前端和内核的 Python：

```sh
python3 -B examples/retry/response_codes.py
python3 -B -m unittest discover -s tests/integration -p test_response_codes.py
```

[六种换码](response_codes.py)的每个行名依次给出超时、成功、拒绝的新码。每行查同一批 81 串。按业务事件确定停止位置和放行预期，另用编码表核对请求顺序、已消费的响应、余项及返回码。先解码一列在**进入循环前**统一还原，再查整条轨迹和放行；单改最后的成功判断不能补回漏查的请求。

- `TDS`：次数 81/81 相同。旧放行只对连续四次超时同答。先解码则 81/81 全符。
- 改了超时码的四行：次数都只有 27/81 相同。用三循环 `SDT` 试错方向：新版 `D` 本应还原成 `S`，顺着编码表反而读成 `T`。

在 Python 中用 `amoeba_recheck.check_consumer(contract, routes, observed, complete=...)` 每次核一项判断。`contract` 从独立业务事件取布尔预期；`routes` 按路线名给出事件到接收码的对应；`observed` 是调用者对各接收码的实际判断。`rows` 可回查各行。不同路线让同一码需要两种回答时，`failures` 给出两条路线、接收码和两个来源。一路把成功和拒绝压成同一码时，仍能判断是否重试，不能再判断是否放行。缺某行填 `None`，不能确认穷尽时传 `complete=False`，查 `gaps`；已找到的反例仍保留。

表中只数相符的串。轨迹不符时看首个反例，缺记录时看未决数和首个缺证输入。表下的单码探针只查还有预算时是否再查、最终码能否放行。即使三个探针全同答，也要单独核对混合串。

这里枚举的是明列的路线和固定预算下完成的查询。放行是实验加的下游观察，既不改变原场景，也不证明真实服务发了几个包。

## 只改月报，为什么还要查日报？

[双入口复核](../../tests/integration/test_report_budgets.py)取上面的查询循环，在临时副本中给日报、月报各设 3 次重试。原题只把月报改到 1 次，日报的 81 个情境全部列为保持项。不改 [daily.al](daily.al) 原本的零重试样例。

```sh
python3 -B -m unittest discover -s tests/integration -p test_report_budgets.py
```

对每个入口取长度 4 的全部响应串。预期从业务要求取得，逐个比较返回、请求名、月份、响应和余项。若两处都改成 1，月报全对，日报恰有 9 条反例：前两次都是超时，后两次各有 3 种可能。只改月报则 162 条全符，不推断未试的响应串或真实服务行为。

## 在副本上手改

```sh
trial=$(mktemp -d /var/tmp/amoeba-reader.XXXXXXXX)
cp examples/retry/cases/orders.al "$trial/orders.al"
input=("$trial/orders.al" --entry 本月订单 --external 客户端.查询 --timeout-field 超时)
observe() { python3 -B -m amoeba_cli simulate "${input[@]}" --scenario examples/retry/timeout-success.json; }
observe
printf '请用编辑器打开 %s\n' "$trial/orders.al"
```

先预测哪一行会再调用客户端。只改副本中 `本月订单` 传入的 `3`，不要改循环条件或场景。改为 `0` 后保存，运行 `observe`；改回 `3`，再运行 `observe`。记录三次返回结果、已完成次数、剩余响应和事件位置，以及最难理解的一处。测试表通过不能代替这次手改。

在同一个 Bash 窗口把重试上限设为 `1` 后，试开头的两个问题：

```sh
printf '%s\n' '{"args":[6],"responses":["T","T","S"]}' > "$trial/timeouts.json"
printf '%s\n' '{"args":[6],"responses":["D","S"]}' > "$trial/denied.json"
python3 -B -m amoeba_cli simulate "${input[@]}" --scenario "$trial/timeouts.json"
python3 -B -m amoeba_cli simulate "${input[@]}" --scenario "$trial/denied.json"
```

两次超时之后，第一组留下 `success`。第二组只查一次，留下 `success`。这里数的是模拟调用，不是发包。再用原来的 `observe` 复核 `3 → 0 → 3`，改完记得把副本还原。

## 怎样读调用点

`查询订单(月份=当前月份, 超时最多重试=3)` 的两个值都有名字。即使只有一个参数，也写 `客户端.查询(月份=月份)`。左边是对方要的参数，右边是当前的值。实参可以换序，表达式从左到右各算一次，再按名字绑定。无参数才写 `操作()`。

`--external 客户端.查询` 只声明操作名。工具能告诉你这里写了 `月份`，不能据此认定服务端接受这个键。`check` 列出静态可能的调用；`simulate` 只记录走到的模拟事件，不代表发出了真实请求。

试把副本中两处 `客户端.查询(月份=月份)` 都改成 `客户端.查询(天数=月份)`。六月的两次请求仍可能先超时再成功，但两处键都不符合独立预期 `月份=6`。还原后只把重试处改为 `月份=12`，则只有第二次值不符。`--json` 的 `events` 按书写顺序保留 `keys` 和 `args`，`key_locations` 和 `argument_locations` 指向同一版源码的键和表达式。用 `possible_effects` 查静态调用点；`signature: unchecked` 表示签名未核，`real_observation: not_observed` 表示尚无真实观察。

有独立签名时，用公开 SDK 核对。下例用另一份约定 `查询(月份)` 提供公开键，不从订单程序提取预期。`Effect` 的参数为 `None` 表示未知，空元组表示确定不接收参数。声明不授权执行。

```python
from pathlib import Path
from amoeba_core import analyze, simulate
from amoeba_frontend import parse
from amoeba_sdk import Effect, Environment, Name, Span

month = Name(Span('约定', 3, 5), '月份')
query = Effect('客户端.查询', (month,), Span('约定', 0, 6))
env = Environment('六月', fields=frozenset({'超时'}), effects=(query,))
text = Path('examples/retry/cases/orders.al').read_text()
program, errors = parse(text.replace('月份=月份', '天数=月份'), '副本.al')
assert not errors
info = analyze(program, env)
assert [d.message for d in info.diagnostics if d.code == 'unknown_argument'] == ['天数', '天数']
run = simulate(info, '本月订单', [6], 'TSD')
assert not run.events and run.remaining == ('T', 'S', 'D')
```

上限不随循环变化，递减的是 `剩余次数`。出厂前端只定义普通赋值 `剩余次数 = 剩余次数 - 1`。逻辑与、或、非写作 `∧`、`∨`、`¬`，也可输入 `&&`、`||`、`!`。与、或都从左向右短路。

## 分别生成目标文件

下例接着使用副本。输出路径必须不存在，防止覆盖源码。`generate` 只写文件并报告来源，不执行目标程序。若直接从源码生成 Mermaid，先准备[流程图编写库](../../tests/toolchain/mermaid/README.md#编写流程图)。只生成 Python 或 Lean 可跳过此步。

```sh
export PYTHONPATH="$PYTHONPATH:$PWD/packages/python:$PWD/packages/lean:$PWD/packages/mermaid"
python3 -B -m amoeba_cli generate "${input[@]}" --target python --out "$trial/order.py"
python3 -B -m amoeba_cli generate "${input[@]}" --target lean --out "$trial/Generated.lean"
python3 -B -m amoeba_cli generate "${input[@]}" --target mermaid --out "$trial/order.mmd"
python3 -B -m amoeba_cli generate "${input[@]}" --target mermaid --reachable --out "$trial/reachable.mmd"
```

审阅生成内容后，可以用 `python3 -IBS "$trial/order.py" < examples/retry/timeout-success.json` 独立执行可信样例。`-I` 不是不可信程序的沙箱。Lean 路径只处理当前可验证的转发入口、相同请求和单位递减的单循环；总响应函数不包含 R5 的耗尽或 R6 的负预算。Mermaid 通用图保留循环，可达视图仅裁去由已知实参确定不可达的路径，不保证求出任意分支的可行性。

## 四次调用，十六次发送

把查询提成函数或局部写法后，它还会每轮重做吗？看[同一循环的四种写法](../language/README.md#把每轮要做的事写在调用处)。

[外层](outer.al)只知道每次客户端调用会返回。[展开版](layers.al)在每次调用时重新给客户端三次重试机会。两层用同一个 `重试` 操作，各有自己的剩余次数。只有 `发送` 消费发送端的响应，`统计.调用次数` 单独数业务调用。

```sh
python3 -B -m amoeba_cli simulate examples/retry/outer.al --entry 只看外层 --timeout-field 超时 --scenario examples/retry/timeouts.json
python3 -B -m amoeba_cli simulate examples/retry/layers.al --entry 报表 --timeout-field 超时 --scenario examples/retry/timeouts.json
python3 -B examples/retry/layers.py
```

持续超时时，前者完成四次客户端调用，不能据此给出发送上界。后者完成四次调用、十六次模拟发送，最后的成功响应未被消费。两条命令用了相同输入文件，但响应给的是不同操作。若输入改为先超时再成功，直接给客户端返回值会调用两次；给发送端时，第二次发送可能仍在第一次客户端调用里。

[复算程序](layers.py)在内存里把内层预算从 3 改成 1。外层只依赖 `outer.al` 和返回约定，仍是四次。原发送证据失效，冷算得八次。这里显式分开两个问题的输入，不依赖自动缓存。

假设每次尝试完成、只在超时时重试、没有其他发送者。每层先尝试一次，之后每次再试恰减一；持续超时用尽两个预算，所以最大发送数为 `(业务预算 + 1) × (内层预算 + 1)`。要求最多发送四次且第一次超时后能读到第二次成功，业务预算大于 3 必定不合格。逐项模拟 0 至 3：

| 内层预算 | 可用的业务预算 |
|---|---|
| 0 | 1、2、3 |
| 1 | 0、1 |
| 2 或 3 | 0 |

在发送端给出超时、成功，原业务预算为 3。若只观察到一次客户端调用，内层预算可能是 1、2、3，三行共用业务预算 0。若只知三种配置各减一，且不能重测，内层可能是 0、1、2。此时 0 需要业务层再试，2 却不允许业务层再试，不能只改一个业务预算解决。

## 从日报和月报找到同一份查询

[日报](daily.al)只导入 `查询订单`。它不重试。[月报](monthly.al)给同一个文件取别名 `order_client`，通过 `order_client.查询订单` 调用，超时最多重试三次。这里只共享[查询定义](cases/orders.al)，没有创建或共享客户端实例。

```sh
opts=(--external 客户端.查询 --timeout-field 超时)
python3 -B -m amoeba_cli check examples/retry/monthly.al --entry 月报 "${opts[@]}"
python3 -B -m amoeba_cli simulate examples/retry/daily.al --entry 日报 "${opts[@]}" --scenario examples/retry/timeout-success.json
python3 -B -m amoeba_cli simulate examples/retry/monthly.al --entry 月报 "${opts[@]}" --scenario examples/retry/timeout-success.json
```

`check` 给出调用和实参键对应的定义位置；多文件 `--json` 报告的 `bindings` 分别列出 `reference` 与 `definition`。查两份报表时，两个 `月份` 键都应指向 `cases/orders.al:6:6`。只改日报的预算再查，月报的结果和快照不变。改共享定义后，两份报表都要重新检查。

每条导入独占一行。以下是两种写法，文件路径相对**写下导入的文件**，不是终端所在目录：

```text
from "./a b/order.v1.al" import query_orders
import ./a/b.al as b
```

路径中的点是文件名的一部分；空格用双引号包起来。`b.query_orders` 中的点分隔文件别名和定义名。英文名字建议用 `snake_case`，别名 `b` 和 `B` 不同。文件只提供自己的定义，不把它导入的名字一并公开。同层重名报错，参数或局部变量可遮蔽外层名字。

本轮只读 `./`、`../` 开头的相对文件路径。默认根目录是入口文件所在目录；要读上级目录中的共享文件，用 `--root` 明确指定包含入口与依赖的项目根。只读显式引用的普通文件，不扫描相邻文件，不按包名或绝对路径导入。

### 只查日报还是检查全部？

若同一文件里有日报和月报，`check 报表.al --entry 日报` 默认不会为了检查月报打开它独用的文件。仍须索引所读文件中的声明和片段边界。未选中的顶层函数体不做语法与绑定检查；无法安全划定边界、导入声明本身损坏或入口依赖发生错误时会报告问题。

`--json` 中 `scope` 区分 `entry` 和 `all`，`sources` 列出读取的文件，`checked` 列出检查的顶层定义。`deferred_calls`、`deferred_fields` 如存在，表示目标或字段需要在实际调用、访问时核对。没有展开不等于检查通过。这个范围选项只用于 `check`。

## 先固定版本，稍后再读函数体

`amoeba_session` 随宿主包安装。以下脚本在 Linux 上启动两个独立的 Python 宿主。运行 A 启动后改写间接依赖，启动 B，再让 A 第一次读到那个函数体。用上面的 `PYTHONPATH`，在仓库根目录运行：

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from amoeba_session import capture, start

with TemporaryDirectory(dir='/var/tmp') as tmp:
    root = Path(tmp)
    main, mid, leaf = (root / name for name in ('入口.al', '报表.al', '预算.al'))
    main.write_text('from ./报表.al import 查询预算\n入口(){return 查询预算()}')
    mid.write_text('from ./预算.al import 上限\n查询预算(){return 上限()}')
    leaf.write_text('上限(){return 3}')
    with start(capture(main)) as a:
        leaf.write_text('上限(){return 0}')
        with start(capture(main)) as b:
            old = a.inquire('入口', args=())
            new = b.inquire('入口', args=())
            assert a.pid != b.pid and old.version != new.version
            assert (old.simulation.result, new.simulation.result) == (3, 0)
```

`capture` 读取入口和所有显式导入的文件内容，索引声明，不求值。可用 `late=(路径,)` 选入晚加载源码，`language_files` 和 `artifacts` 分别选入语言资料和生成物。附加资料只固定字节，用 `a.read(路径)` 读取，不会当作 Python 模块执行。默认根为入口所在目录，额外相对路径从根算起。未选入的文件不能回到工作区补读。普通 `check` 的入口检查不因此多读文件。

`start` 仅启动隔离的受控模拟宿主，不执行被检查的业务。启动前和子进程分别核对 Python、Lark 版本和当前使用的 Amoeba 模块指纹，版本不匹配则拒绝启动。每次传 `args` 是一次新模拟。进程隔离不能替代对工具本身的信任，也不保证在多文件同时写入时取得文件系统原子快照。

### 已经超时一次，应该继续旧版还是另开新版？

下面只改临时副本。`begin` 允许在缺输入时暂停；`inquire` 仍是一次不等待的批处理。`reply` 校验目标运行、恢复点、类型和提供者，只给正在等的调用一次答案。

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from amoeba_session import capture, start

with TemporaryDirectory(dir='/var/tmp') as tmp:
    source = Path(tmp) / '订单.al'
    text = Path('examples/retry/cases/orders.al').read_text()
    source.write_text(text)
    snapshot = capture(source, externals=('客户端.查询',), timeout_field='超时')
    with start(snapshot) as a:
        point = a.begin('本月订单', args=(6,), responses='T')
        assert point.request.number == 2
        assert dict(point.request.locals)['剩余次数'] == 2
        source.write_text(text.replace('超时最多重试=3', '超时最多重试=0'))
        notice = a.recheck()
        assert notice.changes[source] == 'modified'
        candidate = a.load('本月订单', notice)
        with start(candidate) as b:
            fresh = b.inquire('本月订单', args=(6,), responses='TS')
        old = a.reply(point, 'S', origin='读者')
        assert old.simulation.result == 'S' and old.supplements[0].number == 2
        assert fresh.simulation.result == 'T' and fresh.simulation.remaining == ('S',)
```

用 `with a.watch(print):` 包住需要提示的操作，宿主会在父进程定期复查。保存只发提示；`a.recheck()` 不依赖文件通知。`notice.checked` 列出复查范围，`notice.limit` 说明未检查项。它不扫描目录，链接改指时不自动读新目标。

`a.load` 手动检查另一个版本，不执行入口，也不取走 A 的输入。旧提示不再匹配时先复查。若候选引入新的依赖、链接改指或载入期间又被修改，捕获 `amoeba_session.ConfirmationRequired`，查看其 `files`、`version` 后再决定是否传 `confirm=已确认的版本` 重试。载入失败时旧恢复点仍可用。

`point.sequence` 是同一宿主内的暂停序号；`point.request.number` 才是第几次外部请求。整段函数体为 `omit` 时，可在直接数值、布尔或标量上下文补一次值，不改变定义，也不消耗外部响应。`a.leave(point)` 放弃本次等待，保留未决报告；结束后的再次计算不是续跑。补值来源在 `supplements` 中。

## 在仓库外离线复核

`amoeba-cli` 是默认组合。安装它会带上内核、出厂前端和 `amoeba-tools`。`amoeba` 命令只由 `amoeba-tools` 提供。单独安装工具和 SDK 时，`amoeba --help` 可用；要求出厂读入但没装默认组合时会提示缺件，不猜选其他前端。可以用 `TARGET=tools sh tests/isolated.sh` 单独检查这个边界。

**从旧的本地 0.1.0 wheel 迁移。** 首选新建虚拟环境，保留旧环境用于回退。两个构建的版本号相同，普通升级可能跳过替换。若决定原地替换，先备好独立的新、旧 wheel 目录。旧版 `amoeba-cli` 的安装清单包含 `amoeba`，pip 卸旧包时可能删除刚由 `amoeba-tools` 写入的命令。因此，在选定的虚拟环境内按顺序执行这两步，不能只看第一步的成功提示：

```sh
python -m pip install --no-index --find-links "$new" --force-reinstall "$LARK_WHEEL" amoeba-cli
python -m pip install --no-index --find-links "$new" --force-reinstall --no-deps amoeba-tools
python -m pip check
amoeba --help
```

用 [迁移测试](../../tests/toolchain/upgrade.sh) 单独演练：先缓存 `pip==26.3.1` 供 `uvx` 离线使用，然后在仓库根运行 `sh tests/toolchain/upgrade.sh "$old" "$new"`。脚本只操作新建的临时虚拟环境。它用旧包安装、按上述步骤替换，再先移除新入口的所有者、重装旧组合。每次核对命令的唯一归属和一次超时后成功的两次查询。这里不假定已有公开发行。

准备 CPython 3.14.11、setuptools 84.2.1、wheel 0.48.0、uv 和已安装的 `leanprover/lean4:v4.36.0`。浏览器与前端依赖分别看 [Mermaid 环境](../../tests/toolchain/mermaid/README.md)和下列准备命令。准备一次后保留 `deps`，检查时不下载依赖。

```sh
deps=$(mktemp -d /var/tmp/amoeba-deps.XXXXXXXX)
uvx --from pip pip download --no-deps --only-binary=:all: -d "$deps" 'lark==1.3.1'
uvx --from pip pip download --only-binary=:all: --require-hashes -d "$deps" -r tests/toolchain/mermaid/requirements.txt
uvx --from pip pip download --only-binary=:all: --require-hashes -d "$deps" -r tests/toolchain/dialects/requirements.txt
mkdir "$deps/mermaid"
sh tests/toolchain/mermaid/run.sh prepare "$deps/mermaid"
export LARK_WHEEL="$deps/lark-1.3.1-py3-none-any.whl"
sh tests/isolated.sh "$deps/mermaid"
```

Mermaid 和联合环境从 `LARK_WHEEL` 所在目录读取另外两个制图依赖。联合检查还需 C17 编译器、Neovim（实测 0.13）与同目录的五个 LSP 依赖，也可用 `LSP_WHEELS` 另指其目录。独立编辑器环境和联合检查中的分段读法示例使用可选的 LSP 依赖。只试一条路径时用 `TARGET=python sh tests/isolated.sh`、`TARGET=lean sh tests/isolated.sh` 或 `TARGET=mermaid sh tests/isolated.sh "$deps/mermaid"`。`TARGET=core sh tests/isolated.sh` 不需要 Lark 或目标工具。每次打印仓库外的证据目录，包含构建日志、wheel 校验值、各环境独立结果和生成文件。使用 `joint.log` 核对联合反例。[完整清点](../../self/README.md#先核对这一版有哪些正式模块)在 `inventory.json`；它还包括可选方言、独立脚本和生成的启动器，分母不止八个基础 wheel。`UNMODELED` 表示仍缺自身模型，并非逐模块行为已经覆盖。

## 复查种子读入器的选择

首轮采用 CPython 3.14.11 和 Lark 1.3.1 的 LALR 交互读入。只在前端使用 Lark；内核和各目标独立打包。用 UTF-8 JSON 传场景，`responses` 是有序数组，`budget` 是调用处实参的预期而非运行时覆盖。用标准库 `unittest` 检验独立预期，不要求目标包安装测试框架。

分段试验：读入单个 `名字() 块`，块内允许嵌套的 `名字 块`，忽略空白和 `//` 行注释。以下输入用 LF 换行：

```text
首段() { // }
   内层 { }
}
后段() { § }
```

逐个喂入词元，完整定义首次接受文件结束标记时收束，不向后取词。第一段的右开结束位置为 23（从零计 Unicode 码点），下一字符是换行。只在请求读第二段时，旧文法才拒绝尚未定义的 `§`，在全文偏移 31、第 4 行第 8 列。若改成整文件预分词，第二段的错误会阻止使用完整的第一段。该结果只验证片段边界，不表示已经实现可扩展语法。
