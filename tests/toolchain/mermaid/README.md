# Mermaid 工具冒烟检查

## 编写流程图

只有 Mermaid 后端使用 [mermaid-graph](https://pypi.org/project/mermaid-graph/0.1.0/) 生成 `.mmd`。后端把有序的节点和连线交给 `json_to_mermaid`，不经 NetworkX 简单图中转，以免同端点的条件边合并。标签防护和原文位置由适配层处理。生成文本不启动浏览器，不把源码交给在线服务。

从源码试用时，在仓库根目录准备一个临时 Python 环境。已按[离线说明](../../../examples/retry/README.md#在仓库外离线复核)准备好 `deps` 时，给 `uv pip install` 加 `--no-index --find-links "$deps"`。

```sh
trial_env=$(mktemp -d /var/tmp/amoeba-writer.XXXXXXXX)
uv venv --no-project --python python3 "$trial_env/venv"
. "$trial_env/venv/bin/activate"
uv pip install 'lark==1.3.1'
uv pip install --require-hashes -r tests/toolchain/mermaid/requirements.txt
```

`lark` 用于读出厂语法。编写库和传递依赖 NetworkX 的版本及 wheel 校验值见[依赖清单](requirements.txt)。核对图结构、做分页或只生成 Python、Lean 不需要安装它们。

## 解析与绘制

主机需有 Bun 1.4.5 和可用沙箱的 Google Chrome 159.0.8154.107（默认命令 `google-chrome-stable`，可用 `CHROME_BIN` 指向同版可执行文件）。从仓库根目录执行：

```sh
runner=tests/toolchain/mermaid/run.sh
work=$(mktemp -d /var/tmp/amoeba-mermaid.XXXXXXXX)
sh "$runner" prepare "$work"  # 仅这一步需要联网
sh "$runner" check "$work"    # 可反复离线运行
```

`prepare` 在专用空目录按 `bun.lock` 安装 Mermaid 12.4.1、puppeteer-core 26.3.0 及传递依赖，不下载浏览器。保留该目录用于离线检查。`check` 禁止 Bun 自动安装，通过管道控制临时浏览器，页面离线，只加载本地 Mermaid 包。两次 `mermaid.parse` 和两次 `mermaid.render` 分别检查合法流程和缺右括号的错误流程；直接解析返回的 SVG，检查画布、中文标签和连线，不验证业务语义。

正常退出码为 0，断言失败为 1。以下负例使用同一工作目录，不修改已安装的模块：

```sh
CHROME_BIN="$work/missing" sh "$runner" check "$work"  # 127：命令缺失
empty=$(mktemp -d /var/tmp/amoeba-mermaid.XXXXXXXX)
cp "$work/package.json" "$work/bun.lock" "$empty/"
sh "$runner" check "$empty"  # 2：模块缺失，不是语法错误
```
