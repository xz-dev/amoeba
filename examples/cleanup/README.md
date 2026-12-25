# 值相同，为什么仍不能提前返回？

假设资源已取得。[原题](question.json)要求先读，再关闭，各一次。读取超时时预定返回 1，但关闭超时会将最终结果改为 2。[保留出口](close.al)与[提前返回](early.al)只差一行。先预测：哪种输入只看返回值会漏报？

在仓库根目录使用安装好的 `amoeba`。这些模型只消费给定响应，不打开资源。先分别单独预览，检查题面、范围与保持项，退出 1 表示未授权模拟：

```sh
q=examples/cleanup/question.json
early=examples/cleanup/early.al
amoeba replay "$q" --timeout-field 超时
amoeba replay "$q" --timeout-field 超时 --candidate "$early"
```

各自获准本地模拟后再运行：

```sh
amoeba replay "$q" --timeout-field 超时 --allow-simulation
amoeba replay "$q" --timeout-field 超时 --candidate "$early" --allow-simulation
```

第一份应退出 0，依次返回 `0、1、2、2`，每次都关闭，均无剩余响应。第二份应退出 1。读取超时、关闭成功时仍返回 1，但少一次关闭，余一次成功响应。两次都超时时，除漏关外还把结果从 2 改成了 1。

`expected` 每行可只给标量，也可给 `result`、`events`、`remaining` 三者齐全的对象。事件按发生次序给 `name`、具名标量 `args`、`response`。事件响应加余项须等于输入。`preserve` 按该行相同的观察范围另对照基线。加 `--json` 查看原始位置、两种观察与 `differences`。缺响应或 `omit` 不算完成；若已观察的事件前缀就与要求不同，反例和缺口同时保留。

这里只查两种已处理的出口。未捕获异常、取消、重抛及多层清理都不在这四例内。需要保留它们时必须另列要求；当前不能保留这类异常的路径会拒绝，不能把异常冒充数字返回。独立对照见 [test_cleanup.py](../../tests/integration/test_cleanup.py)。
