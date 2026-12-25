# 装配、共享与冻结

先看 [module_wiring.al](module_wiring.al) 的 `装配()`：`日报` 和 `月报` 收到同一份 `实时订单`。构造时不查订单，调用 `生成` 才查。`查询` 和 `生成` 都是具名操作，返回记录时保留它们引用的状态，不执行操作。

在仓库根目录使用 CPython 3.14 和 Lark 1.3.1：

```sh
export PYTHONPATH="$PWD/packages/sdk:$PWD/packages/frontend:$PWD/packages/core:$PWD/packages/tools:$PWD/packages/cli"
python3 -B -m amoeba_cli simulate examples/reports/module_wiring.al --entry 月报换源 --external 查订单 --scenario examples/reports/four_successes.json
```

换用入口 `只装配`、`共享查询`、`同源独立`，观察请求中的源编号、月份和客户端计数。`1` 表示实时源，`2` 表示历史源。两个客户端可以使用同一个源但各自计数。`月报换源` 只替换月报，实时客户端仍接着原来的次数往下数。这里模拟的是状态与调用，不能推断连接池是否共享。

## 两个名字，几份状态？

[验证](shared_binding.al) 同时按名、按文件别名导入[配置](config.al)中的 `次数`。先用普通赋值保存原来的指向，再把配置里的次数改成 1。

```sh
python3 -B -m amoeba_cli check examples/reports/shared_binding.al --entry 验证 --json
python3 -B -m amoeba_cli simulate examples/reports/shared_binding.al --entry 验证 --scenario examples/reports/empty.json
```

结果应为 `[0, 1, 1]`。`先前` 仍指向 0，后两个读数都来自第 6 行的写入。把第 6 行改成 `次数 = 1`，结果应不变。若初值是记录，普通赋值仍共享记录；通过任一旧引用改字段，其他旧引用也看得见。只有 `clone` 才建立独立副本。

`check` 的 `variables[].uses` 列出静态引用，默认只读入口需要的定义。`simulate --json` 的 `accesses` 按发生顺序给出位置、定义及写入来源，和外部调用 `events` 分开。检查、固定快照、排印都不执行初始化。模拟从入口文件开始，按源码顺序处理每一条显式导入和顶层初值。即使没有用到导入的名字，该文件的初始化也可能消费响应。另一条路径到达同一文件时不会重置它；新情境从头算。

仅互引声明不报错。实际读取未就绪的初值才会停在 `uninitialized_variable`，不提供默认值。诊断中的 `文件:偏移` 从 0 开始按 Unicode 码点计数。若另有一条静态路径能回到当前初值，标为可能的依赖环，不会为了确认它而执行后续初始化。这里是顺序模拟，不涉及跨进程同步。目前 Python、Lean、Mermaid 目标都拒绝文件变量，不能省去初始化后再生成。

## 字符串与排印

出厂字符串用 `"` 定界，内部用 `""` 写一个双引号。反斜杠是普通字符。`" "" "` 的内容是空格、双引号、空格；`"\n"` 的内容是反斜杠和字母 n。`"A""B"` 读作 `A"B`，不是两个相邻字符串。带引号的导入路径同样使用双写。读入器保留位置和解码后的 `StringLiteral.value`；目前不对它求值或生成目标程序，语义检查报告 `unsupported_string`。

只在已确认的出厂方言副本上试验。以下命令不读取导入目标，也不执行程序：

```sh
work=$(mktemp -d /var/tmp/amoeba-layout.XXXXXXXX)
cat > "$work/交付.al" <<'AL'
免收(单: 配送单 || 自取单): 布尔 { return 单.会员 || 单.金额 >= 100 }
说明() {
    return "A""B // && || >= \n"
}
AL
python3 -B -m amoeba_cli --format "$work/交付.al"
python3 -B -m amoeba_cli --format "$work" --json
```

第一行的两个 `||` 分别成为 `∪` 和 `∨`，比较变为 `≥`。第三行以一个真实 Tab 起头，引号内的符号与空格不变。第二次应为 `unchanged`。目录递归只处理 `.al`，跳过链接，不识别的文件保留并报告，其他文件可成功写回。按文件替换，不是目录事务；操作期间不要并发编辑。混合方言目录逐文件点名。

**换一条排印规则。** `amoeba_sdk.format_source` 只返回文本，供编辑器或其他宿主采用。前端用 `LayoutToken` 给出结构层次、受保护原文、可换运算符及其语法角色；SDK 核对范围、重读结构、顺序和二次排印。下面只保留布尔或的键盘写法，类型并集照常排印：

```python
from amoeba_frontend import SPELLINGS, read_layout
from amoeba_sdk import format_source

text = '判断(x: A || B){return x.启用 || false}'
print(format_source(text, 'demo.al', read_layout, {**SPELLINGS, 'or': '||'}))
```

## 先检查结构，汇总算法以后再填

[unfinished.al](unfinished.al) 的 `日报` 只在需要汇总时调用 `汇总()`，后者用独立语句 `omit` 省略实现。名字位置的 `omit`（例如 `月报(omit)` 的形参）仍是普通标识符。旧源码的 `sorry` 仍可读，诊断按原文显示。

```sh
report=(examples/reports/unfinished.al --entry 日报)
python3 -B -m amoeba_cli check "${report[@]}"
python3 -B -m amoeba_cli check "${report[@]}" --scope all
python3 -B -m amoeba_cli simulate "${report[@]}" --scenario examples/reports/skip_summary.json
python3 -B -m amoeba_cli simulate "${report[@]}" --scenario examples/reports/need_summary.json
```

默认只检查 `日报` 和 `汇总`，`--scope all` 还检查 `月报`。两次结构检查都退出 0，同时指出 `汇总` 未完成。`--json` 报告中的 `status` 为 `incomplete`，`holes` 提供位置。把调用写成 `汇棕()` 则报未定义的调用，不能当作留空。

传 `false` 时返回 0，来自 `日报` 自己的 `return 0`。传 `true` 才会停在 `omit`，退出 1，`status` 为 `pending`，没有最终值。`omit` 不取走任何模拟响应，也不说明函数是否有副作用。批处理不会等候输入，也没有可以继续的活动栈。补全定义后重新运行。

## 省略实现不会取走模拟响应

[effects.al](effects.al) 声明 `effect 查询订单(月份)`，而 `汇总(订单)` 的函数体只写 `omit`。沿用上面的 `PYTHONPATH`，不必再传 `--external`。

```sh
python3 -B -m amoeba_cli check examples/reports/effects.al --entry 月报
python3 -B -m amoeba_cli simulate examples/reports/effects.al --entry 月报 --scenario examples/reports/june.json
```

`effect` 声明外部操作的公开键，不提供实现，也不授权真实调用。`check` 能指出错键；两处键都写成同一个错误名字也不能通过。`simulate` 先为六月查询取走 `success`，再停在 `汇总`，退出 1，剩 `denied`。在副本中用 `查询订单(月份) { omit }` 替换第一行，会停在查询处，两条响应都还在。

声明可按普通文件名导入。比如 `服务.al` 中写 `effect 查询订单(月份)`，在调用方写 `import ./服务.al as 客户端` 后使用 `客户端.查询订单(月份=6)`。也可以按名导入。当前直接调用外部操作，不把它当作可传递的函数值。签名核对只针对所给声明；要和外部要求对照，另给[独立签名](../retry/README.md#怎样读调用点)。

## 沿调用关系查可能的效应

[递归示例](recursive.al) 中，`查询` 超时后尝试前一个月，走到一月还超时就遇到 `omit`。不用模拟就能查到两个来源：

```sh
python3 -B -m amoeba_cli check examples/reports/recursive.al --entry 日报 --timeout-field 超时
```

- `日报 → 查询 → 记录查询`：可能发生的外部操作。
- `日报 → 查询 → 再试`：`再试` 有 `omit`，其余效应未知。

`check --json` 的 `effect_paths` 从指定入口和已读入的相关初值出发，即使 `--scope all` 也不把无关入口的调用算进来。`possible_effects` 列出检查范围内的外部调用点。默认入口检查的 `effect_scope` 提醒你：两张表都空，也不能排除未展开的初始化会调用外部操作。例如，入口只返回 0，未使用的导入文件却有 `次数 = 取值()`。用 `--scope all` 才能查到这处调用，模拟才会消费响应。

通过 SDK 的 `effect_paths(info, '日报')` 也能得到每个来源的一条路径；每一步保留实际调用点。动态目标和未解析的名字分别标记，拼写错误仍报错。

种子从每个来源反向查调用者，同一来源只访问每个定义一次。环不会让检查无限展开。这些路径不是运行记录，不预测调用次数；找不到外部调用也不能证明终止或没有内部写入。

## 同一个 `omit`，三个问题

[positive.al](positive.al) 中，`f(x)` 返回 `g(x=x) + 1`。沿用上面的 `PYTHONPATH`：

```sh
python3 -B -m amoeba_cli check examples/reports/positive.al --entry f
python3 -B -m amoeba_cli simulate examples/reports/positive.al --entry f --scenario examples/reports/three.json
```

1. **谁调用谁？** 结构检查能定位 `f` 调用 `g` 的位置。`g` 留空，效应未知。
2. **返回值是否为正？** 以下检查只适用于直接转交参数、调用留空定义后加正整数字面量的单条返回语句。假设该定义对所传实参总返回非负整数，按数学整数做加法，则返回值至少为 1。撤回假设就无法推出这个结论。
3. **这次返回几？** 即使有正性结论，模拟也要等 `g(x=3)` 的返回值。批处理退出 1，给出调用位置与空洞位置。标量按形参名列出；可变对象没有调用时快照，列在 `unobserved`，不拿停下时的内容冒充原值。

```python
from pathlib import Path
from amoeba_core import analyze, check_positive, inquire
from amoeba_frontend import parse
from amoeba_sdk import Environment

program, errors = parse(Path('examples/reports/positive.al').read_text(), 'positive.al')
assert not errors
info = analyze(program, Environment('A'))
positive = check_positive(info, 'f', total_nonnegative=info.definition('g'))
assert positive.status == 'conditional' and positive.lower_bound == 1
assert check_positive(info, 'f').status == 'pending'
assert inquire(info, 'f', args=(3,)).simulation.request.arguments == (('x', 3),)
```

[月报装配](monthly_pending.al) 中，`汇总` 也留空。`check` 仍能找到客户端和月报模块的构造位置。先只装配，没有查询；再生成月报，完成一次查询后等待汇总，剩三项响应。

```sh
monthly=(examples/reports/monthly_pending.al --external 查订单)
python3 -B -m amoeba_cli check "${monthly[@]}" --entry 月报
python3 -B -m amoeba_cli simulate "${monthly[@]}" --entry 只装配 --scenario examples/reports/empty.json
python3 -B -m amoeba_cli simulate "${monthly[@]}" --entry 月报 --scenario examples/reports/four_successes.json
```

## 旧证据和新问题分开问

沿用上面的 `PYTHONPATH`，在仓库根目录试两版 `日报`。只在内存中替换 `omit`，不写源文件。

```python
from pathlib import Path
from amoeba_core import analyze, inquire
from amoeba_frontend import parse
from amoeba_sdk import Environment


def bind(source, version):
    program, errors = parse(source, 'unfinished.al')
    if errors:
        raise ValueError(errors)
    return analyze(program, Environment(version))


text = Path('examples/reports/unfinished.al').read_text()
a = bind(text, 'A')
b = bind(text.replace('omit', 'return 17'), 'B')
assert inquire(a, '日报').status == 'not_computed'
skip = inquire(a, '日报', args=(False,))
need = inquire(a, '日报', args=(True,))
assert skip.simulation.result == 0
assert need.status == 'pending' and need.location == a.holes[0].span
assert skip.against(need).status == 'stale'  # 同一版，不同实参
assert need.against(b).status == 'stale'     # 同一问题，定义已变
assert need.status == 'pending'             # 原记录未被覆盖
assert inquire(b, '日报', args=(True,)).simulation.result == 17
```

不传 `args` 只看问题能否开始。零参数入口传 `args=()` 才运行。`known` 只表示本次模拟有结果；`missing` 指缺少模拟响应，`pending` 指遇到留空或计算限额，`error` 指已发现错误。读 `question`、`version`、`location`、`assumptions`、`basis`、`gap`、`next_step` 了解依据和下一步。`dependencies` 保留本次传给 `analyze` 的程序、绑定和环境。版本由调用者提供，应随源码和语言环境更新。

`against` 不运行程序。传入新版分析时沿用原问题；传入另一份查询时也比较入口、实参、响应和假设。当前保守比较整个传入的程序切片，不读磁盘、不替用户检查外部服务。`stale` 只说明不能沿用原证据。

## 从发送次数能否推出不重复扣款？

```sh
python3 -B examples/reports/evidence.py
```

[付款](payment.al) 的一次模拟先超时、再成功。对同一订单、同一条正常返回的轨迹，已首次发送且最多发送四次，合起来就是 `1 ≤ 发送次数 ≤ 4`。这是对本场景的检查，不是对全部输入的证明。

[分析程序](evidence.py) 把响应和入账之间的约定列为假设：成功扣一次，拒绝不扣，超时可能扣零次或一次。两次发送既可能只扣一次，也可能扣两次。要区分这两种解释，还缺超时请求的入账事件或去重契约。只收到一次成功时，按同一假设才可推出至多扣一次。样例没有访问真实账本。

## 指定共享还是复制

用 SDK 把作者的选择和协议的硬要求附在程序上。不指定时不额外限制目标。下例先让两个名字指向同一个记录，再改成深复制；通过另一个名字写 120，读原记录分别得到 120 和 99。

```python
from dataclasses import replace
from amoeba_core import analyze, simulate
from amoeba_frontend import parse
from amoeba_sdk import Environment, Requirement, Span, Unsupported

for binding, mode, wanted in [('乙=甲', 'shared', 120), ('clone 乙=甲', 'deep_copy', 99)]:
    source = '入口(){甲={金额=99} ' + binding + ' 乙.金额=120 return 甲.金额}'
    program, errors = parse(source, 'buffer.al')
    assert not errors
    fn, = program.functions
    choice = Requirement(fn.body[1].span, 'binding', mode)
    algorithm = Requirement(fn.span, 'algorithm', 'as_written')
    layout = Requirement(Span('wire', 0, 4), 'alignment', '8', 'protocol')
    program = replace(program, requirements=(choice, algorithm, layout))
    info = analyze(program, Environment('A'))
    try:
        simulate(info, '入口', [], [])
    except Unsupported as error:
        assert error.span == layout.span
    else:
        raise AssertionError('不能用模拟替代布局检查')
    run = simulate(info, '入口', [], [], model_only=True)
    assert run.result == wanted and run.unchecked == (layout,)
```

当前模拟器能按选定入口的原算法解释，能核对入口中直接的名字共享或 `clone`，要求位置唯一。它不证明目标平台上的指针宽度、所有权、字节序和对齐。要求与代码不符时不会帮你改写代码。Python、Lean 和 Mermaid 生成器目前都不承诺保留这些额外要求。默认抛出带来源的 `Unsupported`；显式传 `model_only=True` 只放宽本次表示要求，`unchecked` 保留未核项和来源，不会让不支持的语法变得可译。

`check_positive` 也不能检查内存布局。程序带有它不支持的表示要求时，默认报告 `unsupported_requirement` 和来源，不给数值下界。仅查数值模型时显式传 `model_only=True`，结果的 `unchecked` 仍列出未核要求。

## 类里的 `this`

[计数器](counter.al) 用 `class 计数器(初值)` 声明构造参数，用 `次数 = 初值` 初始化每个实例自己的字段。方法里写 `this.次数`，调用处只写 `计数.增加(数量=2)`，不传 `this`。

```sh
python3 -B -m amoeba_cli simulate examples/reports/counter.al --entry 入口 --scenario examples/reports/empty.json
```

入口先把次数设为 10，再增加 2，返回 12。把 `计数.增加` 保存给另一个名字，后来改换 `计数` 的指向，已取出的方法仍作用于原实例。冻结实例后，方法也不能改它的字段。深拷贝整个实例时，副本的方法指向副本。普通报表模块不要求改成类。

## 私有名字和交还的操作

[计数器](private_counter.al) 的 `private 初值`、`private 下一次` 和 `private 自测` 只供定义文件使用。类里的 `private 次数` 和 `private 增加` 只供该类内部按名访问。同一文件中不属于这个类的函数也不能直接访问这些成员。其余定义默认公开，但仍须显式导入。只写 `private`，不另写 `public`。

在[调用方](visibility.al)，`取操作()` 明确交还 `this.增加`。调用者拿到的是绑定到原实例的操作，不是对私有成员名的访问权。

```sh
python3 -B -m amoeba_cli simulate examples/reports/visibility.al --entry 交还 --scenario examples/reports/empty.json
python3 -B -m amoeba_cli simulate examples/reports/visibility.al --entry 越界 --scenario examples/reports/empty.json
python3 -B -m amoeba_cli simulate examples/reports/private_counter.al --entry 自测 --scenario examples/reports/empty.json
```

依次得到 `[1, 1, 2, 2]`、`private_member` 和 `1`。跨文件按名或用文件别名引用私有定义会在绑定时报 `private_name`；只有运行时才能确定实例的访问，`check` 不承诺放行。普通函数不交还未显式返回的局部名。`readonly` 和 `clone` 对交还的操作仍然有效。可见性不保密源码，也不授权模拟或真实执行。

## 只读的是对象

打开 [readonly.al](readonly.al)。名字和形参持有对象的指针。`乙 = 甲` 后，给 `乙` 重新赋值只改变乙的指向；写 `乙.金额` 则会修改两者共同指向的记录。

```text
readonly a = { 订单={ 金额=99 } }
clone b = a
b.订单.金额 = 120
```

`readonly a = 表达式` 先对右侧求值一次，再绑定并冻结。也可以先构造和修改，随后单独写 `readonly a`。从这一刻起，旧别名也不能写入这个对象及其可达的子对象，包括方法捕获的状态。`clone b = a` 深拷贝对象图，副本可以写；原图内的共享关系在副本内保留。没有浅拷贝或解冻操作。

```sh
python3 -B -m amoeba_cli simulate examples/reports/readonly.al --entry 修改副本 --scenario examples/reports/empty.json
```

将入口换为 `冻结已有对象` 会在通过旧别名写入时失败。换为 `保留上限` 可观察上限与剩余次数分开。循环引用可冻结和复制；要输出 JSON，请选取有限的观察结果，不要直接返回循环本身。

这些例子走内核模拟器，不执行真实请求。当前 Python、Lean 和 Mermaid 目标仍限各自已支持的子集，不将对象装配和冻结当作已验证的目标行为。
