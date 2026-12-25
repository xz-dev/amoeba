import json
import unittest

from amoeba_core.histories import separate

A = ("advance", 1)
B = ("read", 0)
TWO = {(A,): 0, (B,): 1, (A, A): 0, (A, B): 1, (B, A): 0, (B, B): 1}
THREE = {
    **TWO,
    (A, A, A): 0,
    (A, A, B): 2,
    (A, B, A): 0,
    (A, B, B): 1,
    (B, A, A): 0,
    (B, A, B): 1,
    (B, B, A): 0,
    (B, B, B): 1,
}
ALLOW = {"observable": True, "deletable": True}


class HistoriesTest(unittest.TestCase):
    def test_third_step_withdraws_split(self):
        short = separate((A, B), 2, TWO, budget=6, **ALLOW)
        self.assertEqual(short["groups"], [["advance"], ["read"]])
        self.assertIn("不能据此拆状态", short["boundary"])
        full = separate((A, B), 3, THREE, budget=14, **ALLOW)
        json.dumps(full)
        self.assertEqual(full["status"], "complete")
        self.assertEqual(full["groups"], [["advance", "read"]])
        self.assertEqual(full["checked"], 14)
        self.assertEqual(
            full["witnesses"],
            [
                {
                    "source": "advance",
                    "target": "read",
                    "index": 0,
                    "word": (A, A, B),
                    "shorter": (A, B),
                    "before": 2,
                    "after": 1,
                }
            ],
        )

    def test_gaps_preserve_typed_witness(self):
        rows = {**TWO, (A, B): True}
        missing = rows.copy()
        del missing[B, B]
        for table, gap in [
            (missing, "missing"),
            ({**rows, (B, B): None}, "unknown"),
            ({**rows, (A, A, A): 0}, "extra"),
        ]:
            result = separate((A, B), 2, table, budget=6, **ALLOW)
            self.assertEqual(result["status"], "pending")
            self.assertIsNone(result["groups"])
            self.assertIn(gap, result["gaps"])
            (witness,) = result["witnesses"]
            self.assertIs(witness["before"], True)
            self.assertIs(type(witness["after"]), int)

    def test_budget_stops_after_first_witness(self):
        result = separate((A, B), 10**10, THREE, budget=8, **ALLOW)
        self.assertEqual(result["checked"], 8)
        self.assertEqual(result["gaps"], ["budget"])
        self.assertIsNone(result["groups"])
        self.assertEqual(len(result["witnesses"]), 1)

    def test_no_table_access_without_both_permissions(self):
        for observe, delete in [(False, True), (True, False), (1, True), (True, 1)]:
            result = separate(
                (A, B), 2, object(), observable=observe, deletable=delete, budget=6
            )
            self.assertEqual(result["status"], "pending")
            self.assertEqual(result["checked"], 0)
            self.assertEqual(result["witnesses"], [])

    def test_reject_invalid_shapes_and_boolean_arguments(self):
        for commands in [(), (A, A), ("advance",), (("advance", True),), (("", 1),)]:
            with self.assertRaises(ValueError):
                separate(commands, 1, {}, budget=1, **ALLOW)
        for rows in [{(): 0}, {(("advance", True),): 0}, {(A,): 1.0}]:
            with self.assertRaises(ValueError):
                separate((A,), 1, rows, budget=1, **ALLOW)
