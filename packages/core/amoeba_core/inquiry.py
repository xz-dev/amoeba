"""One question about a bound program. Comparing evidence never runs the program."""

from __future__ import annotations

from dataclasses import dataclass, fields, is_dataclass, replace

from amoeba_sdk import (
    Analysis,
    Binary,
    Call,
    Function,
    Graph,
    Hole,
    Literal,
    Name,
    Requirement,
    Return,
    Span,
    Unsupported,
)

from .simulation import InvalidResponse, Simulation, simulate


def _same(left, right):
    """Compare deep SDK trees without recursion or Python's True == 1 coercion."""
    left_graphs, right_graphs = {}, {}
    work = [(left, right)]
    while work:
        a, b = work.pop()
        if type(a) is not type(b):
            return False
        if isinstance(a, Graph):
            for x, y in ((a, b), (a.sources, b.sources)):
                if left_graphs.setdefault(id(x), len(left_graphs)) != right_graphs.setdefault(id(y), len(right_graphs)):
                    return False
        if a is b:
            continue
        if isinstance(a, tuple):
            if len(a) != len(b):
                return False
            work.extend(zip(a, b))
        elif is_dataclass(a):
            work.extend((getattr(a, f.name), getattr(b, f.name)) for f in fields(a))
        elif a != b:
            return False
    return True


@dataclass(frozen=True)
class Inquiry:
    dependencies: Analysis
    entry: str
    args: tuple[int | bool | Graph, ...] | None
    responses: tuple[str, ...]
    assumptions: tuple[str, ...]
    status: str
    location: Span | None
    basis: str
    gap: str | None
    next_step: str
    simulation: Simulation | None = None
    goal: str = 'value'
    lower_bound: int | None = None
    unchecked: tuple[Requirement, ...] = ()

    @property
    def question(self):
        if self.goal == 'positive':
            return f'{self.entry} 的返回值是否总大于 0？'
        if self.args is None:
            return f'{self.entry} 的模拟返回值（未请求运行）'
        names = {'T': 'timeout', 'S': 'success', 'D': 'denied'}
        responses = '、'.join(names.get(str(r), '无效') for r in self.responses) or '无'
        return f'{self.entry} 的模拟返回值（实参 {self.args!r}，响应 {responses}）'

    @property
    def supplements(self):
        return self.simulation.supplements if self.simulation else ()

    @property
    def version(self):
        return self.dependencies.environment.version

    def against(self, current: Analysis | Inquiry) -> Inquiry:
        """Check the same scenario on another analysis, or compare two questions."""
        changed = []
        if isinstance(current, Inquiry):
            for key in ('goal', 'entry', 'args', 'responses', 'assumptions', 'unchecked', 'supplements'):
                if not _same(getattr(self, key), getattr(current, key)):
                    changed.append(key)
            current = current.dependencies
        old = self.dependencies
        for key in ('version', 'externals', 'fields', 'effects'):
            if getattr(old.environment, key) != getattr(current.environment, key):
                changed.append(key)
        # Conservatively compare the entire supplied slice, including literal types.
        if not _same(old.program, current.program):
            changed.append('program')
        if old.diagnostics != current.diagnostics:
            changed.append('diagnostics')
        if not changed:
            return self
        return replace(self, status='stale', simulation=None, lower_bound=None,
                       gap='依赖变化：' + '、'.join(changed), next_step='在当前版本重新查询')


def inquire(analysis: Analysis, entry: str, *, args=None, responses=(), assumptions=(), on_input=None) -> Inquiry:
    """Omit args to inspect readiness. Supply () to evaluate a zero-argument entry.

    Assumptions describe the scope of the experiment; they never supply values.
    """
    args = None if args is None else tuple(args)
    responses = tuple(responses)
    assumptions = tuple(assumptions)

    def report(status, location, basis, gap, next_step, run=None):
        return Inquiry(analysis, entry, args, responses, assumptions, status, location,
                       basis, gap, next_step, run)

    if analysis.diagnostics:
        error = analysis.diagnostics[0]
        return report('error', error.span, error.message, error.code, '修正诊断后重新绑定')
    try:
        fn = analysis.definition(entry)
    except LookupError:
        return report('error', None, entry, 'unresolved_entry', '核对入口名称和根文件')
    if args is None:
        return report('not_computed', fn.span, '已定位入口，尚未运行', 'scenario', '提供入口实参并请求模拟')
    try:
        run = simulate(analysis, entry, args, responses, on_input=on_input)
    except Unsupported as error:
        return report('error', error.span, str(error), 'unsupported_requirement',
                      '选择能保留约束的目标，或显式限定为模型并检查未核项')
    except InvalidResponse as error:
        return report('error', fn.span, str(error), 'invalid_response',
                      f'修正第 {error.index} 项模拟响应后重算')
    if run.pending:
        return report('pending', run.pending.span, run.pending.function, run.pending.code,
                      '补全留空的定义后重算', run)
    if run.error:
        error = run.error
        if error.code == 'responses_exhausted':
            return report('missing', error.span, f'已消费 {len(run.events)} 项', error.code,
                          f'提供第 {run.next_request} 项模拟响应后重算', run)
        if error.code in ('step_limit', 'recursion_limit'):
            return report('pending', error.span, error.message, error.code, '检查终止条件和运行限额', run)
        return report('error', error.span, error.message, error.code, '检查实参和失败位置', run)
    return report('known', fn.span, '本次受控模拟的返回值和事件', None, '核对本场景的预期与观察', run)


def check_positive(analysis: Analysis, entry: str, *, total_nonnegative: Function | None = None,
                   model_only=False) -> Inquiry:
    """Check a direct call plus a positive integer, not general termination or purity."""
    q = replace(inquire(analysis, entry), goal='positive')
    if q.status == 'error':
        return q
    try:
        gaps = analysis.program.check_requirements('check_positive', model_only=model_only)
    except Unsupported as error:
        return replace(q, status='error', location=error.span, basis=str(error),
                       gap='unsupported_requirement', next_step='明确只查数值模型，或另行核对表示约束')
    q = replace(q, unchecked=gaps)
    fn = analysis.definition(entry)
    pending = replace(q, status='pending', basis='只检查留空操作直接返回后加正整数的形式',
                      gap='unsupported_expression', next_step='另查返回路径与算术界限')
    match fn.body:
        case (Return(value=Binary(left=Call() as call, operator='+', right=Literal(value=n))),):
            if type(n) is not int or n <= 0:
                return pending
        case _:
            return pending
    params = {p.name for p in fn.params}
    if not all(isinstance(arg, Name) and arg.name in params for arg in call.args):
        return pending
    try:
        target = analysis.callee(call)
    except Unsupported:
        return pending
    if target is None or len(target.body) != 1 or not isinstance(target.body[0], Hole):
        return pending
    if target is not total_nonnegative:
        return replace(pending, location=call.span, gap='missing_return_bound',
                       next_step=f'核实 {call.name} 是否总返回非负整数')
    assumptions = (f'{target.name} 对所传实参总返回非负整数', '按数学整数做加法')
    return replace(q, status='conditional', location=call.span, assumptions=assumptions,
                   basis=f'{call.name} 的返回值 ≥ 0，故 {entry} 的返回值 ≥ 0 + {n} > 0',
                   gap=None, lower_bound=n, next_step='核实返回假设；具体求值仍需本次返回值')
