"""Process-local reuse for deterministic, already authorized questions. No disk cache."""

from collections import OrderedDict
from copy import deepcopy
from dataclasses import fields, is_dataclass
from pathlib import Path

from amoeba_sdk import Graph


class ReuseMismatch(RuntimeError):
    """The host must stop this check rather than publish either answer."""


def _fixed(value, graphs=None):
    """Preserve literal types, record order and SDK structure. Unknown inputs have no key."""
    if graphs is None:
        graphs = {}
    kind = type(value)
    if kind in (str, int, bool, bytes, type(None)) or isinstance(value, Path):
        return kind, value
    if kind in (tuple, list):
        return kind, tuple(_fixed(item, graphs) for item in value)
    if kind is frozenset:
        return kind, frozenset(_fixed(item, graphs) for item in value)
    if kind is dict:
        return kind, tuple((_fixed(k, graphs), _fixed(v, graphs)) for k, v in value.items())
    if is_dataclass(value) and kind.__module__.split('.')[0] in ('amoeba_sdk', 'amoeba_core'):
        data = tuple(_fixed(getattr(value, f.name), graphs) for f in fields(value))
        if isinstance(value, Graph):
            # Only the first-seen ordinal survives this traversal, never the object id.
            graph = graphs.setdefault(id(value), len(graphs))
            sources = graphs.setdefault(id(value.sources), len(graphs))
            return kind, data, graph, sources
        return kind, data
    raise TypeError('未固定的输入')


class Rechecks:
    """One trusted caller per instance. Pass verify=True for differential checks."""

    def __init__(self, *, verify=False):
        self.verify = verify
        self._entries = OrderedDict()
        self.disabled = set()
        self.differences = []
        self.hits = self.recomputed = self.verified = self.unfixed = 0

    def revoke(self):
        self._entries.clear()
        self.differences.clear()

    def counts(self):
        return {'hits': self.hits, 'recomputed': self.recomputed, 'verified': self.verified, 'unfixed': self.unfixed}

    def report(self, before):
        return {name: count - before[name] for name, count in self.counts().items()}

    def _mismatch(self, kind, dependencies, cached, current):
        self.disabled.add(kind)
        self._entries = OrderedDict((k, v) for k, v in self._entries.items() if k[0] != kind)
        self.differences.append({'kind': kind, 'dependencies': deepcopy(dependencies),
                                 'reused': cached, 'cold': current})
        return ReuseMismatch(f'{kind} 与冷算不一致，已停用复用并保留两份结果')

    def compute(self, kind, dependencies, cold):
        """Only for known deterministic operations, never for sampling or external effects."""
        try:
            key = kind, _fixed(dependencies)
        except (TypeError, RecursionError):
            self.unfixed += 1
            self.recomputed += 1
            return cold()
        if kind in self.disabled or key not in self._entries:
            self.recomputed += 1
            result = cold()
            if kind not in self.disabled:
                try:
                    _fixed(result)
                    self._entries[key] = deepcopy(result)
                except (TypeError, RecursionError):
                    self.unfixed += 1
                    return result
                if len(self._entries) > 512:
                    self._entries.popitem(last=False)
            return result
        self.hits += 1
        self._entries.move_to_end(key)
        cached = deepcopy(self._entries[key])
        if self.verify:
            self.verified += 1
            try:
                current = cold()
                same = _fixed(cached) == _fixed(current)
            except Exception as exc:  # noqa: BLE001 - any failed verification invalidates this cache kind
                # Never publish stale success. Exception text can include private inputs.
                raise self._mismatch(kind, dependencies, cached, {'exception': type(exc).__name__}) from None
            if not same:
                raise self._mismatch(kind, dependencies, cached, current)
        return cached
