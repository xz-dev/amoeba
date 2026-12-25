from pathlib import Path
import tempfile
import unittest

from amoeba_core import analyze
from amoeba_frontend import parse
from amoeba_mermaid import generate, graph
from amoeba_sdk import Environment

from emitted_graph import check_emitted


ORDERS = Path(__file__).resolve().parents[2] / 'examples/retry/cases/orders.al'


class EmittedGraphTests(unittest.TestCase):
    def setUp(self):
        program, errors = parse(ORDERS.read_text(encoding='utf-8'), str(ORDERS))
        self.assertFalse(errors)
        env = Environment('seed', frozenset({'客户端.查询'}), frozenset({'超时'}))
        analysis = analyze(program, env)
        self.flow = graph(analysis, '本月订单')
        self.text = generate(analysis, '本月订单').text
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory(dir='/var/tmp'))) / 'orders.mmd'
        self.path.write_text(self.text, encoding='utf-8')

    def test_reads_current_file(self):
        self.assertIsNone(check_emitted(self.path, self.flow))
        self.path.unlink()
        with self.assertRaises(FileNotFoundError):
            check_emitted(self.path, self.flow)

    def test_edge_order_is_irrelevant(self):
        lines = self.text.splitlines()
        lines[-2], lines[-1] = lines[-1], lines[-2]
        self.path.write_text('\n'.join(lines), encoding='utf-8')
        self.assertIsNone(check_emitted(self.path, self.flow))

    def test_rejects_corrupt_output(self):
        for original, replacement in [
            ('flowchart TD', 'flowchart LR'),
            ('n5 -->|true| n6', 'n5 -->|false| n6'),
            ('n5 -->|true| n6', 'n5 --> n6'),
            ('n7 --> n4', 'n4 --> n7'),
            ('n7 --> n4', ''),
            ('n7 --> n4', 'n7 --> n4\n    n7 --> n4'),
            ('n7 --> n4', 'n7 --> n4\n    extra'),
            ('n4{"结果.超时"}', 'n9{"结果.超时"}'),
            ('n4{"结果.超时"}', 'n4["结果.超时"]'),
            ('n4{"结果.超时"}', ''),
            ('结果.超时', ''),
            ('剩余次数 > 0', '剩余次数 > 1'),
        ]:
            with self.subTest(original=original, replacement=replacement):
                self.assertIn(original, self.text)
                self.path.write_text(self.text.replace(original, replacement), encoding='utf-8')
                with self.assertRaises(ValueError):
                    check_emitted(self.path, self.flow)
