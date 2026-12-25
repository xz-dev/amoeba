# 先核对这一版有哪些正式模块

按[离线复核说明](../examples/retry/README.md#在仓库外离线复核)运行完整的 `sh tests/isolated.sh "$deps/mermaid"`。输出的 `Evidence:` 目录记作 `$build`，其中 `joint.log` 的 `Documents:` 目录记作 `$dialects`。打开 `$build/inventory.json`。也可在**可信工具的仓库根**读同一套构建记录：

```sh
python3 -BS -m self.inventory "$build" "$dialects" --json
```

`--root 路径` 指定被查源码副本，默认是当前目录。不要在不可信项目目录中启动 `-m`。清点器只读副本、清单与压缩包，不运行其中的程序或安装脚本。完整构建是另一步，会运行本项目的构建与测试。用本版 Python、setuptools 和 uv 的真实构建目录，不能只给一个已安装环境。

- `modules` 按路径列候选；`source`、`staged`、`built`、`wheel` 是原件、构建副本、`build/lib` 和轮中成员的 SHA-256。`build_input` 核对 `SOURCES.txt`。路径相同但内容不同也要重查。仓内独立工具比对 `checkout`。`generated:bin/amoeba` 另记生成声明与七种实际安装路径的启动器摘要；绝对解释器路径也会影响摘要。
- `configurations` 分发行包记录版本、依赖、可选项、清单和 wheel 摘要。逐项比较源码声明、构建入口和发行入口。两份个人方言虽在 `examples`，但有实际构建和加载入口，按可选组件计，不加入默认安装。Neovim 处理器、独立检查器、构建脚本和清点工具本身也计入。
- `excluded` 列输入、资源、测试与外部依赖的排除理由。查 `packages`、`self`、`tests`、`examples` 和仓库顶层文件；研究文档、旧原型、规划、个人缓存与纯文字 Skill 不作产品实现。若工具静态导入被当作测试的 Python 模块，或把样例作为发行成员交付，须重新归类。这里只核本项目的静态布局，不从任意动态执行推断所有依赖。
- `status=incomplete` 或无法读取时退出 2，按 `issues` 或报错路径检查缺失、重复、未归类和过期材料。`status=unmodeled` 退出 1：清点一致，**不是自用验收通过**。`version` 固定本次报告，不代表有运行命中或独立预期。[反例测试](../tests/toolchain/inventory/test_sources.py)用临时副本加入未维护的私有文件、只出现在构建树的组件，以及同名错入口。

## 复跑一个已登记的局部模型

只在可信仓库根、用自己刚构建的联合环境和两套可信构建目录运行。以下命令会执行仓库探针；`--out` 必须是不存在的目录。

```sh
"$build/joint/bin/python" -B -m self.collect "$build" "$dialects" \
  --module self/index.py --out "$build/recheck-verdict"
```

用清点中的实现路径选件，不用别名或模块号。改用 `--all --out 新目录` 可重新采集所有已登记的探针。每个探针用新解释器，输出独立的 JSON、错误日志和材料摘要；复跑不替换原目录的记录。修改源码或模型后要重新构建。采集退出 0 只表示选中的局部对照相符。

浏览 `index.md` 或调用 `self.index` 不会触发复跑。`self.index "$build" "$dialects" --coverage` 重新核对原构建记录，结果也见 `$build/coverage.json`。`missing` 未接入，`skipped` 应查未查，`invalid` 记录缺失或失效，`counterexample` 有偏差，`partial` 仅局部相符，`checked` 表示声明范围内的必查行为都有相符的证据，不表示任意路径都已证明。仍有未核项时全量验收退出 1；输入错误退出 2。

## 复查语言规则的组合

用 `--at rules.json` 或在组件图找 `packages/sdk/amoeba_sdk/rules.py`，从流程图看[组合规则](rules.al)。键按字典序映射到 1–3，来源编号区分对象；0 号键、非布尔标志、空白环境分别试错。输入见[手算原题](rules_cases.json)。模型只算选择的身份、顺序和拒绝类别。宿主另查冲突所在的激活位置、排序后的来源，以及不调用规则值或不透明值的 `repr`。不覆盖任意键域、同时有多项非法输入、前端实际激活或规则执行。

`OpenOverride` 和 `OverrideFirst` 交换声明顺序，都选 `3,2`；错保留原定义时变成 `3,1`。`SwitchedMany` 在封闭键显式切换后仍有两个候选，应报歧义。即使把这一例连同登记一起删除，`coverage.json` 的 `uncovered` 仍会指出“切换歧义”。[独立单键表](../tests/toolchain/inventory/test_rule_table.py)另核长度 0–4 的 1364 种组合，不替代模型的 18 个必查情境。

## 从组件或流程查响应游标和缩进读入

`cursor.json` 和 `indent.json` 分别列出每例输入、模型读数、安装件实测、手算预期、实现摘要和命中行。用 `--at indent.json` 反查缩进读入。两例子行都比父行多一个字符，只有 `Normal` 保留了父行的空格和 Tab；只比较长度会误收 `Boundary`。这些记录只核局部行为，摘要不证明作者或独立性。单件记录或模型失效时，目录标出缺口，其他有效记录仍能查看。

`--at self/question.al` 从[同一份问号模型](question.al)反查两个个人方言。`question_python.json` 来自独立安装的 `env`，`question_c.json` 来自有出厂基础读法的 `derived`；联合解释器只运行模型。选 `examples/dialects/personal_python.py` 或 `examples/dialects/personal_c.py` 单独复跑时，另一方不启动。原绑定在首项失败时返回 7；把 `?` 改绑到备用项后，同一输入返回 29。`守卫` 另核两种问号与显式条件双向回写、CRLF 中文注释归属、错配与非法问号拒绝。`convert(7)` 表示失败时观察到一次转换请求，成功返回 29 时不消费响应。原样失败和转换失败即使都携带 7，也不能互换。另见[双守卫跨方言往返](../examples/dialects/test_round_trip.py)，两处提前返回分别映回自己的问号。范围限于固定样本，不涵盖任意词法、宿主冲突和注释组合。单侧记录失效时共享查询仍列出另一侧，退出 1。

`--at self/binding.al` 反查 `amoeba_core/__init__.py` 的 `analyze`。`Reversed` 的乙、甲使用点 `[13,14)`、`[17,18)` 分别指向 `[26,27)`、`[24,25)`。`Wrong` 的丙报错在键上，缺乙报错在调用上。`Shifted` 加 `//😀` 和换行，两处同时后移四个码点。动态调用只核已知接收者和重复键，不凭静态同名函数推断形参。单文件样本限固定签名。跨文件样本分别解析主、库、另三稿，显式给导入目标，不经 CLI。`ThirdAlias` 的导入名指库，调用却经别名指另，两份定义都是 `[0,13)`，不能只比偏移。`IndirectNamed` 的库内调用可达另，主文件不能借库转导入。私有名按名导入时在导入处拒绝，别名调用时在使用处拒绝。未核任意嵌套、所有导入组合和其他分析职责。

`--at project_reader.json` 查 [CLI 项目读法](project_reader.al)。`UnusedBackEdge` 和 `BackEdge` 都只读主、库各一次。前者允许库指回主文件，后者在构造读法时需要该引用，拒绝回读未读完的入口。两个同名候选先报冲突来源，不读甲、乙来猜胜者。`Shadow`、`Private`、`Variable` 各读甲一次，分别允许遮蔽、拒私有名、保留未决后文。仅核单次缩进交接；`amoeba_cli.py` 还有读法之外的行为，模块整体仍为 `partial`。

`--at transform.json` 查[宿主块变换](transform.al)。用[重试写法](../examples/language/retry.al)和[普通实现](../examples/language/operation.al)的副本，先核展开保留的引用，再对展开成功的稿件用固定响应模拟。编译期传递预算引用不等于求预算值。把两个引用排成长 1–3 的 14 种非空序列，只有先预算、后块且各一次能展开。拒绝时不靠试跑业务判断错误。

`选择读法` 只在读到交接头时查看此前定义。`Reselect` 用同一符号得到 4、2、4，成功选择两次，退出内层不重选。`NoInput` 保留第 3 段起的原文，补加或减分别为 4、2。封闭条件只能用 `language` 切换，内层叠加数学写法、逐层退出后得到 0、1、1、0。另核按名与文件别名、私有规则、助手的顺序与歧义、排印首选冲突。结果中最后一项为未决首段（一基，0 表示没有）；不覆盖任意依赖闭包或所有非法配置。

另用[双实参原稿](../tests/integration/test_named_transform.py)对照 `处理(乙=记(数=2),甲=记(数=1)){记(数=3)}`：按形参查到各引用后，展开仍须依书写顺序交付乙、甲、块。成功返回值与本地求值记录分别核为 `[2,1,3]`。按形参顺序交付反而会调换实参，必须拒绝。重复或陌生的键定位到该键，缺键定位到整个调用。

`--at reading.json` 查 SDK [读法栈](reading.al)。每步列出读取该片段之前的读法。`Nested` 中 `⊕` 依次展开为加、减、加，注释里的 `}` 不退出。`Early` 和 `Late` 在启用前或退出后使用它都会报错。`Missing` 和 `Ambiguous` 分别保留第 2、3 个片段起的未读内容；宿主另核原文码点范围，包含交接头之后的换行。只核显式交接过程，不用这份记录证明宿主如何选择规则。

`ReaderMissing`、`ReaderAmbiguous` 由当前读入器在片段内直接报告问题，未决范围从**本片段起点**开始，连前导空白也保留。选择器报错则从**已读交接头之后**开始。另核零进度、异源和越界拒绝、前序声明与合并顺序。`Versions` 固定原文和空作用域，依次比较原版、只换选中版本、只换定义来源、只换初始版本、恢复原版，得到“同、异、异、异、同”。模型只判这些输入是否相同，不复算摘要。17 个情境覆盖这组有限读入行为，不证明任意插件正确。

`--at scoped.json` 查[块操作名分配](scoped.al)。同一函数中，后文的 `__块1`、`__块2` 和 `__块4` 也算占用；`Occupied` 的两个块取 3、5。`Reset` 的前一函数取 1、2，下一函数从 1 重新开始。同一模块另查最多两个组件的交接头、单块键映射、四种条件替换和局部排印。`Always` 与 `Never` 即使返回常量，也必须求原条件一次；省略或重复调用时，返回值相同仍会被次数区分。`Inline` 在同一物理行内开启两层读法及冒号块，下一行从一个 Tab 开始。`Protected` 保留字符串和注释里的加号。原始行片段在[排印样本](../tests/toolchain/inventory/layout_sample.py)。

`--at blocks.json` 查[单块回退](blocks.al)。`Shadow` 的外层值为 11，内层同名参数为 22；恢复的局部函数必须留在内层。`Collision` 中参数占用 `__块1`，新函数使用 `__块2`，原参数仍返回 33。`Escaped` 在读法退出后使用块，拒绝回退。把恢复出的函数搬到外层后，内外值不同的 60 个组合都改答，值相同的 12 个组合看不出错绑。捕获只核一层遮蔽和一个候选名。文本编辑另核同一函数内至多两块：`Ordered` 保留 `乙=2` 在 `甲=1` 前、两处注释和结果双层括号；`Adjacent` 在最后一条赋值与返回之间补空格。无块、伪造映射、重复删除同一段、重读后函数数不符分别拒绝。`Disjoint` 删除 `[14,17)` 与 `[33,36)`，两处回退后局部函数分别返回 1、2；`Overlap` 同样两步，但第二次仍删 `[14,17)`。`Altered` 保留两个函数，只把绑定中第二个返回值改为 9，也须拒绝。模型比较有序半开区间和返回字面量序列，不代替任意程序的结构比较。[独立执行检查](../tests/integration/test_block_recovery.py)用六种实参排列验证具名绑定相同仍须按书写顺序各算一次。

`--at fragment.json` 查出厂前端 `read_fragment` 的函数片段终点。`Plain` 和 `Nested` 分别止于第 13、22 个码点之后。`Unread` 的 `一(){return 1}§` 止于偏移 13；显式再读才在 `[13,14)` 拒绝 `§`。若直接读到文件结尾，前两例仍对，第三例误报 14。`self/fragment.al` 跟踪花括号深度、行注释和双引号状态。`Recover` 在偏移 4 报错，跳过注释与双写引号保护的括号，从 16 再读 `g`。`Unclosed` 的末尾括号仍在未闭合字符串里，不用它恢复。另按[声明样本](../tests/toolchain/inventory/fragment_sample.py)核相对导入、索引和私有函数头、连续及嵌套步骤、位置实参、重复效应键和保留接收者。导入结果码 0/1/2 表示拒绝、按名和文件别名；声明和步骤报告数量，诊断报告类别码，具体范围由宿主独立核对。不是完整语法或所有错误恢复证明。

其他三份对照各自固定原题：游标按 `examples/retry/cases/cases.json` 手列的已消费序列计数；缩进按 `self/indent_cases.json` 的两个原始前缀；判定器按 `self/verdict_cases.json` 的下层读数。索引重新读原题，拒绝用模型或实测替换预期。即使答案不变，改动未消费的响应、替换缩进字符或换成另一组同错读数也不再算同一输入。判定器采集时还检查模型求值是否在当前线程调用了被测函数；这不证明任意跨进程代理的独立性。

`--at indent.json` 还核对同层、退层、中间层、同宽混合前缀、同行显式闭符和空体。`Dedent` 从四空格退回已有的两空格；`Intermediate` 退到三空格，报错范围 `[29,32)`。`Alias` 和 `TypeJoin` 分别在表达式和类型中续读 `⊕`；`Stop` 把它指定为类型并，在表达式 `x=1` 后停于 3。重复别名、非法目标和一元中缀须在配置时拒绝，不能与正常停止混同。局限为一层嵌套、一个后继和选定的运算符组合，另用独立宿主核 48 组续行。

`--at verdict.json` 查判定器本身。它只对照六组手列的下层读数，不启动清点。`Common` 中模型与实现同报 1，手算为 0，三方分类都应为“共同错误”；`Missing` 不提供预期，应为“缺证”。这两行显示“一致”指分类符合预期，不是说下层结果正确。索引另行比较三个分类，不让判定器替自己的输出放行。

完整离线复核后，打开 `$build/index.md`。在组件页找 `simulation.py`，或在流程页找 R1、R5。点页首的模块号进入同一张卡，沿相对链接查看实现、模型、选区、输入和 `cursor.log`。模块号只在这版有效。其余模块的空卡表示仍缺材料。

也可在可信仓库根按路径反查。以下命令只重查材料，不重跑游标：

```sh
"$build/joint/bin/python" -B -m self.index "$build" "$dialects" --at self/response_cursor.al
```

如果漏登模块导致清点失败，在同一命令加 `--diagnose`，将 `--at` 的参数换成未登记的实现路径，或去掉 `--at 路径` 查看全部。它重新扫描当前源码和两套构建，不读取旧索引、模型或游标日志。输出列出问题、归属和可能的入口路径；没有路径时写“入口未知”。诊断输出退出 1，不放行；输入错误退出 2。

从 `cursor.log` 或 `packages/core/amoeba_core/simulation.py` 反查也能看到同一路径：生成的命令 → 工具宿主 → 默认 CLI → 内核包 → 模拟器。它表示可能受影响，不是说每条命令都会模拟。静态导入和宿主可选关系不覆盖任意动态加载、构建和非 Python 调用。流程中的动态调用保留未知；实际执行看日志中的命中，区分安装件和故意改坏的副本。清点或游标材料漂移时，保留旧目录，重新构建一套，不要给旧日志换摘要。

## 读懂模拟器的响应游标

先打开 [response_cursor.al](response_cursor.al)。一次调用只有在取得响应后才计入 `已返回`。序号从 1 开始。没有下一项时，游标不前进，报告缺第几项，不给业务结果。

在仓库根目录，使用 Python 3.14 和 Lark 1.3.1：

```sh
export PYTHONPATH="$PWD/packages/sdk:$PWD/packages/frontend:$PWD/packages/core:$PWD/packages/tools:$PWD/packages/cli"
python3 -B -m amoeba_cli simulate self/response_cursor.al --entry R1 --scenario examples/reports/empty.json
python3 -B -m amoeba_cli simulate self/response_cursor.al --entry R5 --scenario examples/reports/empty.json
```

先按[订单场景](../examples/retry/cases/cases.json)手算，再核对输出：

- `R1`：超时、成功、拒绝。取到第二项就停止，已经返回两次，余下一项拒绝。
- `R5`：只有超时。第二次请求没有响应，只返回过一次。模型给出 `缺第=2`，不应把这次请求算作已返回。

把副本中的 `位置 > 状态.已返回` 改成 `位置 ≥ 状态.已返回`。第二次请求会重复读第一项。`R1` 虽然仍然成功，已返回数却变成 3；`R5` 也误报已返回 2 次。恢复比较符再查。可用[独立断言](../tests/integration/test_cursor_model.py)重做。

模型输入写在两个入口里，模型本身不访问外部服务。终端显示的外部调用数为 0，是运行模型的宿主记录，不是模型算出的 `已返回`。`R5` 返回的是耗尽报告，命令正常结束不表示订单成功。模型用顺序扫描表示取下一项，不模拟实际实现的访问成本。

## 只改写法，游标还会走同样的步数吗？

[个人版](response_cursor_personal.al)用缩进写块。`游标记法` 把 `≻` 解释为严格越过，把 `≽` 解释为到达或越过。只有 `syntax` 头之后的这一段生效。先预测：只读到一项超时，允许再试一次，第二次能读到什么？

用前面的源码路径或已安装的本版 CLI、出厂前端、内核和 SDK，在仓库根执行：

```sh
python3 -B -m amoeba_cli read self/response_cursor_personal.al
python3 -B -m unittest discover -s tests/integration -p test_personal_cursor.py -v
```

第一条只读，显示规则的定义和生效位置。第二条在内存里分别读两稿，用各稿的完整程序绑定并模拟。比较展开时，只去掉个人版新增的读法函数，再核其余操作、实参、次序和作用域结构。`R1`、`R5` 的输入和预算与原稿相同；给模拟器另备的拒绝响应始终未被消费。测试还把同名 Python 模块放在可搜索的位置。删去读法定义时应报 `unknown_syntax`，不找 Python 模块代替它。

[对照](../tests/integration/test_personal_cursor.py)只在副本把条件 `位置 ≻ 状态.已返回` 改成 `位置 ≽ 状态.已返回`。出厂版在对应位置把 `>` 改成 `≥`。`R1` 都多计了一项，`R5` 都误报缺第 3 项。再把 `R5` 的预算单独降到 1：

- 正确稿：第一次超时；重试时耗尽，缺第 2 项。
- 错稿：重试又读到了第一项，`已返回` 变成 2，预算用完。只有一项输入，`总项数-已返回` 变成 `1-2`，报 `underflow`，没有返回值。

这时诊断指向减法，造成差异的改动在 `下一项` 的条件。按诊断范围找出错表达式，沿 `已返回` 回到写入条件；只恢复该符号再验。个人稿是同一模型的另一种写法，不是独立预期，也不替换原有的实现绑定。不需要修改内核或安装目标后端。

## 内核能否经另一个包依赖插件？

在仓库根目录，使用上面配置的工具环境，或安装本版 SDK、内核、前端和 CLI。运行[包图检查](package_graph.py)：

```sh
python3 -B self/package_graph.py
```

读 `rule` 中的要求，再看 `observation`，不要从已有边推导禁令。这里的职责是内核与 SDK。两者都不能直接或经其他包依赖出厂前端、Python、Lean 或 Mermaid 插件。八项检查各自调用工具环境中 `amoeba_core/graph.al` 的 `查依赖`。`analysis` 给出分析入口、文件及版本；`observation.version` 固定这次检查读到的项目文件。分析工具本身要加载前端，不等于内核依赖前端。

- `pass`（退出 0）：在声明的八包范围内未找到禁用路径。原稿中，内核的跨包依赖只到 SDK。构建、运行、可选依赖与 Python 导入分开记录，多个导入位置不合并。
- `violation`（退出 1）：从 `checks` 找 `direct` 或 `indirect`。按 `evidence.路径` 中的 `编号` 查 `observation.graph.edges`，用 `来源` 索引 `observation.graph.sources` 回到文件和字符范围。构建后端本身也算依赖；例如 `build-backend = "amoeba_python:backend"` 会给出构建边，即使 `requires` 没写它。另有缺口也保留已知反例。
- `unknown`（退出 1）：看 `blockers` 和 `observation.gaps`。缺件或从检查根能走到的未解导入会阻止通过。CLI 的动态后端加载不在当前两条检查根的可达范围里。

`observation.ids` 为八个预期包保留编号。编号不证明包已存在；缺失的清单不能消除其他包指向它的已知依赖。TOML 转义可能让解码后的名字无法直接在原文中定位，此时回到声明文件的较大范围核对，不丢弃依赖边。

用[临时副本](../tests/cross_target/test_package_graph.py)验证禁令：在内核加一处 Python 插件导入，再给 SDK 加一处 Lean 插件导入。除了两处直连，内核还会经 SDK 到达 Lean。只查直接导入会漏掉这条路径。

此例只查当前仓库的包布局、显式声明和非测试 Python 静态导入。假定第三方依赖不回流到这些包，不证明任意动态执行的依赖。检查不运行被查项目的构建脚本。它也不替代独立安装、发行清点或逐模块自用验收。

## 从模型回查真实游标

[绑定](response_cursor.json)把 `下一项`、`试跑` 连到[模拟器实现](../packages/core/amoeba_core/simulation.py)。先看两边原文，再运行[独立对照](../tests/integration/test_cursor_model.py)：

```sh
python3 -B -m amoeba_cli inspect self/response_cursor.json --model self/response_cursor.al --root packages/core/amoeba_core
python3 -B tests/integration/test_cursor_model.py -v
```

第一条命令只定位。测试从文本分别运行模型和[订单查询](../examples/retry/cases/orders.al)。它读取实际加载的 `amoeba_core.simulate` 所在文件，按 UTF-8 字节定位，对照本版文件摘要。在订单查询这一侧，测试用 Python 行追踪检查取值、记入事件、耗尽和缺项序号的实际命中，不用模型跑过的行代替。R1 只命中前两处；R5 还命中后两处。已返回数取 `len(Simulation.events)`，不由行追踪次数推断。模型和真实入口分别与手算对照。

测试另取临时副本，只在输入耗尽、准备报告错误时重复登记最后一次响应。R1 不受影响；R5 只有一次超时，却记成两次返回，连带把缺项序号错报为 3。`inspect` 对照手算的 1 次，能从反例回到 `下一项` 与耗尽出口。测试把原版与副本的行差异和本次实际命中取交集：R5 能看到新增的 `events.append(events[-1])` 与副本位置，R1 不经过该行。这是本次受控变异的定位线索，不能仅由返回数猜测其他实现的错误原因。恢复同一路径的原始字节后再运行两例，不复用旧通过。

这里验证的是批处理响应游标，不覆盖交互补值、所有表达式、算术或模拟器全部路径，不能据此把整个模拟器模块计为已通过自用验收。
