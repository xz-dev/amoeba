# `result?` 退出哪个函数？

打开 [choose.py](choose.py) 或 [choose.c](choose.c)。`choose` 收到两份结果。第一份失败时，立刻交回它；第一份成功时，继续到末句，交回备用结果。两条路都回到 `choose` 的调用者。

在个人 Python 写法里，`result?` 可以代替整个 `if`；在个人 C 写法里写 `result?;`。两者都不是标准语法。**先指定问号的含义**：`same` 在失败时交回原值，`convert` 在失败时交回 `convert(result)`。`plain` 只能读普通写法。三种读法都保留显式分支的本义。

## 只翻译，不执行

在本目录使用已安装本版 `amoeba-sdk`、`amoeba-frontend` 和 Lark 1.3.1 的 Python。以下代码只读示例，打印个人写法，再展开为普通 C：

```sh
python3 -B - <<'PY'
from functools import partial
from pathlib import Path
from amoeba_frontend import parse
from amoeba_sdk.translation import restore, translate
import personal_c as c
import personal_python as py

original = py.read(Path('choose.py').read_bytes().decode(), 'choose.py')
read_c = partial(c.read, factory=parse)
trip = translate(original, 'mine', emit=partial(c.emit, mode='same'),
                 read=partial(read_c, mode='same'))
short = trip.rendered
print(short.text)
site = short.program.functions[0].body[0].span
for span in trip.sources(site):
    print(span, original.text[span.start:span.end])
expanded = translate(short, 'expanded.c', emit=c.emit, read=read_c)
print(expanded.rendered.text)
assert restore(short, trip) == original.text
PY
```

- 查 `result?;` 会同时找到原来的条件和提前返回。`trip.targets(span)` 反查译稿。位置是 Unicode 码点，从零起，右端不含。`trip.versions` 依次列原稿和译稿的版本。
- 只把 `read=partial(read_c, mode='same')` 中的 `same` 改成 `convert`。重读会发现多了一次调用，抛出 `Unsupported`，不能把这个问号当成原分支。显式指定转换时，可以把转换译成普通调用。
- 在 `choose.py` 的副本里给条件加一层括号。两稿生成相同的个人写法。`restore(short, None)` 无法选定原件；请明确传入要恢复的那次翻译。精确复原来自保留的原文，不是从程序值猜回空格和注释。译稿改过就先对比差异、另作翻译，不能用旧记录覆盖它。

## 在仓库外复查

准备本版 SDK 和出厂前端的 wheel，放在同一目录，另备 Lark 1.3.1 的 wheel。在发行目录根下运行，`dist` 可换成这两个 wheel 所在的目录：

```sh
sh tests/toolchain/dialects/run.sh dist "$LARK_WHEEL"
```

[脚本](../../tests/toolchain/dialects/run.sh)用 `uv` 离线新建两个目录，不读取内核代码。第一个环境只安装 SDK。[独立 Python 读写器](personal_python.py)使用标准库 `ast` 和 `tokenize`。第二个环境另装出厂前端和 Lark。[派生 C 读写器](personal_c.py)适配声明、分号和问号，用宿主传入的公开 `parse` 给函数、花括号、条件和返回分组，再把位置映回 C 原文。两份读写器都不导入内核、CLI 或内置目标后端。

[跨语言对照](test_round_trip.py)会运行随附的固定样例，用 CPython 及 `cc -std=c17` 分别执行普通版本。先预测第一份的数值为 7、备用值为 29 时的结果：

| 第一份 | 问号含义 | 调用者收到 | 转换次数 |
|---|---|---|---:|
| 成功 | 两者 | `ok 29` | 0 |
| 失败 | `same` | `raw 7` | 0 |
| 失败 | `convert` | `mapped 7` | 1 |

两种失败的数值同为 7，只比数值会漏错。对照还检查调用者继续运行、失败标志、错误类别和转换次数。Python 的原值路径另查对象身份。C 的 `Result` 是宿主提供的值结构，交回同一份数据，不承诺对象地址相同。这里的 `convert` 是测试宿主提供的错误转换，不是 Amoeba 的内置操作。

## 不装出厂前端，查询中文名字

准备同版 `amoeba-tools`、`amoeba-core`、`amoeba-sdk` 三个 wheel，放入 `dist`。在仓库根运行：

```sh
sh tests/toolchain/dialects/documents.sh dist
```

[脚本](../../tests/toolchain/dialects/documents.sh)在仓外用[独立方言的包清单](python/pyproject.toml)和 `personal_python.py` 构建示例 wheel，另建环境，只装这四个包。用输出的 `Documents:` 目录代替下面的 `$work`。不需要默认 CLI、出厂前端、Lark 或目标后端。

```sh
"$work/env/bin/amoeba" document 试稿.py --trusted-dialect amoeba-example-python:same --stdin --at 3:5 --json <<'PY'
# 🧭 选谁？
def 选(查询结果, 备用):
    查询结果?
    return 备用
PY
```

`--stdin` 使用整份缓冲区，`试稿.py` 只作来源标识。去掉 `--stdin` 才读文件。`--at` 按从 1 开始的行和 Unicode 码点列定位。这里 `definition` 在第 2 行第 7 列，`start`、`end` 是从零开始的码点范围，右端不含。`completions` 含 `查询结果`。把第三行换回 `结果?`，应在第 3 行第 5 列报错，不跳到旧定义。再改回来，检查版本和位置同时恢复。

`--trusted-dialect` 只用于操作者已审核、装在可信环境的包。冒号后是该发行包在 `amoeba.readers` 组中声明的入口。工具调用选中的读入器，不根据源码、文件名或相邻脚本选择插件。读入器按 `read(text, source)` 返回带版本和位置的 SDK `Document`；无法读入时返回 `Diagnostic` 或抛 `Unsupported`。工具使用内核绑定，按访问处的作用域给出已知名字，未读范围没有补全。`document` 不执行被查程序，不负责隔离宿主代码。

出厂写法选 `--trusted-dialect amoeba-frontend:factory`。派生 C 写法选 `--trusted-dialect amoeba-example-c:same --trusted-base amoeba-frontend:parse`。后者要在启动时明确给出基础解析器，工具才将 `amoeba.parsers` 的解析函数通过 `factory=` 交给 `amoeba.derived` 中的[派生入口](c/pyproject.toml)。不给基础解析器不会自动发现或尝试其他方言。此处只检查当前文档，不沿导入读其他文件。

## 在 Neovim 比较两份未保存的稿子

用 `amoeba document` 加 `--formatted` 可以取得排印后的文本，不会写盘。独立读入器标出符号、受保护原文和隐式块边界，交给出厂方言也用的 `format_source` 改缩进、重读核对；本例每层四个空格。某处没有安全的排印依据时，查看 `format_issue`，仍可核对已有的诊断和名字。

语言服务使用 `amoeba-tools[lsp]`。按[离线复核说明](../retry/README.md#在仓库外离线复核)准备依赖。在仓库根运行以下命令，第二个参数是装有[五个指定 wheel](../../tests/toolchain/dialects/requirements.txt)的目录：

```sh
sh tests/toolchain/dialects/documents.sh dist "$LSP_WHEELS"
# dist 还放有出厂前端时，另在第二个环境验派生 C 和出厂写法：
sh tests/toolchain/dialects/documents.sh dist "$LSP_WHEELS" "$LARK_WHEEL"
```

[Neovim 实验](../../tests/toolchain/dialects/editor.lua)先在独立环境验 Python。给出第三个参数后，再在没有独立 Python 方言的另一套环境用相同的客户端、服务和断言验派生 C 与出厂写法。它打开真实文件，先改声明，再修引用，与同一份缓冲区的 CLI 结果核对。Python 例的形参前还有一个非基本平面字符，不能把编辑器列当作字节索引。实验保留旧版服务器返回的诊断和排印编辑，在缓冲区已修好后才交给[客户端处理器](neovim.lua)。旧回复都应被丢弃；新回复能显示错误、清除错误、调整缩进，第二次无需再改。只有显式保存才改变磁盘。

手动试用时，用上述环境打开一个副本，在 Neovim 里指定配置和可执行文件的实际路径：

```lua
local config = dofile('/path/to/neovim.lua')('/path/to/env/bin/amoeba', 'amoeba-example-python:same')
local id = vim.lsp.start(config)
-- 有修改时，按当前缓冲区版本接收异步排印回复。
vim.lsp.buf.format({bufnr = 0, id = id, async = true})
```

派生 C 例把 `config` 的构造参数换成 `'/path/to/derived/bin/amoeba', 'amoeba-example-c:same', 'amoeba-frontend:parse'`，出厂例用 `'/path/to/derived/bin/amoeba', 'amoeba-frontend:factory'`。先等连接完成再请求排印。服务端只接收打开的本地文档全文，不从磁盘补读旧稿。诊断带文档序号；标准 `TextEdit` 不带序号，因此客户端还要核请求发出时的版本。其他编辑器须检查各自的迟到回复处理。撤销后内容版本可以相同，文档序号仍然不同。

## 问号能交给哪些工具？

在[离线环境](../retry/README.md#在仓库外离线复核)备好本版八个 wheel、Lark、制图依赖、LSP 依赖和浏览器。第四个参数是已准备的 Mermaid 目录。沿用该环境的 `PATH` 和 `CHROME_BIN`：

```sh
sh tests/toolchain/dialects/documents.sh dist "$LSP_WHEELS" "$LARK_WHEEL" "$deps/mermaid"
```

脚本先在不装目标包的环境验编辑器，再加入目标包。`Documents:` 目录中的 `test-python`、`test-c` 和 `test-factory` 分别使用个人 Python、派生 C 和出厂读法。个人 Python 环境仍不装出厂前端、Lark 或 `amoeba-cli`。

[同一份检查程序](../../tests/toolchain/dialects/test_semantics.py)从 `select(...).inspect(text, source)` 取 `view.analysis`，不按方言重写求值规则。检查以下区别：

- **模拟。** 宿主用 SDK 的 `Record` 和 `Call` 增加一个只传两份记录的测试入口，不把 Python 字典直接交给模拟器。交叉改变两份 `failed`。第一份失败时返回 7，否则返回 29；保留所选记录的失败标志。把受检对象改为备用值后始终返回 29。撤销恢复原结果，三版均无请求，余下 `S,D`。
- **图目标。** `program_flow` 交给 `amoeba_mermaid.pages.render_page`。打开 `control.mmd`：取字段可能失败；字段为真时提前返回，为假时走到末句。检查原文位置时，问号可对应多个点。三份图逐字比较后，还要用官方工具分别解析和渲染。
- **直接生成。** 当前三个 `generate` 都拒绝带 `failed` 判断的 `choose`：Python 不支持这种记录字段，Lean 要求预算重试形状，Mermaid 的直接生成器不接受 `if`。不要把 `failed` 声明成超时字段。另用无条件返回形参的子例，执行生成的 Python，核对 `direct.mmd`。这个子例不验证问号。
- **增量。** 每次从本版重新读入和绑定。宿主用 `amoeba_tools.recheck.Rechecks(verify=True)` 按问题、版本化分析和输入复用模拟与生成结果，命中时再冷算核对。此处工具和权限在进程内固定，改变它们须重开或撤销复用。未做增量分词。

## 哪些能译

- 单文件、UTF-8、LF 或 CRLF。支持多个普通函数、至少一个无默认值的普通形参、零到多次按顺序检查形参的 `failed` 字段，最后返回某个形参。示例假定 `failed` 是普通布尔字段，输入不变。C 端使用 `Result`，不含指针、宏或预处理指令。`convert` 保留给外部转换函数。跨语言时名字必须能在双方使用。C 端拒绝与示例宿主或 C17 `<stdio.h>` 冲突的名字，例如全局 `printf` 和形参 `NULL`。换宿主还须另核宏、声明和链接环境。
- 独立的 `#` 或 `//` 行注释放在函数、整个分支或末句前。保留正文、顺序和所指位置。无法定位的注释、行尾注释、破坏 C 行边界的续行和可能改变 Python 解码的编码声明不译。排版可以改变，`emit` 不负责还原原件。
- 只有已绑定的形参可以写成问号。带副作用的求值、检查一个值却返回另一个值、混合两种失败处理却要求全部折成同一种问号，均拒绝。`Unsupported.span` 指出不能保留的位置。
- 只把可信、显式指定的读写器交给 `translate`。SDK 核对重读的有序操作、位置对应和注释，并不证明任意读写器诚实，也不证明两门完整语言等价。执行样例是独立的测试步骤。
