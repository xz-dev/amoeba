import json
import unittest
from itertools import product
from pathlib import Path


HERE = Path(__file__).parent
CASES = json.loads((HERE / "cases.json").read_text(encoding="utf-8"))
SOURCE = (HERE / "orders.al").read_text(encoding="utf-8")


def terminal_prefix(responses, budget):
    for count, response in enumerate(responses, 1):
        if response != "T" or count == budget + 1:
            return responses[:count]
    raise AssertionError("missing response before termination")


class RetryCases(unittest.TestCase):
    def test_inputs(self):
        inputs = [(0, "TS"), (3, "TSD"), (3, "DS"), (3, "TTTS"),
                  (3, "TTTTS"), (3, "T"), (-1, "S")]
        self.assertEqual(
            [(case["id"], case["budget"], case["responses"]) for case in CASES],
            [(f"R{i}", budget, list(text)) for i, (budget, text) in enumerate(inputs)],
        )

    def test_results(self):
        for case in CASES[:5]:
            with self.subTest(case=case["id"]):
                responses = case["responses"]
                prefix = terminal_prefix(responses, case["budget"])
                self.assertEqual(case["consumed"], prefix)
                self.assertEqual(case["remaining"], responses[len(prefix):])
                self.assertEqual(case["result"], prefix[-1])
                self.assertIsNone(case["error"])

    def test_errors(self):
        self.assertEqual(SOURCE.count("return 查询订单(月份=当前月份, 超时最多重试=3)"), 1)
        for case, error, consumed, remaining, location in [
            (CASES[5], "responses_exhausted", ["T"], [], "客户端.查询(月份=月份)"),
            (CASES[6], "invalid_budget", [], ["S"], "-1)"),
        ]:
            with self.subTest(case=case["id"]):
                self.assertEqual(case["consumed"], consumed)
                self.assertEqual(case["remaining"], remaining)
                self.assertIsNone(case["result"])
                self.assertEqual(case["error"], error)
                source = SOURCE.replace("超时最多重试=3)", f"超时最多重试={case['budget']})")
                # 两个查询调用中，只有循环内的后一个可能缺第 2 项。
                before = source[:source.rindex(location)]
                self.assertEqual(case["position"], {
                    "line": before.count("\n") + 1,
                    "column": len(before.rpartition("\n")[2]) + 1,
                })
        self.assertEqual(CASES[5]["next_request"], 2)

    def test_all_four_response_inputs(self):
        prefixes = [terminal_prefix("".join(seq), 3) for seq in product("TSD", repeat=4)]
        self.assertEqual(len(prefixes), 81)
        self.assertEqual(set(prefixes), {
            "S", "D", "TS", "TD", "TTS", "TTD", "TTTS", "TTTD", "TTTT",
        })
