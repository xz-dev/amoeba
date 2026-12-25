# 空闲少一页，非活跃多一页，能用几页？

[第四版 C](https://github.com/freebsd/freebsd-src/blob/128584fd88017e35bdf350a45ddbf3db69453bff/sys/dev/virtio/balloon/virtio_balloon.c#L725)答 **0**，[第五版 C](https://github.com/freebsd/freebsd-src/blob/57035fd517131b3b5c05fb35e0516d6c89353b40/sys/dev/virtio/balloon/virtio_balloon.c#L725)答 **1**。函数名和前面的说明都没变。把第五版的算法写得再清楚，也不能当成第四版的译文。

## 从原件恢复算法

从 `vtballoon_mem_available` 的两次读取出发。记空闲页和目标为 `f,t`，非活跃页和目标为 `i,j`。设 `p(x) = max(0,x)`。推导中的差可为负，输入都是 `u32`。先在纸上代入 `(0,1,1,0)`，再读译稿。

| 从 C 查到的依据 | 推回页数 | 反查手写译稿 |
|---|---|---|
| 第四版 730–738 行先拓宽作有符号减法。非活跃余量为正才加回，最后把负总数改成零 | `p(f−t+p(i−j))` | [第四版](../../docs/reports/11-trustworthy-rewriting/pages.al#L6) 先求非活跃超额，再扣空闲目标。[fourth](../../docs/reports/11-trustworthy-rewriting/pages.rs#L3) 把加数都升到 `u64`，相加后再 `saturating_sub` |
| 第五版 730–742 行分两次取 `count,target`，每次只累加正差，最后换成字节 | `p(f−t)+p(i−j)` | [第五版](../../docs/reports/11-trustworthy-rewriting/pages.al#L11) 的两个 `超额` 各自截零。[fifth](../../docs/reports/11-trustworthy-rewriting/pages.rs#L8) 在 `u32` 分别截零，**相加前**转 `u64` |

两稿用[标准库的无符号截断减法](https://doc.rust-lang.org/std/primitive.u32.html#method.saturating_sub)表达负差归零。把第四版的末次扣减移进加法前会改答。`M=2³²−1` 时，`(M,0,1,0)` 得 `2³²` 页，先用 `u32` 相加再转型已经太晚。固定页长 4096 字节，正倍数不改变差的正负，最多 `2M` 页，换成字节也装得进有符号 64 位。

## 用现有工具重放

从仓库根运行。按[实验册的原件地址](../../docs/reports/11-trustworthy-rewriting/LAB.md#1-怎样重放)准备 `pre.c` 和 `bsd.c`，把它们所在的目录赋给 `D`。不用 RFC 或研究脚本。需要 LP64、C11 的 `cc`、Rust 2024 和已安装的 Amoeba CLI、出厂前端、内核与 SDK。写法对照另用 `clippy-driver`。

```sh
out=$(mktemp -d /var/tmp/amoeba-pages.XXXXXXXX)
export TMPDIR="$out"
python3 -IB examples/pages/compare.py "$D" docs/reports/11-trustworthy-rewriting > "$out/report.json"
python3 -IB tests/toolchain/pages/check.py "$out/report.json"
```

[检查器](../../tests/toolchain/pages/check.py)独立核对四份输入的摘要、七处选区、入口和每行原始输出。先报告算术，再检查写法；缺 Clippy 时保留算术结果，写法未验收，整体退出非零。它能查报告是否与固定原件一致，不能认证记录作者。

[适配器](compare.py)先核四份完整输入的 SHA-256。版本不符就停止。它只在临时副本中将选中的原 C 函数体放入[固定快照](snapshot.c)，编译、运行并记录读序。`F` 是 `vm_free_count()`，`I` 是 `vm_inactive_count()`。第四版未用的指针传 `NULL`，第五版无参。Rust 每行输出两列页数。`.al` 按具名参数次序核接口后用公开模拟器求值。两个译稿都从已取得的四个数开始，并未读取 VM。

- `mapping.regions` 用字节范围回查 C 和 Rust，`reverse` 查译稿入口及共享的 `超额`。`originals` 和 `translations` 是重开原件的目录。定位用的副本随运行删除，定位本身不算内部命中。未检查函数外的驱动、真实取样顺序、并发、ABI 或非 4 KiB 页。
- `builds` 分列翻译单元摘要、编译命令、产物、编译及运行结果。`rows` 从原题枚举每版 256 个小输入和 4 个宽度边界。看 `args`、`model_pages` 和 `comparison` 中的原始入出、页到字节换算、独立预期与各端结果。`reads_match` 单独查 `FI`。生成报告并不表示通过，缺工具或失败先看 `gap`、退出码和诊断。
- **改动对照**：小域把第五版错配给第四版有 36 行不同。第五版把第二个目标接到空闲目标，`wrong_target` 有 113/260 行改答。只多读一次空闲数，`extra_read` 的值全同，读序 260/260 从 `FI` 变为 `FFI`。变体与原件同源，不用相同行给原件作独立证据。
- **写法对照**：`idiom` 单列一份把非活跃扣减换成 `checked_sub(...).unwrap_or(0)` 的 Rust 副本。先比两列输出，再看 Clippy 的 `manual_saturating_arithmetic` 诊断及具体建议。编译成功、样本同答、符合这一条写法建议是三件事。没有独立维护者盲改结果，不能据此断言哪份更好维护。
