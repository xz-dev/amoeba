# 第一次关联

用题主认可的原件和独立依据填一项，先让它可能失败。下面是输入的形状，不是待查项目的业务规则：

```json
{
  "source": "price.al",
  "document": "decision.md",
  "uses": {
    "答复": {
      "role": "current", "quote": "现状：单笔 50 元收 2 元。",
      "purpose": "答复单笔收费", "premise": "普通订单，以元计",
      "minimum": "return", "entry": "收费", "args": {"金额": 50}, "expected": 2
    }
  }
}
```

- `source` 和 `document` 相对指定根目录；计划本身放在根外。只取允许披露的完整一行作 `quote`。
- `role` 按原件选 `current`、`history`、`requirement` 或 `proposal`。具名整数或布尔输入、标量预期来自原题。缺独立预期，先只定位。
- 若要查所有登记样本上的两稿同答，用 `comparison`。把 `entry`、`args`、`expected` 换成两个单参函数名 `left`、`right` 和 `scope`，例如 `{"范围：本文件中所有以样本结尾的无参入口。":"样本"}`。给清单的取得方式，成员由 Amoeba 重新找。
- `minimum` 表示用途实际需要的依据。有限模拟能查 `return`；要求全域 `all_inputs`、事件 `events` 或真实实现 `external` 时保留缺口。别把后者改成前者以换取通过。

只在获准时写新文件。原题留在出题方，不让候选设置自己的分母。
