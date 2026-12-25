# 同一句 `3 ⊕ 1`，为什么先得 4，再得 2？

先读 [reader.al](reader.al)。`入口` 写在 `合计` 之前。三处同样的 `a ⊕ b` 都用 `a=3, b=1`，先猜 `对照()` 会返回什么。

在仓库根用已安装的本版 CLI，或设置下面的源码路径，使用 Python 3.14、Lark 1.3.1：

```sh
export PYTHONPATH="$PWD/packages/sdk:$PWD/packages/frontend:$PWD/packages/core:$PWD/packages/tools:$PWD/packages/cli"
python3 -B -m amoeba_cli read examples/language/reader.al
python3 -B -m amoeba_cli read examples/language/reader.al --json
```

`read` 默认只读这个文件。它计算显式选中的读法，不执行文件初值或业务入口；加 `--root` 才读取显式导入。退出 0 表示读完，不代表绑定和行为正确。`steps` 按先后列出读法、版本、启用头 `scopes` 和规则定义 `definitions`。位置按 Unicode 码点从零计，终点不含在内。

- 外层的启用头由出厂读法读完，`{` 之后 `⊕` 才表示 `+`。`合计` 用冒号和缩进分组，内部还有一个 `if`。
- 第二个启用头仍由外层读法读取。从这里起，`差` 中的 `⊕` 表示 `-`。两次都叫 `数学`，读表和版本不同。
- 内层 `}` 后，`再算` 恢复外层的加法。最外层 `}` 后，`对照` 恢复出厂读法。它仍能调用块内定义的普通函数。试在副本末尾加 `外面(){return 3 ⊕ 1}`，应在最后的 `⊕` 处报错。

## 把读到的程序交给已有工具

`read_module` 返回原文、语法对象、每段环境、诊断和合并后的程序。先确认已读完，再交给内核绑定。只有最后的 `simulate` 才模拟 `对照`：

```sh
python3 -B - <<'PY'
from pathlib import Path
from amoeba_core import analyze, simulate
from amoeba_language import read_module
from amoeba_sdk import Environment

path = Path('examples/language/reader.al')
read = read_module(path.read_bytes().decode(), str(path))
if read.diagnostics or read.pending:
    raise SystemExit(read.diagnostics)
info = analyze(read.program, Environment(read.version))
if info.diagnostics:
    raise SystemExit(info.diagnostics)
run = simulate(info, '对照', (), ())
assert not (run.error or run.pending or run.events)
print(run.result)  # [4, 2, 4]
PY
```

`入口` 可以前向引用 `合计`，因为两处等读完后一起绑定。但如果把 `数学` 的定义移到首次启用之后，工具在该启用头处就缺少读法，不能等读完后补救。

## 不知道该用哪套读法时

[delayed.al](delayed.al) 把 `原写法` 留给编译阶段的输入 `选择`。第一条命令应退出 1，给出 `missing_syntax_input` 和 `pending` 的未读范围。第二条明确提供[输入](inputs.json)，从原文重新读入：

```sh
python3 -B -m amoeba_cli read examples/language/delayed.al --json
python3 -B -m amoeba_cli read examples/language/delayed.al --inputs examples/language/inputs.json --json
```

把输入副本中的 `+` 改为 `-`，`结果()` 应由 4 变成 2。去掉 `--inputs` 仍应停下，不沿用刚才的 `-`。用[两份例子的断言](../../tests/integration/test_language_examples.py)核对撤销与旧依据失效：

```sh
python3 -B -m unittest discover -s tests/integration -p test_language_examples.py
```

## 两个库都解释 `⊕`，听谁的？

沿用上面的环境，在仓库根读 [rules.al](rules.al)。先看 `syntax` 头。逗号表示把两份规则放到同一个作用域里。和前例另选一套完整读法不同，此时必须决定同一个符号指什么。

```sh
python3 -B -m amoeba_cli read examples/language/rules.al --root examples/language
python3 -B - <<'PY'
from pathlib import Path
from amoeba_cli import read_project
from amoeba_core import analyze, simulate
from amoeba_sdk import Environment

path = Path('examples/language/rules.al')
r = read_project(path, path.parent)
if r.diagnostics or r.pending:
    raise SystemExit(r.diagnostics)
info = analyze(r.program, Environment(r.version))
if info.diagnostics:
    raise SystemExit(info.diagnostics)
run = simulate(info, '对照', (), 'TS')
assert not (run.error or run.pending or run.events) and run.remaining == ('T', 'S')
print(run.result)  # [4, 2, 4, 0, 1, 0]
PY
```

[加法](arithmetic.al)在别名上写 `开放=true`，[差值](extension.al)在同一个符号上写 `覆盖=true`。只有同时满足两条，`改算` 才能把加法换成减法。退出后，`复算` 仍算加法。普通函数无需声明这两个字段。要替换计费函数，先查[调用点读的是哪个绑定](../../tests/integration/test_language_project.py)，本地重绑不会修改另一个文件里的名字。

在三个文件的副本上独立试改，每次都从原件重来：

| 改哪里 | 应看到什么 |
|---|---|
| 只移除加法的 `开放=true` | `closed_rule`，没有覆盖许可 |
| 只移除差值的 `覆盖=true` | `ambiguous_syntax`，列出两个文件。再交换两行导入，仍在同一处停下，保留 `改算` 和后文 |
| 组合头只留 `实验.差值(...)` | `unknown_override`，找不到该组内被替换的原规则 |
| 把 `language 实验.反向()` 的 `language` 改成 `syntax` | `sealed_rule`，普通读法不能替换 `if` |

`反向` 返回 `条件=[true,false]`。两项分别回答：原条件为假、为真时，要不要执行 `if` 的主体？原条件仍只求一次，必须是布尔值。`原判`、`改判`、`复判` 都写 `if false`，只有中间一处进入主体。`language` 明确选择这套语义，`syntax` 只换读法，不能顺带撤销外层的语义。这个例子不改变 `while` 或验证器。

`--root` 允许从交接前的按名导入或文件别名选择规则函数。入口按段读，导入文件用出厂写法。读法计算只取所选函数的纯依赖；读完入口后才合入普通导入声明及初值表达式。读到声明不等于运行初值。

例如，先写 `from ./库.al import h`，再让读法函数执行 `h=true`。如果库中 `h` 是函数，这次赋值建立局部名字，不需要计算那个函数。如果 `h` 是文件变量，这次赋值将写入库，不能拿它来计算读法。如果导入在启用头之后，读法函数在交接时还看不见它；等全文件读完后，普通业务调用另行绑定。换库后从原文重读，按新版本重新绑定；[集成测试](../../tests/integration/test_language_project.py)还会对照旧查询、缓存和独立验证器能否拒绝错版证书。

## 把每轮要做的事写在调用处

[原循环](../retry/cases/orders.al)自己查询和重试。[具名版](operation.al)把一次查询提成 `查询本月订单()`。传入 `操作=查询本月订单`，每次 `操作()` 才会查询。给名字加上 `()`，就变成先查询一次，把响应当操作传进去。

[块版](retry.al)导入同一个 `超时重试` 函数。它让读者直接看见哪些步骤每轮重做：

```text
订单 = 超时重试(最多重试=读取预算()) {
	统计.尝试 = 统计.尝试 + 1
	客户端.查询(月份=当前月份)
}
```

为什么这段能读？`重试写法` 返回调用头 `超时重试` 和变换函数 `展开` 的对应关系。`syntax 重试写法()` 只在本段启用它。每遇到一处这样的调用，工具把原实参和末尾块的引用交给 `展开`，**不求预算，不查订单**。`return {最多重试, 操作=块}` 指定普通调用的键和对应引用。试把 `操作` 改成 `别的键`，原函数签名会拒绝它。写死位置编号、复制、漏掉、重用或调换引用也不能通过。

运行下面的例子。`read` 报告原调用、块、变换函数和生成的操作名；加 `--json` 查看 `steps[].expansions`。第二条命令显示普通函数文本，再单独模拟块版，不写文件：

```sh
python3 -B -m amoeba_cli read examples/language/retry.al --root examples/language
python3 -B - <<'PY'
from pathlib import Path
from amoeba_cli import read_project
from amoeba_core import analyze, simulate
from amoeba_frontend import SPELLINGS, read_layout
from amoeba_frontend.blocks import as_functions
from amoeba_sdk import Environment, format_source

path = Path('examples/language/retry.al')
r = read_project(path, path.parent)
if r.diagnostics or r.pending:
    raise SystemExit(r.diagnostics)
print(format_source(as_functions(r), str(path), read_layout, SPELLINGS))
info = analyze(r.program, Environment(r.version, frozenset({'客户端.查询'}), frozenset({'超时'})))
if info.diagnostics:
    raise SystemExit(info.diagnostics)
for stream in ('TS', 'TTTS', 'TTTT'):
    run = simulate(info, '局部', (6, 3), stream)
    print(stream, run.result, [e.args for e in run.events])
PY
```

三次实验的预算都只取一次，`结果` 仍是外层的 `17`。查询次数依次是 2、4、4，月份全为 6，订单结果依次为成功、成功、超时。末个表达式返回给本轮操作，外层还会继续。只给一次超时，缺下一项时看原文中 `客户端.查询` 的位置。

[逐项对照](../../tests/integration/test_retry_block.py)用相同目录里的临时副本读回普通函数文本，检查原循环、具名版、块版与读回版；还按次补入响应，另开会话冷算。比较所有 81 个四项响应串，不能只看末值。连续四次超时时，正确版、复用首次结果、总共只试三次的末值相同，却分别查了 4、1、3 次。

```sh
python3 -B -m unittest discover -s tests/integration -p test_retry_block.py
```

这条派生规则只接受函数体内赋值或 `return` 右侧的具名调用，后接花括号。块里可以有赋值、`readonly` 或 `clone`，最后必须是一个表达式。块内不再启用调用尾块，因此 `x=取() {a=x,b=0}` 先给 `x` 赋值，再返回记录。块里不能用 `return` 跳出外层。`as_functions` 只回写为内存文本；若按出厂写法重读后结构不一致，就拒绝转换。移动文件前另查相对导入。撤销规则时，先换回函数写法；只删交接头而保留块会报错。

## 两处 `2 ^ 3` 为什么不同？

[operators.al](operators.al) 先用普通函数定义按位异或和自然数乘方。`初始` 和 `后来` 给同一个新符号 `^` 指定不同的函数。`原写法="+"` 在这里决定分组，`运算=异或` 才决定调用谁。例子沿用 `+` 的优先级和左结合，不假定所有方言的 `^` 都这样分组。

```sh
python3 -B -m amoeba_cli read examples/language/operators.al
python3 -B - <<'PY'
from pathlib import Path
from amoeba_core import analyze, simulate
from amoeba_language import read_module
from amoeba_sdk import Environment

path = Path('examples/language/operators.al')
original = path.read_text(encoding='utf-8')
for text in (original, original.replace('运算=异或', '运算=乘方'), original):
    r = read_module(text, str(path))
    if r.diagnostics or r.pending:
        raise SystemExit(r.diagnostics)
    info = analyze(r.program, Environment(r.version))
    if info.diagnostics:
        raise SystemExit(info.diagnostics)
    print(r.version[:12], simulate(info, '对照', (), ()).result)
PY
```

结果依次为 `[1, 8]`、`[8, 8]`、`[1, 8]`。最后一步撤销，版本也回到起点。没有给内核增加这两种运算。这里只把新符号展开成已选函数的具名调用。两个操作数分别交给第一、第二形参。使用处恰好有同名参数也不能劫持调用；来自另一个文件的函数还须在启用前显式按名导入。

`异或` 要在启用前可见，但它在运行时才调用的 `折半` 可以移到文件末尾。删除 `折半` 后，工具仍能读懂 `^`，普通绑定会报告缺少 `折半`。如果是读法函数本身需要调用 `折半` 才能选定规则，就不能等到文件末尾。

在副本只改第一个启用头的 `"^"` 为 `"⊕"`，正文应停在第一个 `^`。再改第一处表达式才能恢复。只删除 `初始` 定义，应停在对应交接头。不要把这些错误当成空结果。

[重开测试](../../tests/integration/test_operator_versions.py)每次从原文重读并重新绑定，再决定模拟查询能否复用。它用新进程复算每版，同时对照独立预期。另一个用例保持主文件和被调函数的位置不变，只改库内实现。原位置仍能找到，不代表原结论还有效。

```sh
python3 -B -m unittest discover -s tests/integration -p test_operator_versions.py
```

## 只换一个运算的写法

用装好本版 `amoeba-cli` 的环境打开 [spelling.al](spelling.al)。先看第 9 行的两个 `||`。左边连接类型，右边判断布尔值。下面的命令不写文件：

```sh
amoeba document examples/language/spelling.al --trusted-dialect amoeba-cli:scoped --at 9:31 --formatted --json
```

`甲` 跳到第 9 行第 5 列。排印后，左边是 `布尔 ∪ 自然数`，右边是 `甲 ⋎ 乙`。`外面` 和 `恢复` 仍用 `∨`，首行注释不变。把 `首选=true` 改成 `首选=false`，工具仍能读 `⋎`，但不再把 `||` 排成 `⋎`。再把 `再判` 移到作用域外，应在它的 `⋎` 报错。撤销后重查。

`首选` 是普通别名记录的布尔字段，省略时不指定首选。工具先按开放与覆盖选定读法，再检查同一运算是否有两个首选。不能用首选拼写改变运算含义，也不能把已有运算改写成用 `运算=` 另行定义的函数。

[共用编辑器配置](../dialects/README.md#在-neovim-比较两份未保存的稿子)也可选 `amoeba-cli:scoped`。它只用当前缓冲区里的规则和启用头，不读外部规则文件或上次会话的输入。查跨文件的规则与来源用 `read --root`。缺排印依据时不返回编辑；有绑定依据的名字仍可查。

## 哪些部分能换？

- [公开 SDK](../../packages/sdk/amoeba_sdk/reading.py) 的 `Language` 分别接收读入器、语法变换和可选排印规则。读入器只读一段，交回带位置的 `Syntax`。变换把普通段交成 `Program`。启用、退出和恢复由 `read_scoped` 处理。[独立读入器测试](../../tests/consumer/test_reading.py)不装出厂前端，用完全不同的两种记法共用一个展开函数。
- [出厂适配](../../packages/frontend/amoeba_frontend/scoped.py)复用 Lark 和原来的表达式、绑定与求值规则。`syntax` 只在文件级 `syntax 名字(键=值) {` 这个位置表示启用。`syntax()` 仍能当普通函数名。每次选择从出厂规则派生，不把上次选择写入全局表。
- [读法函数](../../packages/cli/amoeba_language.py)用交接前可见的普通函数计算规则，隔离于业务初值和外部操作。头部参数可以是自然数、布尔值、单个字符或显式输入名；字符按 Unicode 码点传入，不改变普通字符串的求值规则。返回记录可给出 `缩进`、`别名` 或 `块`，具名环境还可给出 `条件`。一个新符号可指向 `+ - > ≥ ∧ ∨ ¬` 之一，不能直接覆盖已有词法。[规则合并](../../packages/sdk/amoeba_sdk/rules.py)按键检查来源与许可，不按到达顺序选胜者。
- 启用缩进后，行尾冒号可以引入函数、`if`、`while` 和 `for` 块。比较行首空白前缀，不按编辑器显示宽度换算 Tab。实际 Tab 和四个空格不是同一前缀。出厂大括号写法仍可用。注释、字符串和路径中的符号不作替换。

普通 `check`、`simulate`、`generate` 和 `--format` 仍使用出厂读入路径。混合写法请显式选择上述分段读入器，不要把它交给出厂替换表。
