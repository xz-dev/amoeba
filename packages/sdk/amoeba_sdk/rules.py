"""Resolve language rules at an activation site without evaluating their values."""

from dataclasses import dataclass

from amoeba_sdk import Diagnostic, Span


@dataclass(frozen=True)
class Rule:
    key: str
    value: object
    span: Span
    opened: bool = False
    override: bool = False

    def __post_init__(self):
        if not isinstance(self.key, str) or not self.key:
            raise ValueError('rule key must be a non-empty string')
        if type(self.opened) is not bool or type(self.override) is not bool:
            raise TypeError('opened and override must be booleans')


def _conflict(span: Span, code: str, reason: str, group: list[Rule]) -> Diagnostic:
    # An extension value can implement __repr__; reporting a conflict must not invoke it.
    sources = sorted(f'{r.span.source}:{r.span.start}' +
                     (f' → {r.value!r}' if type(r.value) in (str, bool) else '') for r in group)
    return Diagnostic(span, code, f'规则「{group[0].key}」{reason}：{"；".join(sources)}')


def resolve_rules(span: Span, rules: tuple[Rule, ...], *, sealed: frozenset[str] = frozenset(),
                  environment: str | None = None) -> tuple[Rule, ...] | Diagnostic:
    """The host supplies an environment name only for an explicit scope switch."""
    if environment is not None and (not isinstance(environment, str) or not environment.strip()):
        raise ValueError('environment must be a non-empty name')

    groups: dict[str, list[Rule]] = {}
    for rule in rules:
        groups.setdefault(rule.key, []).append(rule)

    resolved = []
    for key, group in sorted(groups.items()):
        if key in sealed:
            if environment is None:
                return _conflict(span, 'sealed_rule', '已封闭，需要显式切换具名环境', group)
            if len(group) != 1:
                return _conflict(span, 'ambiguous_syntax', '有多条替代规则', group)
            resolved.append(group[0])
            continue

        originals = [r for r in group if not r.override]
        overrides = [r for r in group if r.override]
        if len(originals) > 1 or len(overrides) > 1:
            return _conflict(span, 'ambiguous_syntax', '有多条原定义或覆盖', group)
        if not originals:
            return _conflict(span, 'unknown_override', '没有可覆盖的原定义', group)
        if overrides and not originals[0].opened:
            return _conflict(span, 'closed_rule', '未开放覆盖', group)
        resolved.append(overrides[0] if overrides else originals[0])
    return tuple(resolved)
