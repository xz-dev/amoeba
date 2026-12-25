"""Compare reading versions by controlled input changes, without reproducing the SDK digest."""

import unittest
from dataclasses import replace

from amoeba_frontend.scoped import language
from amoeba_sdk import Span
from amoeba_sdk.reading import Selection, read_scoped


def versions(inputs):
    source = 'syntax 局部() { } 后(){return 1}'
    base = language()
    child = language(name='局部', aliases=(('⊕', '+'),))

    def read(selected=child, origin='定义', initial=base):
        def choose(*_):
            return Selection(selected, (Span(origin, 0, 1),))

        result = read_scoped(source, '原', initial, choose)
        assert not result.diagnostics and result.pending is None
        opening, closing, after = result.steps
        assert (opening.version, closing.version, after.version) == (initial.version, selected.version, initial.version)
        assert opening.definitions == closing.definitions == (Span(origin, 0, 1),)
        assert not after.definitions and not after.scopes
        return result

    candidates = [read(replace(child, version=str(item['选中'])), str(item['来源']),
                       replace(base, version=str(item['初始']))) for item in inputs]
    original = candidates[0]
    assert all(item.program == original.program for item in candidates)
    return [item.version == original.version for item in candidates]


class ReadingVersions(unittest.TestCase):
    def test_empty_scope_still_records_the_selection_and_origin(self):
        fixed = {'初始': 1, '选中': 1, '来源': 1}
        changes = [fixed, dict(fixed, 选中=2), dict(fixed, 来源=2), dict(fixed, 初始=2), fixed]
        self.assertEqual(versions(changes), [True, False, False, False, True])
