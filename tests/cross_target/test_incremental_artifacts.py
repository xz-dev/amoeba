"""Compare complete in-memory outputs against each installed generator, not an output cache."""

import unittest
from pathlib import Path

import amoeba_lean
import amoeba_mermaid
import amoeba_python
from amoeba_recheck import Rechecks
from amoeba_sdk import Unsupported
from amoeba_session import capture

SOURCE = Path(__file__).resolve().parents[2] / 'examples/retry/cases/orders.al'


class IncrementalArtifacts(unittest.TestCase):
    def test_unpreserved_signature_is_not_silently_erased(self):
        original = capture(SOURCE, externals=['客户端.查询'], timeout_field='超时')
        text = original.read(SOURCE).decode().replace('本月订单(当前月份)', '本月订单(当前月份: 自然数)')
        typed = original.with_source(text.encode())
        cache = Rechecks(verify=True)
        for target in ('python', 'lean', 'mermaid'):
            self.assertTrue(cache.generate(original, target, '本月订单').text)
            with self.assertRaisesRegex(Unsupported, 'type checks') as err:
                cache.generate(typed, target, '本月订单')
            self.assertEqual(err.exception.span.start, text.index('自然数'))

    def test_new_budget_rename_unrelated_definition_and_undo(self):
        original = capture(SOURCE, externals=['客户端.查询'], timeout_field='超时')
        before = original.read(SOURCE).decode()
        entry = '本月订单'
        for backend, target in [(amoeba_python, 'python'), (amoeba_lean, 'lean'), (amoeba_mermaid, 'mermaid')]:
            cache = Rechecks(verify=True)
            initial = backend.generate(original.analysis(entry), entry)
            for source in (before, before + '\n无关(){return 5}', before.replace('=3', '=1'),
                           before.replace('查询订单', '取回订单'), before):
                current = original.with_source(source.encode())
                generated = cache.generate(current, target, entry)
                self.assertEqual(generated, backend.generate(current.analysis(entry), entry))
                self.assertTrue(generated.origins)
                if '=1' in source:
                    self.assertNotEqual(generated.text, initial.text)
            self.assertEqual((cache.recomputed, cache.hits, cache.verified), (3, 2, 2))
            missing = original.with_source(before.replace('return 查询订单', 'return 丢失').encode())
            with self.assertRaises(Unsupported):
                cache.generate(missing, target, entry)
            self.assertEqual(cache.generate(original, target, entry), initial)
