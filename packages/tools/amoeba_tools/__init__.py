"""Parse the amoeba command before loading its implementation."""

import argparse
import json
import sys
from importlib import metadata
from pathlib import Path

TARGETS = {'python': 'amoeba_python', 'lean': 'amoeba_lean', 'mermaid': 'amoeba_mermaid'}


def _arguments():
    parser = argparse.ArgumentParser(prog='amoeba', allow_abbrev=False)
    parser.add_argument('--json', action='store_true', help='输出 JSON 报告')
    parser.add_argument('--format', action='append', metavar='PATH', help='原地排印指定出厂源码或目录中的 .al 文件，不跟随链接')
    commands = parser.add_subparsers(dest='action')
    document = commands.add_parser('document', allow_abbrev=False, help='只读检查一份文档，查询定义和可见名称')
    document.add_argument('source', type=Path)
    document.add_argument('--trusted-dialect', required=True, metavar='DIST:NAME', help='启动时选择已审核的发行包和读入入口')
    document.add_argument('--stdin', action='store_true', help='从标准输入读完整文档，不读磁盘版本')
    document.add_argument('--at', metavar='LINE:COLUMN', help='行、列从 1 开始，按 Unicode 码点计列')
    document.add_argument('--formatted', action='store_true', help='同时返回排印后的文本，不写文件')
    document.add_argument('--json', action='store_true', default=argparse.SUPPRESS)
    lsp = commands.add_parser('lsp', allow_abbrev=False, help='在标准输入输出上提供当前文档的语言服务')
    lsp.add_argument('--trusted-dialect', required=True, metavar='DIST:NAME', help='启动时选择已审核的发行包和读入入口')
    for tool in (document, lsp):
        tool.add_argument('--trusted-base', metavar='DIST:NAME', help='派生方言使用的已审核基础解析器')
    read = commands.add_parser('read', help='分段读入源文件，显示各段读法与规则定义')
    read.add_argument('source', type=Path)
    read.add_argument('--root', type=Path, help='同时读取根目录内显式导入的出厂源码（默认仅入口文件）')
    read.add_argument('--inputs', type=Path, metavar='FILE', help='显式编译输入（JSON 对象）')
    read.add_argument('--json', action='store_true', default=argparse.SUPPRESS)
    for action in ('check', 'simulate', 'generate'):
        cmd = commands.add_parser(action)
        cmd.add_argument('--json', action='store_true', default=argparse.SUPPRESS, help='输出 JSON 报告')
        cmd.add_argument('source', type=Path)
        cmd.add_argument('--root', type=Path, help='允许导入的项目根目录（默认入口文件所在目录）')
        cmd.add_argument('--entry', required=True)
        cmd.add_argument('--external', action='append', default=[])
        cmd.add_argument('--timeout-field')
        if action == 'check':
            cmd.add_argument('--scope', choices=('entry', 'all'), default='entry',
                             help='默认只检查入口与依赖；all 检查全部显式导入')
        if action == 'simulate':
            cmd.add_argument('--scenario', type=Path, required=True)
        if action == 'generate':
            cmd.add_argument('--target', choices=TARGETS, required=True)
            cmd.add_argument('--out', type=Path, required=True)
            cmd.add_argument('--reachable', action='store_true')
    replay = commands.add_parser('replay', help='按独立原题冷重放返回值或事件轨迹，默认只预览')
    replay.add_argument('question', type=Path)
    replay.add_argument('--question-sha256', help='按题主独立提供的 SHA-256 固定原题，变更时停止')
    replay.add_argument('--derivation', type=Path, help='按固定原题复核一份已有 replay JSON 的前提、分支和观察')
    replay.add_argument('--json', action='store_true', default=argparse.SUPPRESS)
    replay.add_argument('--candidate', type=Path, help='替换原题主文件的工作稿，不写回')
    replay.add_argument('--case', action='append', help='只查指定情境，其他项仍列为缺口')
    replay.add_argument('--allow-simulation', action='store_true', help='允许本次受控模拟，不执行外部操作')
    replay.add_argument('--external', action='append', default=[])
    replay.add_argument('--timeout-field')
    assess = commands.add_parser('assess', help='按用途从文档和模型复核，默认只预览')
    assess.add_argument('question', type=Path, help='项目外的原题或已保存的引用')
    assess.add_argument('--root', type=Path, required=True, help='允许读取的文档与模型根目录')
    assess.add_argument('--out', type=Path, help='另存为项目外的新文件，不保存执行许可')
    assess.add_argument('--allow-simulation', action='store_true', help='只授权本次受控模拟')
    assess.add_argument('--json', action='store_true', default=argparse.SUPPRESS)
    preview = commands.add_parser('preview', help='只显示指定文件的版本和命令参数，不启动目标')
    preview.add_argument('--json', action='store_true', default=argparse.SUPPRESS)
    preview.add_argument('--root', type=Path, required=True, help='允许读取的项目根目录')
    preview.add_argument('--source', required=True, help='核对版本的项目内相对文件路径')
    preview.add_argument('--stdin', default='', help='允许公开的标准输入原文，默认空，不自动加换行')
    preview.add_argument('argv', nargs=argparse.REMAINDER, help='在 -- 后逐项列出命令及可公开的参数')
    inspect = commands.add_parser('inspect', help='回查沿革、定位原文或复核外部观察，不执行项目')
    inspect.add_argument('notes', nargs='?', type=Path, help='业务目录外的调查笔记或沿革链接')
    inspect.add_argument('--evolution', metavar='FILE', help='从本地 Git 回查文件沿革，无须笔记或运行日志')
    inspect.add_argument('--rev', help='查看指定提交及各父本，默认取该文件最近一次改动')
    inspect.add_argument('--patch', action='store_true', help='展开当时的源码及注释差异，不写入笔记')
    inspect.add_argument('--document', action='append', default=[], help='关联当时的文档路径、章节或外部讨论链接')
    inspect.add_argument('--inference', help='附上事后推断，不作为作者原话')
    inspect.add_argument('--decision', help='另记无法从原件恢复的取舍')
    inspect.add_argument('--root', type=Path, required=True, help='允许读取的业务根目录')
    inspect.add_argument('--model', type=Path, help='只定位该伪代码文件中的定义和调用点')
    inspect.add_argument('--search', action='append', default=[], help='另查一个项目内相对文件中的原文候选')
    inspect.add_argument('--record', action='append', type=Path, default=[], help='查看一份仓外运行记录或独立预期，可重复')
    inspect.add_argument('--confirm-record', action='append', default=[], metavar='SHA256',
                         help='仅本次认可对应记录的来源和范围；不授权执行')
    inspect.add_argument('--out', type=Path, help='将定位或沿革链接另存为仓外新文件')
    inspect.add_argument('--json', action='store_true', default=argparse.SUPPRESS)
    options = parser.parse_args()
    if (options.format is None) == (options.action is None):
        parser.error('请选择一个子命令或单独使用 --format PATH')
    if options.format is not None:
        if len(options.format) != 1 or not options.format[0].strip():
            parser.error('--format 需要一个非空路径')
        options.format = Path(options.format[0])
    if getattr(options, 'reachable', False) and options.target != 'mermaid':
        parser.error('--reachable requires --target mermaid')
    return options


def main(*, factory=None):
    options = _arguments()
    if options.action == 'document':
        from .document import command
        return command(options)
    if options.action == 'lsp':
        try:
            from .document import select
            from .ls import serve
            service = select(options.trusted_dialect, options.trusted_base)
        except ImportError as exc:
            print(f'缺少语言服务依赖，请检查 amoeba-tools[lsp] 和方言安装：{exc}', file=sys.stderr)
            return 2
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        serve(service)
        return 0
    if factory is None:
        try:
            entries = metadata.distribution('amoeba-cli').entry_points.select(
                group='amoeba.tools', name='default', value='amoeba_cli:command')
        except metadata.PackageNotFoundError:
            entries = ()
        if len(entries) != 1:
            message = '缺少默认命令组件，请安装 amoeba-cli'
            report = {"action": options.action or "format", "status": "error",
                      "error": "missing_component", "message": message}
            print(json.dumps(report, ensure_ascii=False) if options.json else message)
            return 2
        entry, = entries
        factory = entry.load()
    return factory(options)
