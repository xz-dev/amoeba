# 没有重试，就保住了禁令吗？

先看一个代理向上游重试实际非幂等的 POST。即使能确认原请求没有生效，[RFC 9110 §9.2.2](https://www.rfc-editor.org/rfc/rfc9110.html#section-9.2.2) 对代理的禁止仍在。把禁止降成建议，一个保守的客户端也可能照样拦截。只看最后有没有重试，抓不住这处改动。

## 重放

从[实验册](../../docs/reports/11-trustworthy-rewriting/LAB.md#1-怎样重放)取得原版 `9110.txt`，保留开头的 BOM。把文件路径赋给 `rfc`。从仓库根目录使用装有 CLI、出厂前端、内核和 SDK 的 Python：

```sh
out=$(mktemp -d /var/tmp/amoeba-protocol.XXXXXXXX)
model=docs/reports/11-trustworthy-rewriting/retry.al
python3 -IB examples/protocol/compare.py "$rfc" "$model" > "$out/report.json"
python3 -IB tests/toolchain/protocol/check.py "$out/report.json" "$rfc" "$model"
```

[适配器](compare.py)先核原件和[基准稿](../../docs/reports/11-trustworthy-rewriting/retry.al)的版本，再从正文而非目录取这一节。`source` 保留上下文和三处原句的 UTF-8 字节范围。若大写规范词未被覆盖，先退回清点。只处理本节这三种句式；情境与句意是人工解释。没有发送 HTTP 请求。

| 原件行 | 谁在什么情况下受到限制 | 强度与例外 | 去向 |
|---|---|---|---|
| 3883–3886 | 客户端要自动重试使用非幂等方法的请求 | `SHOULD NOT`；能确定请求实际语义幂等，或能判明原请求从未生效时除外 | `方法不宜` |
| 3903 | 代理要自动重试非幂等请求 | `MUST NOT`；不照搬第一条的例外 | `代理禁止` |
| 3903–3904 | 客户端准备在一次自动重试失败后再自动重试 | `SHOULD NOT` | `再次不宜` |

代理在这条连接上也是客户端。`SHOULD NOT` 允许在理解后果并权衡后偏离；`MUST NOT` 不给这个选择。`.al` 只计算触发条件，`submitted` 是随稿提交的主体和强度表，分第一次和上次自动重试已失败两列。未触发不等于已获准，普通超时也不是未生效的证明。**遇到任一限制就拦截**是额外的本地策略。

## 从两头查

- 从三条原句查 `drafts` 中每稿的 `mapping.reverse`。`missing` 列出找不到译文的条款。反查 `mapping.links`、实际定义、`rows[].args` 和 `submitted`，确认每一处判断的来源；`unexplained` 列出没有对应的名字。强度表也参与版本识别。临时副本只用于演练，重开时重新核原件。
- `rows[].scene` 依次为请求情境、是否代理、能否判明未生效、上次自动重试是否失败。四类请求是 PUT、已知幂等的 POST、实际幂等但调用者不知的 POST、实际非幂等的 POST。最后一项的真实语义由验收情境给出，不假设线上代理能看见。共 `4 × 2³ = 32` 行。
- `original` 是对三条原句的读法，`expected` 从四类独立命名的情境取得，`translated` 来自译稿与随稿的表。`obligations` 逐条比较，`action` 只比拦截。两者复用[运费对照](../fees/README.md#收-8-元的译文反而更忠实吗)的读数判定，不把规范当成可运行的原程序。

| 译稿 | 条款不同 | 拦截不同 |
|---|---:|---:|
| 参照 | 0 | 0 |
| 漏掉代理定义和随稿条目 | 4 | 1 |
| 把代理禁止改为建议 | 4 | 0 |
| 删除能判明未生效的例外 | 8 | 3 |
| 仅在上次自动重试失败后弱化代理禁止 | 2 | 0 |

`relocation` 在句子副本中交换两条客户端建议、用第一句覆盖第三句、删掉 `never applied` 中的 `never`。三组主体与强度标签都没变，旧第一句的整句命中却分别为 `[2]`、`[0,2]`、`[]`（从 0 起）。唯一命中仍要核上下文，多处有歧义，零处断开。没有自动换绑。

## 哪一问值得补？

`amoeba_evidence.choose_observations(allowed, columns, given=...)` 只解小型有限表。每行给出允许答案集合；每列是一个确定的是非问题。`given` 是已查的列名。先求同读数组内的答案交集，不能只做两两比较。`conflicts` 给出冲突行；`add` 是足以分开冲突的一组补查列。`optimistic` 只给乐观下界的候选，不保证所有未知格可以同时补成理想答案。

- 两笔 99 元只看满百不能同时答对。查会员后连两笔 100 一起重验。限定接口确实无解是 `conflict`，列不可见是 `unavailable`（整列 `None`），缺预测是 `pending`（某格 `None`），已有共同答案是 `enough`。
- 只要求保留保守拦截时，四稿的 32 个动作位已够用。要求保留约束时，参照和降级稿仍冲突。补问 `代理禁止:POST-once:1:0:0`，四稿答 `1,0,0,1`。结合原动作能决定去留，不用辨认每一种错法。
- 第五稿能骗过这 33 位。保持其他条件不变，再问 `代理禁止:POST-once:1:0:1`，回到五稿全部重验。第五稿是审阅表变体，不是另一台真实客户端。[独立检查](../../tests/toolchain/protocol/check.py)只核这组材料，不保证能抓住陌生稿件的错误。
