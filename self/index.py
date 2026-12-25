"""Generate ordinary Markdown from a checked build. Never run the inspected project."""

import argparse
import json
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from urllib.parse import quote

from amoeba_core import analyze
from amoeba_core.flow import program_flow
from amoeba_core.pagination import paginate
from amoeba_core.selection import project
from amoeba_evidence import inspect
from amoeba_frontend import parse
from amoeba_sdk import Assign, Call, Environment, For, If, Return, While

from .inventory import _read, inventory
from .navigation import dependencies, impact

CURSOR = 'packages/core/amoeba_core/simulation.py'
MODEL = 'self/response_cursor.al'
NOTES = 'self/response_cursor.json'
CASES = 'examples/retry/cases/cases.json'
ORDERS = 'examples/retry/cases/orders.al'
CHECK = 'tests/integration/test_cursor_model.py'
LOG = 'cursor.log'
MATERIALS = (MODEL, NOTES, CASES, ORDERS, CHECK, LOG)


INDENT = 'packages/frontend/amoeba_frontend/layout_reader.py'
VERDICT = 'self/index.py'


@dataclass(frozen=True)
class Probe:
    name: str
    materials: tuple[str, ...]
    cases: tuple[str, ...]
    reading: type
    scope: str
    algorithm: str
    hits: Callable
    expectation: str
    algorithms: dict[str, str] | None = None
    dialect: str | None = None
    locations: bool = False
    requirements: dict[str, str] | None = None
    uncovered: Callable | None = None


def _check_expected(probe, rows, samples, program=None):
    if probe.expectation == CASES:
        samples = [{'case': s['id'], 'kind': 'boundary' if s['error'] else 'normal', 'expected': len(s['consumed']),
                    'input': {'entry': '本月订单', 'args': [6], 'responses': s['responses'], 'program': program}}
                   for s in samples if s['id'] in probe.cases and s['budget'] == 3]
    if not isinstance(samples, list) or len(samples) != len(rows):
        raise ValueError('独立情境缺失或重复')
    for row, sample in zip(rows, samples, strict=True):
        if row.get('expectation_source') != probe.expectation:
            raise ValueError('预期未绑定独立原题')
        observed = {k: row[k] for k in ('case', 'kind', 'input', 'expected')}
        if 'expected_span' in row:
            observed['expected_span'] = row['expected_span']
        if json.dumps(observed, sort_keys=True) != json.dumps(sample, sort_keys=True):
            raise ValueError(f"{row['case']} 输入或预期与独立原题不同")


def _different(row):
    return (row['model'] != row['expected'] or row['actual'] != row['expected']
            or row.get('actual_span') != row.get('expected_span'))


def _records(root, build, report, checked_inventory, module, *, evidence=None):
    probe = PROBES[module]
    name, materials, cases = probe.name, probe.materials, probe.cases
    expected = [f'{sha256(checked_inventory).hexdigest()}  inventory.json\n']
    fixed = {}
    for path in (*materials, module, name + '.json'):
        generated = path in (LOG, name + '.json')
        data = _read(evidence if generated and evidence is not None else build, path)
        if data is None or (not generated and data != _read(root, path)):
            raise ValueError(f'工作稿与构建材料不同：{path}')
        fixed[path] = data
        expected.append(f'{sha256(data).hexdigest()}  {path}\n')
    manifest = _read(evidence or build, name + '.sha256')
    checksum = ''.join(expected).encode()
    failed = manifest == checksum + b'# failed\n'
    if not failed and checksum != manifest:
        raise ValueError(f'缺失或过期的材料：{name}.sha256')
    rows = json.loads(data)
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError('需要逐例记录')
    names = [row.get('case') for row in rows]
    if names != list(cases):
        missing = [case for case in cases if case not in names]
        raise ValueError(f'{name} 缺少必查情境：{missing}' if missing else f'{name} 多例、重复或次序不同')
    for row, case in zip(rows, cases, strict=True):
        if row.get('implementation') != report['modules'][module]['source']:
            raise ValueError(f'{case} 实现版本不符')
        if 'gap' in row:
            if not isinstance(row['gap'], str) or not row['gap'].strip() or 'actual' in row:
                raise ValueError(f'{case} 失败记录无效')
            continue
        if 'expected_span' in row:
            span = row.get('actual_span')
            if (not isinstance(span, list) or len(span) != 3 or span[0] != row['expected_span'][0]
                    or type(span[1]) is not int or type(span[2]) is not int or not 0 <= span[1] <= span[2]):
                raise ValueError(f'{case} 缺同源诊断位置')
        if (row.get('case') != case or row.get('kind') not in ('normal', 'boundary') or not row.get('input')
                or not isinstance(row.get('hits'), list) or not row['hits']
                or any(type(n) is not int or n < 1 for n in row['hits'])):
            raise ValueError(f'{case} 缺版本、输入或命中')
        if any(type(row.get(k)) is not probe.reading for k in ('expected', 'actual', 'model')):
            raise ValueError(f'{case} 缺读数或类型不同')
    if {row['kind'] for row in rows} != {'normal', 'boundary'}:
        raise ValueError('局部记录缺正常或边界情境')
    _check_expected(probe, rows, json.loads(fixed[probe.expectation]),
                    sha256(fixed[ORDERS]).hexdigest() if ORDERS in fixed else None)
    if failed and not any(_different(row) for row in rows if 'gap' not in row):
        raise ValueError(f'{name} 采集或附加检查失败，不采信相符读数')
    return rows


def _cursor_hits(rows, source, binding):
    lines = {r['id']: source[:r['end']].count(b'\n') + 1 for r in binding['regions']}
    return ({lines['取值'], lines['记入']}, {lines['取值'], lines['记入'], lines['耗尽'], lines['缺项序号']})


def _branch_hits(rows, source, statements):
    text = source.decode().splitlines()
    for row in rows:
        statement = statements[row['actual']]
        line, = [n for n, value in enumerate(text, 1) if value.strip() == statement]
        yield {line}


_LAYOUT = {'Normal': '严格延长', 'Boundary': '开块前缀冲突', 'Sibling': '同层', 'Dedent': '退回已有层',
           'Intermediate': '退到中间层', 'Mixed': '同宽不同前缀', 'Closing': '显式闭符',
           'WrongParent': '越过最外父层', 'EmptyBody': '空块'}
_OPERATORS = {'Alias': '表达式续行', 'TypeJoin': '类型续行', 'Stop': '异类运算停止', 'Infix': '二元中缀',
              'Duplicate': '重复别名', 'InvalidTarget': '非法目标', 'Unary': '中缀元数错误'}


def _indent_gaps(rows):
    required = {'延长', '不可比', '同层', '退层', '中间层', '混合', '显式关闭', '父层', '空体',
                '表达式', '类型', '停止', '中缀', '冲突', '非法', '元数'}
    for row in rows:
        data = row['input']
        if isinstance(data, dict):
            if data['中缀']:
                required.discard('中缀' if data['元数'] == 2 else '元数')
            elif data['次数'] > 1:
                required.discard('冲突')
            elif not data['目标']:
                required.discard('非法')
            elif not row['expected']:
                required.discard('停止')
            else:
                required.discard('类型' if data['类型位'] else '表达式')
            continue
        header, *body = data.splitlines()
        parent, *prefixes = [s[:len(s) - len(s.lstrip(' \t'))] for s in (header, *body)]
        if not body and header.endswith(':'):
            required.discard('空体')
        elif '{' in header and body and body[-1].endswith('}') and row['expected']:
            required.discard('显式关闭')
        elif len(body) == 1:
            child, = prefixes
            if row['expected'] and child != parent and child.startswith(parent):
                required.discard('延长')
            elif not row['expected'] and len(child) > len(parent) and not child.startswith(parent):
                required.discard('不可比')
        elif len(body) == 3 and body[0].strip() == 'if true:':
            outer, inner, following = prefixes
            if inner.startswith(outer) and len(inner) > len(outer):
                if row['expected'] and following == outer:
                    required.discard('退层')
                elif (not row['expected'] and len(outer) < len(following) < len(inner)
                      and following.startswith(outer) and inner.startswith(following)):
                    required.discard('中间层')
        elif len(body) == 2:
            child, following = prefixes
            if row['expected'] and child == following:
                required.discard('同层')
            elif not row['expected'] and len(child) == len(following) and child != following:
                required.discard('混合')
            elif not row['expected'] and parent.startswith(following) and len(following) < len(parent):
                required.discard('父层')
    return sorted(required)


def _indent_hits(rows, source, binding):
    lines = source.decode().splitlines()
    errors = {'Intermediate': 'raise LayoutError(line, pos,', 'Mixed': 'raise LayoutError(line, pos,',
              'WrongParent': "raise LayoutError(line, pos, f'Expected previous",
              'Duplicate': "raise ValueError(f'Invalid or conflicting alias",
              'InvalidTarget': "raise ValueError(f'Expected a single factory operator",
              'Unary': "raise ValueError('Expected a named binary function"}
    for row in rows:
        case = row['case']
        if case in ('Alias', 'TypeJoin', 'Stop', 'Infix'):
            required = ['return operator is not None']
            if row['actual']:
                required.append('token = Token(operator.type')
        elif row['actual']:
            required = ['blocks.append(', 'blocks.pop()', "yield Token('RBRACE'"]
        else:
            required = [errors.get(case, 'raise LayoutError(line if not eof')]
        hits = set(row['hits'])
        if max(hits) > len(lines):
            raise ValueError('缩进命中越界')
        observed = {lines[i - 1].strip() for i in hits}
        if case == 'Stop' and not row['actual'] and any(line.startswith('token = Token(operator.type') for line in observed):
            raise ValueError('停止处不应已读取别名')
        if case in _LAYOUT and row['actual'] == row.get('expected'):
            counts = {'Dedent': (2, 2), 'Intermediate': (2, 0), 'Mixed': (1, 0),
                      'Boundary': (0, 0), 'EmptyBody': (0, 0)}
            opened, closed = counts.get(case, (1, 1))
            if row.get('transitions') != {'blocks.append(': opened, 'blocks.pop()': closed}:
                raise ValueError(f'{case} 开闭块次数不符')
            if case == 'Closing':
                required.extend(('depth += 1', 'depth -= 1'))
            if case in ('Sibling', 'Dedent'):
                required.append('break')
            if case == 'Dedent':
                required.append('elif not level.startswith(prefix)')
        for prefix in required:
            if not any(line.startswith(prefix) for line in observed):
                raise ValueError(f'{case} 未命中 {prefix}')
        yield hits


def _verdict_hits(rows, source, binding):
    same = "return '一致' if actual == expected else '共同错误'"
    different = "return '实现偏差' if model == expected else '双方分别偏差'"
    return _branch_hits(rows, source, {'缺证': "return '缺证'", '一致': same, '共同错误': same,
                                       '模型偏差': "return '模型偏差'", '实现偏差': different, '双方分别偏差': different})


FRONTEND = 'packages/frontend/amoeba_frontend/__init__.py'
_FRAGMENTS = {'Plain': '普通函数', 'Nested': '嵌套块', 'Unread': '未读后文', 'Comment': '注释保护',
              'Quoted': '字符串保护', 'Doubled': '双写与跨行', 'CRLF': '回车换行',
              'Recover': '错误后恢复', 'Unclosed': '未闭合串'}
_IMPORTS = {'Qualified': '带空格的文件别名', 'ByName': '上级目录按名', 'Absolute': '绝对路径', 'Extra': '多余词'}
_DECLS = {'Declarations': '声明和私有头定位', 'Headings': '连续标题与伪标题', 'InnerSteps': '嵌套步骤',
          'Positional': '位置实参', 'RepeatedKey': '重复效应键', 'Receiver': '保留接收者'}


def _fragment_gaps(rows):
    required = {'普通', '嵌套', '未读', '注释', '换行', '串', '双写', '恢复', '未闭合', '别名', '按名',
                '绝对', '多余', '声明', '连续标题', '嵌套标题', '位置', '重复', '接收者'}
    for row in rows:
        data, result = row['input'], row['expected']
        if isinstance(data, str):
            before, after = data[:result], data[result:]
            if after == '§':
                required.discard('未读')
            elif '§' in before and '//}' in before and '""}' in before and after.startswith('g()'):
                required.discard('恢复')
            elif before.count('"') % 2 and '//' not in before and not after:
                required.discard('未闭合')
            elif '""}' in before and '\n' in before:
                required.discard('双写')
            elif '"}"' in before:
                required.discard('串')
            elif '//}' in before:
                required.discard('换行' if '\r\n' in before else '注释')
            elif 'if true{' in before:
                required.discard('嵌套')
            elif not after and before.endswith('}'):
                required.discard('普通')
        elif '路径' in data:
            if result == 0:
                required.discard('多余' if data['多余'] else '绝对')
            elif data['路径'] == 1 and result == 2:
                required.discard('别名')
            elif data['路径'] == 2 and result == 1:
                required.discard('按名')
        elif data.get('声明') == [1, 2, 3, 4]:
            required.discard('声明')
        elif '行' in data:
            required.discard('嵌套标题' if 7 in data['行'] else '连续标题')
        elif '各键' in data:
            required.discard({1: '位置', 2: '重复', 3: '接收者'}.get(result))
    return sorted(required)


def _fragment_hits(rows, source, binding):
    lines = source.decode().splitlines()
    markers = {'Recover': 'return match.end()', 'Unclosed': 'An unterminated literal',
               'Qualified': 'Import(span, path, name, qualified)', 'ByName': 'Import(span, path, name, qualified)',
               'Absolute': 'Expected a relative file path', 'Extra': 'Unexpected input after import name',
               'Declarations': 'fn = replace(fn, span=', 'Headings': 'groups.append((heading',
               'InnerSteps': 'groups.append((heading', 'Positional': 'named_argument_required',
               'RepeatedKey': 'duplicate_parameter', 'Receiver': 'reserved_receiver'}
    for row in rows:
        hits = set(row['hits'])
        marker = markers.get(row['case'], 'return Fragment(text, function, token.end_pos,')
        if max(hits) > len(lines) or not any(marker in lines[i - 1] for i in hits):
            raise ValueError(f"{row['case']} 未命中前端观察点 {marker}")
        if row['case'] in _FRAGMENTS:
            observed = {lines[i - 1].strip() for i in hits}
            recovered = 'return Fragment(text, None, next_pos, (error,))' in observed
            completed = any(line.startswith('return Fragment(text, function, token.end_pos,') for line in observed)
            if recovered == completed or recovered != (row['case'] in ('Recover', 'Unclosed')):
                raise ValueError(f"{row['case']} 片段成功或恢复出口不符")
        yield hits


RULES = 'packages/sdk/amoeba_sdk/rules.py'
_RULES = {
    'Empty': '空输入', 'Unsorted': '按键排序', 'Original': '保留原身份',
    'OpenOverride': '开放且显式覆盖', 'OverrideFirst': '交换声明顺序',
    'Unknown': '孤立覆盖', 'Closed': '具名环境不能越过普通封闭',
    'TwoOriginals': '原定义歧义', 'TwoOverrides': '覆盖歧义', 'Sealed': '封闭键须切换',
    'Switched': '具名切换', 'SwitchedOverride': '切换选择唯一替代', 'SwitchedMany': '切换歧义',
    'FirstConflict': '按键首错', 'InvalidKey': '空键', 'InvalidOpened': '开放标志类型',
    'InvalidOverride': '覆盖标志类型', 'BlankEnvironment': '空白环境名',
}


def _rule_gaps(rows):
    # Distinctions required independently of which examples happen to be registered.
    required = {'空输入', '按键排序', '保留原身份', '开放覆盖', '反序覆盖', '孤立覆盖', '普通封闭',
                '双原定义', '双覆盖', '封闭未切换', '切换原定义', '切换替代', '切换歧义', '按键首错',
                '空键', '开放类型', '覆盖类型', '空白环境'}
    for row in rows:
        data, result = row['input'], row['expected']
        rules, sealed, env = data['规则'], data['封闭'], data['环境']
        keys = [r['键'] for r in rules]
        overrides = [r for r in rules if r['覆盖'] is True]
        originals = [r for r in rules if r['覆盖'] is False]
        if result == 'TypeError':
            for flag in ('开放', '覆盖'):
                if any(type(r[flag]) is not bool for r in rules):
                    required.discard(flag + '类型')
        elif result == 'ValueError':
            if 0 in keys:
                required.discard('空键')
            if env == 2:
                required.discard('空白环境')
        elif result == 'sealed_rule' and env == 0 and set(keys).intersection(sealed):
            required.discard('封闭未切换')
        elif result == 'closed_rule' and env == 1 and any(not r['开放'] for r in originals):
            required.discard('普通封闭')
        elif result == 'unknown_override':
            if len(keys) == 1 and overrides:
                required.discard('孤立覆盖')
            if keys != sorted(keys) and keys[0] in sealed and env == 0:
                required.discard('按键首错')
        elif result == 'ambiguous_syntax' and len(set(keys)) == 1:
            if keys[0] in sealed and env == 1 and len(keys) > 1:
                required.discard('切换歧义')
            elif len(originals) > 1:
                required.discard('双原定义')
            elif len(overrides) > 1:
                required.discard('双覆盖')
        elif result.startswith('选中:'):
            if not rules and result == '选中:':
                required.discard('空输入')
            if len(rules) == 1 and result == f"选中:{rules[0]['来源']}":
                if keys[0] in sealed and env == 1:
                    required.discard('切换替代' if overrides else '切换原定义')
                elif not overrides:
                    required.discard('保留原身份')
            if not overrides and keys != sorted(keys):
                required.discard('按键排序')
            for rule in overrides:
                for original in originals:
                    if original['键'] == rule['键'] and original['开放']:
                        ids = result.removeprefix('选中:').split(',')
                        if str(rule['来源']) in ids and str(original['来源']) not in ids:
                            required.discard('开放覆盖' if rules.index(original) < rules.index(rule) else '反序覆盖')
    return sorted(required)


def _rule_hits(rows, source, binding):
    lines = source.decode().splitlines()

    def line(prefix):
        number, = [i for i, text in enumerate(lines, 1) if text.strip().startswith(prefix)]
        return number

    for row in rows:
        case, result = row['case'], row['actual']
        if result == 'TypeError':
            required = {line('raise TypeError(')}
        elif result == 'ValueError':
            required = {line("raise ValueError('rule key" if case == 'InvalidKey' else "raise ValueError('environment")}
        elif result.startswith('选中:'):
            required = {line('return tuple(resolved)')}
            if case != 'Empty':
                required.add(line('resolved.append(group' if case.startswith('Switched') else 'resolved.append(overrides'))
        else:
            reason = f"return _conflict(span, '{result}', "
            if result == 'ambiguous_syntax':
                reason += "'有多条替代" if case == 'SwitchedMany' else "'有多条原定义"
            required = {line(reason), line('sources = sorted('), line('return Diagnostic(')}
        observed = set(row['hits'])
        if not required <= observed or max(observed) > len(lines):
            raise ValueError(f'{case} 缺少规则决策命中或位置越界')
        yield observed


SCOPED = 'packages/frontend/amoeba_frontend/scoped.py'
BLOCKS = 'packages/frontend/amoeba_frontend/blocks.py'
_CAPTURE = {'Capture': '外层捕获', 'Shadow': '同名遮蔽', 'Collision': '生成名避让', 'Escaped': '退出后拒绝'}
_EDITS = {'Ordered': '多块、键序、注释与括号', 'Adjacent': '相邻结果补空格', 'Missing': '无块',
          'Damaged': '损坏映射'}
_INTERVALS = {'Overlap': '重叠编辑', 'Mismatch': '删除函数', 'Disjoint': '不相交编辑', 'Altered': '等量返回错绑'}


def _block_gaps(rows):
    required = {'外层', '内层', '占名', '越界', '有序多块', '相邻', '无块', '偏移', '重复删除', '结构不符', '不相交', '等量错绑'}
    for row in rows:
        data, expected = row['input'], row['expected']
        if '区间' in data:
            first, second = data['区间']
            values = [first['值'], second['值']]
            if first['止'] > second['起']:
                if expected == '展开位置冲突或越界':
                    required.discard('重复删除')
            elif expected == '出厂读法与展开结构不一致' and data['原返回'] != values:
                required.discard('等量错绑' if len(data['原返回']) == len(values) else '结构不符')
            elif data['原返回'] == values and expected == '返回:' + ','.join(map(str, values)):
                required.discard('不相交')
        elif '块数' not in data:
            if data['越界'] and expected == '读法不完整':
                required.discard('越界')
            elif data['嵌套'] and data['内值'] != data['外值'] and expected == f"值:{data['内值']}":
                required.discard('内层')
            elif not data['嵌套'] and expected == f"值:{data['外值']}":
                required.discard('占名' if data['占用'] else '外层')
        elif data['块数'] == 2 and data['首键'] == 2 and data['次键'] == 1 and data['间隔']:
            if all(s in expected for s in ('乙=2, // 实参\n 甲=1', '// 步\n return ((x))', '动作=__块2')):
                required.discard('有序多块')
        elif not data['间隔'] and 'x=y return "字"' in expected:
            required.discard('相邻')
        elif not data['块数'] and expected == '没有块展开映射':
            required.discard('无块')
        elif data['映射偏移'] and expected == '块展开映射与原文不一致':
            required.discard('偏移')
    return sorted(required)


def _block_hits(rows, source, binding):
    lines = source.decode().splitlines()
    for row in rows:
        result = row['actual']
        if result == '块展开映射与原文不一致':
            if not binding or row.get('rejection') != binding:
                raise ValueError('缺少同版 scoped.py 的实际拒绝位置')
            required = ['for use, entry in _pairs(syntax):']
        elif result.startswith(('值:', '主(', '返回:')):
            required = ['body = text[', 'if errors or not same_structure(', 'return output']
            if row['input'].get('首键'):
                required.append('edits.append((key.span.start,')
        else:
            required = [f'raise ValueError({result!r})']
        hits = set(row['hits'])
        if max(hits) > len(lines):
            raise ValueError('回退命中越界')
        if result == '块展开映射与原文不一致' and any(lines[i - 1].strip() in ('found = True', 'if not found:') for i in hits):
            raise ValueError('损坏映射不能继续组装编辑')
        for prefix in required:
            if not any(lines[i - 1].strip().startswith(prefix) for i in hits):
                raise ValueError(f"{row['case']} 缺少回退命中：{prefix}")
        yield hits


_NAMES = {'Single': '首号', 'Multiple': '书写顺序', 'Occupied': '后置占名', 'Reset': '逐函数重置'}
_HEADERS = {'Syntax': '多组件', 'Language': '显式环境', 'Environments': '多环境拒绝',
            'Duplicate': '重复参数', 'Incomplete': '残头'}
_MAPPING = {'Named': '具名映射', 'Illegal': '非法键', 'Repeated': '重复键', 'Short': '少键', 'Long': '多键',
            'Forged': '伪造操作号'}
_TABLES = {'Keep': '保留', 'Invert': '反转', 'Always': '恒真', 'Never': '恒假'}
_FORMATS = {'LocalLayout': '局部拼写恢复', 'Protected': '保护文字', 'Inline': '同行开头'}


def _scoped_gaps(rows):
    required = {'首号', '多块', '跳号', '重置', '组合', '环境', '多环境', '重复参数', '残头', '映射',
                '非法', '重复', '少键', '多键', '伪造', '保留', '反转', '恒真', '恒假', '恢复', '保护', '同行'}
    for row in rows:
        data = row['input']
        if '函数组' in data:
            groups = data['函数组']
            if len(groups) > 1 and all(0 in group for group in groups):
                required.discard('重置')
            elif groups == [[0]]:
                required.discard('首号')
            elif groups[0].count(0) > 1:
                required.discard('跳号' if 1 in groups[0][1:] else '多块')
        elif '参数组' in data:
            groups = data['参数组']
            if not data['开括']:
                required.discard('残头')
            elif any(len(set(g)) < len(g) for g in groups):
                required.discard('重复参数')
            elif data['环境']:
                required.discard('多环境' if len(groups) > 1 else '环境')
            elif len(groups) > 1:
                required.discard('组合')
        elif '新键' in data:
            keys = data['新键']
            if data['操作号'] != 1:
                required.discard('伪造')
            elif 0 in keys:
                required.discard('非法')
            elif len(set(keys)) < len(keys):
                required.discard('重复')
            elif len(keys) != len(data['实参']) + 1:
                required.discard('少键' if len(keys) <= len(data['实参']) else '多键')
            elif data['实参'] == [2, 1]:
                required.discard('映射')
        elif '假时' in data:
            required.discard((('恒假', '保留'), ('反转', '恒真'))[data['假时']][data['真时']])
        elif '行组' in data:
            lines = data['行组']
            if 9 in lines:
                required.discard('同行')
            elif 4 in lines:
                if (lines[:3] == [1, 3, 4] and '1⊕2' in row['expected']
                        and '"a+b"} // +' in row['expected']):
                    required.discard('保护')
            elif 2 in lines and 10 in lines and lines.index(2) < lines.index(7) < lines.index(10):
                required.discard('恢复')
    return sorted(required)


def _scoped_hits(rows, source, binding):
    lines = source.decode().splitlines()
    emit = lines.index("        yield use, f'__块{index}'") + 1
    skip = lines.index('            index += 1', lines.index('        while f\'__块{index}\' in names:')) + 1
    markers = {'Syntax': 'return Syntax(Span(source, start, token.end_pos), head)',
               'Language': 'return Syntax(Span(source, start, token.end_pos), head)',
               'Environments': '读法声明头有误', 'Duplicate': '重复的读法参数', 'Incomplete': '读法声明头不完整',
               'Named': 'value=replace(call, keys=keys', 'Forged': '块展开映射与原文不一致',
               'Invert': 'test = Not(', 'Keep': 'return Program(', 'Always': 'test = Binary(', 'Never': 'test = Binary(',
               'Inline': 'align(restore)', 'LocalLayout': 'align(line + 1)', 'Protected': 'return tuple(tokens)'}
    for row in rows:
        hits = set(row['hits'])
        if max(hits) > len(lines):
            raise ValueError('交接或展开命中越界')
        row.pop('missing_branch', None)
        if row['case'] not in _NAMES:
            marker = markers.get(row['case'], 'invalid_block_rule')
            observed = {lines[n - 1].strip() for n in hits}
            if row['case'] in _TABLES and ('return Program(' not in observed or not any(
                    s.startswith('if function and (blocks or') for s in observed)):
                raise ValueError('未观察到条件展开的决策和程序输出')
            if not any(marker in line for line in observed):
                if row['case'] not in _TABLES or row['actual'] == row['expected']:
                    raise ValueError(f"{row['case']} 未命中 {marker}")
                row['missing_branch'] = marker
        elif emit not in hits:
            raise ValueError('未命中块操作名分配')
        elif row['actual'] == row['expected']:
            groups = [list(map(int, part.split(','))) for part in row['expected'].split(';')]
            skipped = any(numbers != list(range(1, len(numbers) + 1)) for numbers in groups)
            if skipped != (skip in hits):
                raise ValueError('跳号证据不符')
        yield hits


READING = 'packages/sdk/amoeba_sdk/reading.py'


def _reading_gaps(rows):
    # Name-independent witnesses: removing both a case and its registration must leave a gap.
    required = {'常规', '单层切换', '嵌套恢复', '启用前', '退出后', '缺退出', '多余退出', '合并', '版本',
                '选择缺输入', '选择歧义', '读入缺输入', '读入歧义', '零进度', '异源', '越界', '选择越界'}
    for row in rows:
        tokens = row['input'].get('片段', [])
        if '各次' in row['input']:
            versions = row['input']['各次']
            changed = [{k for k in v if v[k] != versions[0][k]} for v in versions]
            if changed == [set(), {'选中'}, {'来源'}, {'初始'}, set()] and row['expected'] == '同,异,异,异,同':
                required.discard('版本')
            continue
        steps, stop, pending = row['expected'].split(';')
        if stop == 'ok':
            if '[1+2]' in steps:
                required.discard('合并')
            elif '减,减,加,加,出厂' in steps:
                required.discard('嵌套恢复')
            elif '加,加,出厂' in steps:
                required.discard('单层切换')
            elif steps == '出厂':
                required.discard('常规')
        elif stop == 'syntax_error':
            required.discard('退出后' if steps.endswith('加,加') else '启用前' if not steps else None)
        elif stop in ('missing_syntax_input', 'ambiguous_syntax'):
            position = int(pending) - 1
            marker = 5 if stop == 'ambiguous_syntax' else 4
            reason = '歧义' if marker == 5 else '缺输入'
            if 0 < position <= len(tokens) and tokens[position - 1] == marker:
                required.discard('选择' + reason)
            elif 0 <= position < len(tokens) and tokens[position] == marker + 3:
                required.discard('读入' + reason)
        elif stop == 'invalid reader range or no progress':
            required.discard({9: '零进度', 10: '异源', 11: '越界'}.get(tokens[0]))
        else:
            required.discard({'invalid selection diagnostic range': '选择越界', 'unexpected_leave': '多余退出',
                              'missing_leave': '缺退出'}.get(stop))
    return sorted(required)


def _reading_hits(rows, source, binding):
    lines = source.decode().splitlines()
    push, pop = 'stack.append((span, current))', '_, current = stack.pop()'
    expand, choice = 'parts.append(active.expand(item))', 'diagnostics.append(choice)'
    reject = 'diagnostics.append(item)'
    damaged = ("raise ValueError('invalid reader range",)
    required = {
        'ReaderMissing': (expand, reject), 'ReaderAmbiguous': (expand, reject),
        'NoProgress': damaged, 'WrongSource': damaged, 'Overrun': damaged,
        'BadSelection': ("raise ValueError('invalid selection",),
        'Merge': (expand, 'field.name: tuple('),
        'Versions': (push, pop, 'version = sha256('),
        'Plain': (expand,), 'Switch': (push, expand, pop), 'Nested': (push, expand, pop),
        'Early': (reject,), 'Late': (push, pop, reject),
        'Missing': (choice,), 'Ambiguous': (choice,),
        'ExtraLeave': ("diagnostics.append(Diagnostic(span, 'unexpected_leave'",),
        'Unclosed': (push, "diagnostics.extend(Diagnostic(head, 'missing_leave'"),
    }
    for row in rows:
        hits = set(row['hits'])
        if max(hits) > len(lines):
            raise ValueError('读法命中越界')
        for statement in required[row['case']]:
            line, = [i for i, value in enumerate(lines, 1) if value.strip().startswith(statement)]
            if line not in hits:
                raise ValueError(f"{row['case']} 未命中 {statement}")
        pending = [i for i, value in enumerate(lines, 1) if value.strip().startswith('pending = Span(')]
        if row['case'] in ('Missing', 'Ambiguous', 'ReaderMissing', 'ReaderAmbiguous'):
            expected = pending[0 if row['case'].startswith('Reader') else 1]
            if hits.intersection(pending) != {expected}:
                raise ValueError('未决起点不是对应的读入或选择分支')
        yield hits


TRANSFORM = 'packages/cli/amoeba_language.py'


_RETRIES = {'First': '首次成功', 'Retry': '超时后拒绝', 'Exhaust': '耗尽', 'Zero': '零预算',
            'Swap': '交换', 'Copy': '复制', 'Lost': '丢块'}
_SELECTIONS = {'Reselect': '嵌套恢复', 'Inactive': '定义不启用', 'LateRule': '后置定义', 'NoInput': '未读后文',
               'InputAdd': '显式加', 'InputSub': '显式减', 'Sealed': '封闭条件', 'EnvironmentIf': '具名环境',
               'ByName': '按名', 'ByAlias': '文件别名', 'PrivateRule': '私有规则', 'Helper': '已读助手',
               'LateHelper': '后置助手', 'DuplicateHelper': '歧义助手', 'PreferredClash': '首选冲突',
               'PreferredDistinct': '不同首选'}
_NAMED = {'Forward': '正序', 'Reverse': '反序', 'Reorder': '错序', 'UnknownKey': '陌生键',
          'DuplicateKey': '重复键', 'MissingKey': '缺键'}


def _transform_gaps(rows):
    # Require each distinct stimulus even if its example and registration disappear together.
    trials = {(tuple(r['input'].get('片段', ())), r['input'].get('选择')) for r in rows}
    keys = {(tuple(r['input'].get('书写', ())), tuple(r['input'].get('引用序', ()))) for r in rows}
    retries = {(tuple(d['引用']), d['预算'], tuple(d['响应'])) for r in rows if '引用' in (d := r['input'])}
    required = [((1, 7, 10, 8, 10, 0, 10, 0), 0), ((1, 10), 0), ((7, 10, 0, 1), 0),
                *(((1, 9, 10, 0), i) for i in range(3)), ((11, 12, 14, 0), 0),
                ((1, 11, 14, 13, 7, 14, 0, 14, 0, 14), 0), ((2, 7, 10, 0), 0), ((3, 8, 10, 0), 0),
                ((4, 8, 10, 0), 0), ((5, 6, 7, 10, 0), 0), ((5, 7, 10, 0, 6), 0), ((5, 6, 6, 7, 10, 0), 0),
                ((1, 15, 10, 0), 0), ((1, 16, 10, 0), 0)]
    ordered = [((1, 2), (1, 2)), ((2, 1), (2, 1)), ((2, 1), (1, 2)), ((3, 1), (1, 2)),
               ((1, 1), (1, 2)), ((1,), (1, 2))]
    budgets = [((1, 2), 3, (1, 0, 2)), ((1, 2), 3, (0, 0, 2, 1)), ((1, 2), 3, (0, 0, 0, 0, 1)),
               ((1, 2), 0, (0, 1)), ((2, 1), 3, (0, 1)), ((1, 1), 3, (0, 1)), ((1,), 3, (0, 1))]
    return [label for labels, wanted, seen in ((_SELECTIONS, required, trials), (_NAMED, ordered, keys),
                                                (_RETRIES, budgets, retries))
            for label, item in zip(labels.values(), wanted, strict=True) if item not in seen]


def _transform_hits(rows, source, binding):
    lines = source.decode().splitlines()
    evaluate, = [n for n, line in enumerate(lines, 1) if 'collect_references=True' in line]
    success = lines.index('    return fn.span, tuple(result)') + 1
    reject, = [n for n, line in enumerate(lines, 1) if '块变换须按书写顺序' in line]
    for row in rows:
        hits = set(row['hits'])
        if max(hits) > len(lines):
            raise ValueError('宿主命中越界')
        observed = {lines[n - 1].strip() for n in hits}
        case = row['case']
        if case in _SELECTIONS:
            marker = {'LateRule': '此前没有定义读法函数', 'NoInput': '缺少显式读法输入：{value.name}',
                      'Sealed': 'return resolved', 'PrivateRule': "'private_name'", 'DuplicateHelper': '有多个定义',
                      'LateHelper': 'missing[declaration.span]', 'PreferredClash': 'return preferred',
                      'Inactive': 'return read_scoped('}.get(case, 'return Selection(')
            selected = any(line.startswith('return Selection(') for line in observed)
            count = row.get('selections')
            expected = sum(n in (7, 8, 9, 13, 16) for n in row['input']['片段']) if ';ok;' in row['expected'] else 0
            callbacks = row.get('callbacks')
            condition = "rules.append(Rule('if', tuple(table), span))" in observed
            if (type(callbacks) is not int or callbacks != (0 if case == 'Inactive' else expected or 1)
                    or bool(callbacks) != ('names = defaultdict(list)' in observed)
                    or type(count) is not int or count != expected or selected != bool(count)
                    or not any(marker in line for line in observed)
                    or condition != (case in ('EnvironmentIf', 'Sealed'))
                    or (case == 'Inactive' and ('if type(inputs) is not dict:' not in observed
                                               or json.dumps(row.get('inactive')) != json.dumps(['数学', 0, 42, 57, 58])))):
                raise ValueError(f'{case} 未命中宿主选择结论')
            for item, required in ((2, 'load_rule(imp,'), (3, 'load_rule(imp,'), (4, 'load_rule(imp,'),
                                   (9, 'inputs[value.name]' if case != 'NoInput' else 'value.name not in inputs'),
                                   (5, 'lookup(name, declaration.span)')):
                if item in row['input']['片段'] and not any(required in line for line in observed):
                    raise ValueError(f'{case} 缺选择依据')
        elif case in ('UnknownKey', 'DuplicateKey', 'MissingKey'):
            if evaluate in hits or not any('return error(' in line and row['actual'] in line for line in observed):
                raise ValueError(f'{case} 缺键检查')
        else:
            terminal = reject if row['actual'] == 'invalid_syntax_rule' else success
            if evaluate not in hits or hits & {success, reject} != {terminal}:
                raise ValueError(f"{case} 块变换未命中引用检查或结论不符")
        yield hits


_PROPAGATION = {'Success': '成功后备', 'Failure': '原值失败', 'Both': '首错优先', 'Retarget': '改绑接收者'}
_GUARDS = {'SamePlain': '原值展开', 'ConvertFailure': '转换一次', 'ConvertSuccess': '成功不转换',
           'PlainSame': '原值缩写', 'PlainConvert': '转换缩写', 'PlainSuccess': '显式成功',
           'SameMismatch': '拒绝增加转换', 'ConvertMismatch': '拒绝去掉转换',
           'PlainSuffix': '普通模式拒绝后缀', 'BareQuestion': '裸问号'}


def _question_gaps(rows):
    receivers, guards = set(), set()
    for row in rows:
        data = row['input']
        if '改绑' in data:
            receivers.add((data['result']['failed'], data['fallback']['failed'], data['改绑']))
        else:
            guards.add((data['读法'], data['句形'], data['写法'], data['失败']))
    bindings = [(False, False, False), (True, False, False), (True, True, False), (True, False, True)]
    modes = [(1, 0, 0, True), (2, 0, 0, True), (2, 0, 0, False), (0, 1, 1, True), (0, 2, 2, True),
             (0, 2, 2, False), (0, 1, 2, True), (0, 2, 1, True), (0, 0, 0, False), (2, 3, 0, False)]
    return [label for labels, required, seen in ((_PROPAGATION, bindings, receivers), (_GUARDS, modes, guards))
            for label, item in zip(labels.values(), required, strict=True) if item not in seen]


def _question_hits(rows, source, binding):
    lines = [text.strip() for text in source.decode().splitlines()]
    python = 'suffixes[start] = site' in lines
    markers = (('suffixes[start] = site', 'return If(location,', "value = Call(location, 'convert'",
                "value = Call(span(expr), 'convert'", "return [f'    {p}?']", 'raise Unsupported(item.span, \'个人模式',
                'raise Unsupported(site, \'问号仅用于', "return [f'    if {p}.failed:") if python else
               ("put('.failed', *m.span())", 'return If(span, restore(', "put('convert', *m.span())",
                "put('convert', *m.span(2))", "lines.append(f'    {name}?;')", 'raise Unsupported(stmt.span, \'失败返回',
                'raise Unsupported(Span(source, pos, pos + ', "put('.failed', m.end(1)"))
    for row in rows:
        hits = set(row['hits'])
        if max(hits) > len(lines):
            raise ValueError('问号命中越界')
        data = row['input']
        reject = row['case'] in ('PlainSuffix', 'BareQuestion')
        mismatch = row['case'] in ('SameMismatch', 'ConvertMismatch')
        convert = data.get('句形') == 2 or (data.get('读法') == 2 and not reject)
        short = not reject and not mismatch
        expanded = '读法' in data and not reject
        writer = row.get('writer_hits', [])
        if (not isinstance(writer, list) or any(type(n) is not int or n not in hits for n in writer)
                or writer != sorted(set(writer)) or bool(writer) != expanded):
            raise ValueError(f"{row['case']} 写出命中缺失或不属于本次采集")
        if expanded:
            explicit = "return [f'    if {p}.failed:" if python else "lines.append(f'    if ({name}.failed)"
            directions = tuple(any(lines[n - 1].startswith(m) for n in writer) for m in (explicit, markers[4], markers[5]))
            if directions != (not data['写法'], short and bool(data['写法']), mismatch):
                raise ValueError(f"{row['case']} 写出未命中目标分支")
        expected = (short, not reject, short and convert, expanded and convert,
                    short and bool(data.get('写法')), mismatch, reject,
                    expanded and (not python or data['写法'] == 0))
        observed = tuple(any(lines[n - 1].startswith(marker) for n in hits) for marker in markers)
        if observed != expected:
            raise ValueError(f"{row['case']} 问号读入、转换或回写分支不符：{observed}")
        yield hits


_READING_CASES = {
    'Plain': '普通声明', 'Switch': '显式交接', 'Nested': '嵌套恢复', 'Early': '提前拒绝', 'Late': '退出后拒绝',
    'Missing': '选择缺输入', 'Ambiguous': '选择歧义', 'ExtraLeave': '多余退出', 'Unclosed': '缺退出',
    'ReaderMissing': '片段缺输入', 'ReaderAmbiguous': '片段歧义', 'NoProgress': '零进度',
    'WrongSource': '错源', 'Overrun': '越界', 'BadSelection': '选择范围越界', 'Merge': '声明合并',
    'Versions': '版本稳定、变更和恢复',
}


PROJECT_READER = 'packages/cli/amoeba_cli.py'
_PROJECT = {'Local': '无导入', 'Named': '按名', 'Alias': '别名', 'Late': '后置导入', 'BareAlias': '别名缺成员',
            'Helper': '跨文件助手', 'UnusedBackEdge': '未用回边', 'BackEdge': '回读入口', 'TwoImports': '导入冲突',
            'MixedSites': '声明与导入冲突', 'Shadow': '公开函数遮蔽', 'Private': '私有助手', 'Variable': '运行变量'}


def _project_hits(rows, source, binding):
    lines = source.decode().splitlines()
    markers = ('reading = read_module(read(entry)', 'return reading', 'return replace(reading, program=',
               'program, errors, texts = _read_program(path, path, member', 'return not header.diagnostics',
               "raise ValueError('读法不能通过导入", "return program, (Diagnostic(item.span, 'ambiguous_syntax'")
    for row in rows:
        case = row['case']
        hits = set(row['hits'])
        if max(hits) > len(lines):
            raise ValueError('读法加载命中越界')
        load = case not in ('Local', 'Late', 'BareAlias')
        header = case in ('Helper', 'Shadow', 'Private', 'Variable')
        merged = case in ('Named', 'Alias', 'Helper', 'UnusedBackEdge', 'Shadow')
        files = ['主.al', '库.al', '甲.al'][:1 + load + header]
        expected = (True, not merged, merged, load, header, case == 'BackEdge', case in ('TwoImports', 'MixedSites'))
        observed = tuple(any(lines[n - 1].strip().startswith(m) for n in hits) for m in markers)
        if observed != expected or row.get('files') != files:
            raise ValueError(f'{case} 读法加载路径或文件读取次序不符')
        yield hits


BINDING = 'packages/core/amoeba_core/__init__.py'
_BINDINGS = {'Forward': '前向函数', 'Local': '局部遮蔽', 'Parameter': '形参遮蔽', 'Dynamic': '动态调用',
             'DynamicDuplicate': '动态重键', 'UndefinedName': '未定义名', 'UndefinedCall': '未定义调用',
             'Ordered': '顺序键', 'Reversed': '倒序键', 'Wrong': '错键', 'Duplicate': '重键',
             'Missing': '缺键', 'Empty': '空调用', 'Shifted': '非 BMP 前缀', 'RepeatedWrong': '重复错键'}


_CROSS = {'NamedRead': '按名读取', 'NamedCall': '按名调用', 'AliasCall': '别名调用', 'AliasRead': '别名读函数',
          'PrivateNamed': '私有导入', 'PrivateCall': '私有调用', 'PrivateRead': '私有字段',
          'NamedParameter': '形参遮蔽导入', 'NamedLocal': '局部遮蔽导入', 'AliasParameter': '形参遮蔽别名',
          'AliasLocal': '局部遮蔽别名', 'ThirdNamed': '同名异源', 'ThirdAlias': '别名异源',
          'IndirectNamed': '按名不转导入', 'IndirectAlias': '别名不转导入', 'DuplicateNamed': '重名导入',
          'DuplicateAlias': '重复别名', 'MissingFile': '缺文件', 'MissingExport': '缺声明', 'RetryNamed': '拒后再导入'}


def _binding_hits(rows, source, binding):
    lines = source.decode().splitlines()
    targets = ('fn.span', 'scope[name].span', 'target.span', 'params[key.name].span')
    for row in rows:
        hits = set(row['hits'])
        if max(hits) > len(lines):
            raise ValueError('绑定命中越界')
        observed = [lines[n - 1].strip() for n in hits]
        data = row['input']
        row.pop('missing_branch', None)
        cross = '导入' in data
        origin = data.get('来源')
        use = data.get('使用')
        call = use in (2, 3) if cross else bool(data['调用'])
        shadow = bool(data['遮蔽']) if cross else origin in (2, 3)
        local = data['遮蔽'] == 2 if cross else origin == 2
        route = {'key = (imp.span.source, imp.name.name)': cross,
                 'scope[name] = node.target': local, 'if node.name in scope:': not call and use != 4,
                 'source = aliases.get((node.span.source, head))': use == 4,
                 'local_use(node, head, scope)': call and shadow,
                 'target, effect = resolve(node)': call and not shadow,
                 'bind_call(node, target or effect)': call,
                 "member = member.partition('.')[0]": use == 3 and not shadow}
        if any((line in observed) != needed for line, needed in route.items()):
            raise ValueError(f"{row['case']} 缺匹配的名字解析路径")
        if cross:
            imports = data['导入']
            # Check the decision separately from the diagnostic it produced.
            if ('elif imp.qualified:' in observed) != (5 not in imports):
                raise ValueError(f"{row['case']} 导入目标查找分支不符")
            sites = {"imp.span, 'unresolved_import', imp.path": 'unresolved_import:./缺.al@',
                     "imp.name.span, 'unresolved_import', imp.name.name": 'unresolved_import:函@',
                     "imp.name.span, 'private_name', imp.name.name": 'private_name:函@',
                     "node.span, 'private_name', node.name": 'private_name:库.函@' if call else None,
                     "node.span, 'private_name', ref": 'private_name:库.函@' if not call else None}
            for site, label in sites.items():
                present = any(f'Diagnostic({site})' in line for line in observed)
                if present and (not label or label not in row['actual']):
                    raise ValueError(f"{row['case']} 导入或使用处诊断位置分支不符")
                if label and label in row['expected'] and not present:
                    if not _different(row):
                        raise ValueError(f"{row['case']} 缺导入或使用处诊断位置")
                    row['missing_branch'] = site
            alias = any(i in (3, 4) for i in imports)
            named = 2 in imports or (1 in imports and data['库'] == 1) or data['库'] == 3
            if (('aliases[key] = imp.target' in observed) != alias
                    or ('bindings.append((imp.name.span, target.span))' in observed) != named):
                raise ValueError(f"{row['case']} 导入绑定来源不符")
            expected = (use == 1 and not shadow and named, shadow,
                        call and not shadow and '->' in row['expected'], False)
        else:
            expected = (origin == 1 and not call, shadow, origin == 1 and call,
                        origin == 1 and any(key in (1, 2) for key in data['键']))
        bound = tuple(any(line.startswith(('bindings.append((node.span,', 'bindings.append((key.span,'))
                          and line.endswith(f', {target}))')
                          for line in observed) for target in targets)
        errors = {item.partition(':')[0] for item in row['expected'].split(';') if ':' in item}
        diagnostics = {line.split("'", 2)[1] for line in observed
                       if line.startswith('diagnostics.append(Diagnostic(') and "'" in line}
        if bound != expected or errors != diagnostics:
            changed_key = (expected[-1] and not bound[-1] and expected[:3] == bound[:3] and errors == diagnostics
                           and any(line.startswith('bindings.append((key.span,') for line in observed))
            if not changed_key and not _different(row):
                raise ValueError(f"{row['case']} 绑定目标或诊断分支不符")
            row['missing_branch'] = '绑定目标或诊断分支'
        yield hits


PROBES = {
    BINDING: Probe('binding', ('self/binding.al', 'self/binding_cases.json', 'tests/integration/test_binding_model.py'),
                   (*_BINDINGS, *_CROSS), str, '单文件与跨文件绑定、具名键和诊断位置', '绑定', _binding_hits,
                   'self/binding_cases.json', requirements=_BINDINGS | _CROSS, algorithms=dict.fromkeys(_CROSS, '跨文件绑定')),
    PROJECT_READER: Probe('project_reader', ('self/project_reader.al', 'self/project_reader_cases.json',
                                             'tests/integration/test_project_reader_model.py'),
                          tuple(_PROJECT), str, '项目读法：依赖、冲突与遮蔽', '项目读法', _project_hits,
                          'self/project_reader_cases.json', requirements=_PROJECT),
    **{f'examples/dialects/personal_{lang}.py': Probe(
        'question_' + lang, ('self/question.al', 'self/question_cases.json', 'tests/toolchain/dialects/test_semantics.py',
                             'tests/integration/test_question_model.py'),
        (*_PROPAGATION, *_GUARDS), str, f'{lang} 问号：接收者、转换、注释和双向回写',
        '传播', _question_hits, 'self/question_cases.json', dialect=lang,
        algorithms=dict.fromkeys(_GUARDS, '守卫'), requirements=_PROPAGATION | _GUARDS,
        uncovered=_question_gaps) for lang in ('python', 'c')},
    TRANSFORM: Probe('transform', ('self/transform.al', 'self/transform_cases.json', 'examples/language/retry.al',
                                   'examples/language/operation.al', 'tests/integration/test_transform_model.py',
                                   'tests/integration/test_named_transform.py'),
                     (*_RETRIES, *_SELECTIONS, *_NAMED), str,
                     '宿主读法选择、依赖、具名传参与重试', '块引用', _transform_hits, 'self/transform_cases.json',
                     requirements=_RETRIES | _SELECTIONS | _NAMED, uncovered=_transform_gaps,
                     algorithms=dict.fromkeys(_SELECTIONS, '选择读法') | dict.fromkeys(_NAMED, '具名引用')),
    READING: Probe('reading', ('self/reading.al', 'self/reading_cases.json', 'tests/integration/test_reading_versions.py',
                               'tests/integration/test_reading_model.py'), tuple(_READING_CASES),
                   str, '有限读法栈、未决、坏范围、声明合并与版本复核', '读法栈', _reading_hits,
                   'self/reading_cases.json', requirements=_READING_CASES, algorithms={'Versions': '版本判同'},
                   uncovered=_reading_gaps),
    SCOPED: Probe(
        'scoped', ('self/scoped.al', 'self/scoped_cases.json', 'tests/integration/test_scoped_model.py',
                   'tests/toolchain/inventory/layout_sample.py'),
        (*_NAMES, *_HEADERS, *_MAPPING, *_TABLES, *_FORMATS), str, '交接头、块映射、条件与局部排印',
        '分配操作', _scoped_hits, 'self/scoped_cases.json', uncovered=_scoped_gaps,
        requirements=_NAMES | _HEADERS | _MAPPING | _TABLES | _FORMATS,
        algorithms=dict.fromkeys(_HEADERS, '交接头') | dict.fromkeys(_MAPPING, '块映射')
        | dict.fromkeys(_TABLES, '条件替换') | dict.fromkeys(_FORMATS, '局部排印')),
    BLOCKS: Probe(
        'blocks', ('self/blocks.al', 'self/blocks_cases.json', 'tests/integration/test_blocks_model.py', SCOPED),
        (*_CAPTURE, *_EDITS, *_INTERVALS), str, '一层捕获、两块编辑和双函数的返回结构投影',
        '回退', _block_hits, 'self/blocks_cases.json', requirements=_CAPTURE | _EDITS | _INTERVALS,
        algorithms=dict.fromkeys(_EDITS, '编辑块') | dict.fromkeys(_INTERVALS, '核对编辑'), uncovered=_block_gaps),
    RULES: Probe('rules', ('self/rules.al', 'self/rules_cases.json', 'tests/integration/test_rules_model.py'),
                 tuple(_RULES), str, '三键域内的选择身份、冲突与输入拒绝；不含前端激活或任意规则值',
                 '组合规则', _rule_hits, 'self/rules_cases.json', requirements=_RULES, uncovered=_rule_gaps),
    FRONTEND: Probe(
        'fragment', ('self/fragment.al', 'self/fragment_cases.json', 'tests/integration/test_fragment_model.py',
                     'tests/toolchain/inventory/fragment_sample.py'),
        (*_FRAGMENTS, *_IMPORTS, *_DECLS), int, '片段、受保护词、错误恢复、导入、声明、步骤与诊断',
        '片段终点', _fragment_hits, 'self/fragment_cases.json', requirements=_FRAGMENTS | _IMPORTS | _DECLS,
        uncovered=_fragment_gaps, algorithms=dict.fromkeys(_IMPORTS, '导入形式') | {'Declarations': '声明数',
        'Headings': '分组数', 'InnerSteps': '分组数', 'Positional': '诊断类', 'RepeatedKey': '诊断类', 'Receiver': '诊断类'}),
    CURSOR: Probe('cursor', MATERIALS, ('R1', 'R5'), int, '响应游标', '试跑', _cursor_hits, CASES, locations=True),
    INDENT: Probe('indent', ('self/indent.al', 'self/indent_cases.json', 'tests/integration/test_indent_model.py'),
                  (*_LAYOUT, *_OPERATORS), bool, '单层嵌套缩进与派生操作符续读', '严格延长', _indent_hits,
                  'self/indent_cases.json', requirements=_LAYOUT | _OPERATORS, uncovered=_indent_gaps,
                  algorithms=dict.fromkeys(_OPERATORS, '继续读')),
    VERDICT: Probe('verdict', ('self/verdict.al', 'self/verdict_cases.json', 'tests/integration/test_verdict_model.py'),
                   ('Same', 'Common', 'Model', 'Actual', 'Both', 'Missing'), str, '三方偏差归类', '判同', _verdict_hits,
                   'self/verdict_cases.json'),
}


def _check_hits(module, rows, source, binding=None):
    required = PROBES[module].hits(rows, source, binding)
    for row, wanted in zip(rows, required, strict=True):
        hits = row['hits']
        if len(hits) != len(wanted) or set(hits) != wanted:
            raise ValueError(f"{row['case']} 命中与观察点不符")


def _verdict(case):
    if any(key not in case for key in ('model', 'actual', 'expected')):
        return '缺证'
    model, actual, expected = (case[key] for key in ('model', 'actual', 'expected'))
    if model == actual:
        return '一致' if actual == expected else '共同错误'
    if actual == expected:
        return '模型偏差'
    return '实现偏差' if model == expected else '双方分别偏差'


def _cursor(build, report):
    binding = inspect(build / NOTES, (build / CURSOR).parent, model=build / MODEL)
    if not binding['regions'] or any(r['sha256'] != report['modules'][CURSOR]['source'] for r in binding['regions']):
        raise ValueError('游标选区与本次清点不符')
    return binding


def _check_model(info, probe):
    # These fixtures must return a bound call, not a precomputed answer per case.
    if info.program.imports or info.holes:
        raise ValueError('局部模型有外部依赖或未完成分支')
    functions = {fn.name: fn for fn in info.program.functions}
    for case in probe.cases:
        target = (probe.algorithms or {}).get(case, probe.algorithm)
        algorithm = functions.get(target)
        if (algorithm is None or any(isinstance(n, Return) for n in algorithm.body[:-1])
                or not any(isinstance(n, (For, If, While)) for n in algorithm.body)):
            raise ValueError(f'{target} 缺少决策过程')
        fn = functions.get(case)
        if (fn is None or not fn.body or not isinstance(fn.body[-1], Return)
                or any(not isinstance(n, Assign) for n in fn.body[:-1])):
            raise ValueError(f'{case} 缺少模型返回')
        call = fn.body[-1].value
        if not isinstance(call, Call) or not any(s.call is call and s.target is algorithm for s in info.calls):
            raise ValueError(f'{case} 未返回 {target} 的计算结果')


def _flow(build, module):
    materials, cases = PROBES[module].materials, PROBES[module].cases
    raw = (build / materials[0]).read_bytes()
    program, errors = parse(raw.decode(), materials[0])
    if errors:
        raise ValueError(errors)
    info = analyze(program, Environment(sha256(raw).hexdigest()))
    if info.diagnostics:
        raise ValueError(info.diagnostics)
    _check_model(info, PROBES[module])
    # For a shared algorithm, draw its body once rather than repeating it for every input.
    probe = PROBES[module]
    entries = tuple(dict.fromkeys((probe.algorithm, *(probe.algorithms or {}).values()))) if probe.requirements else cases
    return program_flow(info, entries)


def _pages(graph, version, relation, labels, kinds, modules, groups=None):
    from amoeba_mermaid.pages import render_page

    view = project(graph, version=version, relation=relation)
    for n, page in enumerate(paginate(view, groups=groups), 1):
        numbers = sorted({modules[v.id] for v in page.graph.vertices})
        yield f'### {relation}-{n}'
        yield '本页模块：' + ' / '.join(f'[M{i}](#m{i})' for i in numbers)
        yield '```mermaid\n' + render_page(page.graph, labels=labels, edge_labels=dict(enumerate(kinds))) + '```'


def _file(path):
    return f'[{path}]({quote(path)})'


def _cursor_details(binding):
    yield '局部模型：只核响应游标，不覆盖模拟器其余行为。'
    yield ' · '.join(map(_file, MATERIALS))
    yield 'R1、R5 和故意重复登记的副本见检查日志。以下为 UTF-8 字节半开位置，不表示真实命中。'
    regions = {r['id']: r for r in binding['regions']}
    for link in binding['links']:
        targets = [regions[key] for key in link['regions']]
        yield (f"{link['definition']} [{link['start']}, {link['end']}) → "
               + '、'.join(f"{r['id']} [{r['start']}, {r['end']})" for r in targets))


def _review_records(root, build, report, modules, *, evidence=None):
    fresh = (json.dumps(report, ensure_ascii=False, sort_keys=True) + '\n').encode()
    records, gaps, flows, bindings = {}, {}, {}, {}
    for module in modules:
        probe = PROBES[module]
        try:
            rows = _records(root, build, report, fresh, module, evidence=evidence)
            location = _cursor(build, report) if probe.locations else None
            if module == BLOCKS:
                peer = _read(build, SCOPED)
                reject, = [i for i, text in enumerate(peer.decode().splitlines(), 1)
                           if text.strip() == "raise ValueError('块展开映射与原文不一致')"]
                location = {'module': SCOPED, 'sha256': sha256(peer).hexdigest(), 'line': reject}
            missing = [f"{r['case']} {r['gap']}" for r in rows if 'gap' in r]
            rows = [r for r in rows if 'gap' not in r]
            if not rows:
                raise ValueError('；'.join(missing))
            source = _read(build, module)
            if module == BINDING:
                valid = []
                for row in rows:
                    try:
                        _check_hits(module, [row], source, location)
                    except ValueError as error:
                        missing.append(f"{row['case']}：{error}")
                    else:
                        valid.append(row)
                rows = valid
                if not rows:
                    raise ValueError('；'.join(missing))
            else:
                _check_hits(module, rows, source, location)
            if location is not None:
                bindings[module] = location
            flows[module] = _flow(build, module)
            missing.extend(f"{r['case']} 未命中 {r['missing_branch']}" for r in rows if 'missing_branch' in r)
            if missing:
                gaps[module] = '；'.join(missing)
            records[module] = rows
        except (OSError, ValueError, LookupError) as error:
            gaps[module] = str(error)
    return records, gaps, flows, bindings


def _summary(paths, records, gaps):
    if not paths or len(set(paths)) != len(paths):
        raise ValueError('模块清单为空、重复或不全')
    if not set(PROBES).issubset(paths) or (records.keys() | gaps.keys()) - PROBES.keys():
        raise ValueError('模块身份或检查结果冲突')
    states = {}
    for path in paths:
        if path not in PROBES:
            states[path] = 'missing'
        elif path in gaps:
            states[path] = 'counterexample' if any(_different(r) for r in records.get(path, ())) else 'invalid'
        elif [r['case'] for r in records.get(path, ())] != list(PROBES[path].cases):
            states[path] = 'skipped'
        elif any(_different(r) for r in records[path]):
            states[path] = 'counterexample'
        elif PROBES[path].uncovered and not PROBES[path].uncovered(records[path]):
            states[path] = 'checked'
        else:
            states[path] = 'partial'
    return states


def _checked(root, build, dialects):
    report = inventory(root, build, dialects)
    fresh = json.dumps(report, ensure_ascii=False, sort_keys=True) + '\n'
    if report['issues'] or fresh.encode() != _read(build, 'inventory.json'):
        raise ValueError('清点有缺口或版本已改变，请先重新清点')
    return report


def _reading_scope(report, records):
    remaining = {
        FRONTEND: '完整语法组合、所有诊断与类降级分支、任意损坏输入的恢复',
        INDENT: '更深嵌套、任意续行组合、跨段排印和一般词法扩展',
        BLOCKS: '多层嵌套、任意表达式及跨文件闭包的完整文本复原',
        SCOPED: '任意多组件、全体词法组合、跨文件读法传播与非局部排印',
        READING: '任意插件的行为、所有错误组合和跨版本持久化',
        RULES: '三键域之外、多项同时非法、任意规则值',
        PROJECT_READER: '任意多级依赖及输入组合；命令分派、诊断输出与其他 CLI 行为另核',
        TRANSFORM: '任意闭包、循环依赖及所有非法读法配置',
        'examples/dialects/personal_python.py': '任意 Python 词法、注释及宿主名字冲突组合',
        'examples/dialects/personal_c.py': '任意 C 派生映射、注释及宿主名字冲突组合',
    }
    for path, item in report['modules'].items():
        reader = any(group in ('amoeba.parsers', 'amoeba.readers', 'amoeba.derived') for group, *_ in item['entries'])
        if reader or path in remaining or item.get('distribution') == 'amoeba-frontend':
            yield path, {'cases': [row['case'] for row in records.get(path, ())],
                         'scope': PROBES[path].scope if path in PROBES else item['role'],
                         'remaining': remaining.get(path, '尚未拆分读入行为')}


def coverage(root, build, dialects):
    report = _checked(root, build, dialects)
    records, gaps, _, _ = _review_records(root, build, report, PROBES)
    states = _summary(sorted(report['modules']), records, gaps)
    return {'version': report['version'], 'total': len(states), 'modules': states, 'issues': gaps,
            'reading': dict(_reading_scope(report, records)),
            'uncovered': {p: probe.uncovered(records.get(p, [])) for p, probe in PROBES.items() if probe.uncovered},
            'requirements': {p: probe.requirements for p, probe in PROBES.items() if probe.requirements},
            'cases': records, 'counts': dict(Counter(states.values()))}


def index(root: Path, build: Path, dialects: Path, *, at=None, failures=None):
    report = _checked(root, build, dialects)
    graph, paths, kinds = dependencies(root, report)
    reverse = {path: {path} for path in paths}
    for module, probe in PROBES.items():
        for material in (*probe.materials, probe.name + '.json'):
            reverse.setdefault(material, set()).add(module)
    reverse['joint/bin/amoeba'] = {'generated:bin/amoeba'}
    if at is not None and at not in reverse:
        raise ValueError(f'没有对应的模块或材料：{at}')
    selected = [m for m in PROBES if at is None or m in reverse[at]]
    records, gaps, flows, bindings = _review_records(root, build, report, selected)
    if at is not None and gaps and not records and len(reverse[at]) == 1:
        raise ValueError(next(iter(gaps.values())))
    states = _summary(paths, records, gaps)
    differences = {p for p in records if states[p] == 'counterexample'}
    if failures is not None:
        failures.update(differences, gaps)
    version = report['version']
    yield '# Amoeba 自查'
    yield f"[清点](inventory.json) `{version}` · {len(paths)} 个模块。导航不能代替行为验收。"
    if at is None:
        checked = sum(state == 'checked' for state in states.values())
        yield f'有效记录 {len(records)} 件，其中必查项相符 {checked} 件，偏差 {len(differences)} 件，缺失或失效 {len(paths) - len(records)} 件。未通过逐模块验收。'
        yield '## 读入、规则与展开'
        for path, detail in _reading_scope(report, records):
            i = paths.index(path)
            cases = '、'.join(detail['cases']) or '无有效记录'
            yield (f"[M{i}](#m{i}) {path} · {states[path]} · {detail['scope']}：{cases}。"
                   f"未核：{detail['remaining']}。")
        yield '## 组件'
        yield '按发行包或独立职责分组。箭头是静态依赖或可能选择，不是执行顺序。点号对应下方模块号。'
        rows = report['modules']
        groups = {i: rows[path].get('distribution', rows[path]['role']) for i, path in enumerate(paths)}
        labels = {i: f'M{i} {groups[i]} {Path(path).name}' for i, path in enumerate(paths)}
        yield from _pages(graph, version, 'dependencies', labels, kinds, range(len(paths)), groups)
        yield '## 流程'
        yield '以下为静态可能路径；动态调用保留未知，不是执行轨迹。'
        for module in records:
            number = paths.index(module)
            flow = flows[module]
            points = {i: f'{p.entry.name} · {p.definition.name} · {p.kind} {p.reason}'
                      for i, p in enumerate(flow.control_points)}
            yield from _pages(flow.control, flow.version, PROBES[module].name, points, flow.control_edges,
                              dict.fromkeys(points, number))
        yield '## 模块'
    for i, path in enumerate(paths):
        if at is not None and path not in reverse[at]:
            continue
        row = report['modules'][path]
        yield f'### M{i}'
        source = 'joint/bin/amoeba' if path == 'generated:bin/amoeba' else path
        yield _file(source) + ' · ' + row.get('distribution', row['role'])
        if at is None:
            yield '[组件](#组件)' + (f' · [流程](#{PROBES[path].name}-1)' if path in records else '')
        if path in records:
            probe = PROBES[path]
            if probe.locations:
                yield from _cursor_details(bindings[path])
            else:
                yield f'局部模型：{probe.scope}。' + ' · '.join(map(_file, probe.materials))
            yield _file(probe.name + '.json')
            if path in gaps:
                yield '分支缺口：' + gaps[path]
            for case in records[path]:
                values = [case[k] for k in ('model', 'actual', 'expected')]
                verdict = _verdict(case)
                if 'expected_span' in case:
                    if case['actual_span'] != case['expected_span']:
                        verdict = '实现位置偏差' if verdict == '一致' else verdict + '、实现位置偏差'
                    yield f"{case['case']} 位置 · 实测 {case['actual_span']} · 手算 {case['expected_span']}"
                if path == BLOCKS and case['actual'] == '块展开映射与原文不一致':
                    yield f"拒绝命中：{_file(SCOPED)} 第 {bindings[path]['line']} 行"
                title = (probe.requirements or {}).get(case['case'], '')
                yield f"{case['case']} {verdict} · {title} 模型、实测、手算：{values} · 命中行：{case['hits']}"
        elif path in gaps:
            yield '记录不可用：' + gaps[path]
        else:
            yield '待接入：模型、流程、输入和独立证据。'
        callers = impact(graph, paths, report, path)
        yield '可能受影响的入口（静态，未列出不表示不受影响）：'
        for entry, edges in sorted(callers.items()):
            route = [paths.index(entry), *(graph.edges[e].target for e in edges)]
            if at is not None:
                yield ' → '.join(paths[v] for v in route)
            else:
                yield ' → '.join(f'[M{v}](#m{v})' for v in route) + f' · {entry}'
        if not callers:
            yield '尚无可核的入口路径。'


def diagnose(root, build, dialects, at=None):
    """Fresh source-side candidates only. Do not consume any saved navigation or evidence."""
    report = inventory(root, build, dialects)
    graph, paths, _ = dependencies(root, report, diagnostic=True)
    if at is not None and at not in paths:
        raise ValueError(f'没有对应的模块：{at}')
    yield f"{report['status']} · {report['version']} · 未通过验收"
    yield '只列当前源码导入和声明的可能入口，不代表发行物一致或实际命中。'
    for issue in report['issues']:
        yield json.dumps(issue, ensure_ascii=False)
    for path in paths if at is None else (at,):
        row = report['modules'][path]
        owner = row.get('distribution') or row.get('role') or '归属未知'
        yield f"{path} · {owner} · {row['status']}"
        routes = impact(graph, paths, report, path)
        for entry, edges in sorted(routes.items()):
            yield ' → '.join([entry, *(paths[graph.edges[i].target] for i in edges)])
        if not routes:
            yield '入口未知'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build', type=Path)
    parser.add_argument('dialects', type=Path)
    parser.add_argument('--at', help='按清点路径或材料路径反查入口')
    parser.add_argument('--diagnose', action='store_true', help='重新清点并列出潜在影响，不读取旧证据')
    parser.add_argument('--coverage', action='store_true', help='按实际清点逐件核对；局部记录不能放行')
    args = parser.parse_args()
    try:
        if args.coverage:
            if args.diagnose or args.at is not None:
                parser.error('全量核对不能筛选或改为诊断')
            result = coverage(Path('.'), args.build, args.dialects)
            print(json.dumps(result, ensure_ascii=False, sort_keys=True))
            raise SystemExit(int(any(state != 'checked' for state in result['modules'].values())))
        if args.diagnose:
            print('\n'.join(diagnose(Path('.'), args.build, args.dialects, args.at)))
            raise SystemExit(1)
        failed = set()
        print('\n\n'.join(index(Path('.'), args.build, args.dialects, at=args.at, failures=failed)))
        if failed:
            raise SystemExit(1)
    except (OSError, ValueError, LookupError) as error:
        parser.error(str(error))
