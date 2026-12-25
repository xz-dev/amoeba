"""Simulated observations, not claims about the programs used as version anchors."""

import unittest
from pathlib import Path

from amoeba_core import simulate
from amoeba_sdk import Graph, Span, Vertex
from amoeba_session import capture

ROOT = Path(__file__).resolve().parents[2]


class LayerEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = capture(ROOT / "examples/graph/layers.al", root=ROOT)
        other = capture(ROOT / "examples/graph/histories.al", root=ROOT)
        cls.versions = {
            version: i for i, version in enumerate((source.version, other.version), 1)
        }
        cls.info = source.analysis("核两段")
        cls.middle = cls.versions[source.version]
        cls.other = cls.versions[other.version]

    def check_layers(self, *changes, notify=True, progress=False):
        self.assertEqual(self.info.diagnostics, ())
        self.assertNotEqual(self.middle, self.other)
        row = {
            "已核": True,
            "出版": self.middle,
            "入版": self.middle,
            "出单位": 1,
            "入单位": 1,
            "原输入": 4,
            "实参": 4,
            "已完成": True,
            "原回复": 6,
            "出额": 6,
            "入额": 6,
            "末回复": 6,
            "前记通知": True,
            "后记通知": True,
            "原通知": 1,
            "出通知": 1,
            "入通知": 1,
            "末通知": 1,
            "原后继": 8,
            "中后继": 8,
            "末后继": 8,
            "旁户": 3,
            "中旁户": 3,
            "末旁户": 3,
            "有轮次依据": True,
            "待办": 2,
            "每轮处理": 1,
        }
        vertices = tuple(
            Vertex(i, (0,), tuple((row | change).items()))
            for i, change in enumerate(changes)
        )
        graph = Graph(vertices, (), (Span("simulated.al", 0, 1),))
        run = simulate(
            self.info, "核两段", (graph, self.middle, 1, notify, progress), ()
        )
        self.assertIsNone(run.error)
        self.assertEqual(run.events, ())
        return run.result

    def test_later_notice_does_not_restore_earlier_evidence(self):
        self.assertTrue(self.check_layers({}, progress=True)["放行"])
        first_amount_only = {"前记通知": False}
        amount = self.check_layers(first_amount_only, notify=False)
        self.assertTrue(amount["放行"])
        self.assertTrue(amount["已比"][0]["金额"])
        self.assertFalse(amount["已比"][0]["通知"])
        both = self.check_layers(first_amount_only)
        self.assertFalse(both["放行"])
        self.assertTrue(both["缺口"][0]["缺通知"])
        self.assertEqual(both["反例"], [])

    def test_only_checked_same_question_can_refute(self):
        for gap in (
            {"已核": False},
            {"入版": self.other},
            {"出版": self.other, "入版": self.other},
            {"出单位": 2},
            {"入单位": 2},
            {"实参": 5},
        ):
            with self.subTest(gap=gap):
                result = self.check_layers({}, gap | {"末回复": 9})
                self.assertFalse(result["放行"])
                self.assertEqual(result["反例"], [])
                self.assertEqual(result["缺口"][0]["号"], 1)

    def test_checked_counterexamples_survive_gaps_and_matching_endpoints(self):
        for change, field in (
            ({"入额": 7}, "衔接"),
            ({"末回复": 7}, "回复"),
            ({"中后继": 9}, "后继"),
            ({"中旁户": 4}, "保持"),
        ):
            with self.subTest(change=change):
                result = self.check_layers(
                    {"已核": False}, change, {"入版": self.other}
                )
                self.assertFalse(result["放行"])
                self.assertEqual([r["号"] for r in result["反例"]], [1])
                self.assertFalse(result["反例"][0][field])
        for change, field in (
            ({"出通知": 0, "后记通知": False}, "前失"),
            ({"入通知": 0, "末通知": 0}, "断开"),
            ({"末通知": 2}, "后失"),
        ):
            with self.subTest(change=change):
                result = self.check_layers(change)
                self.assertFalse(result["放行"])
                self.assertTrue(result["反例"][0][field])

    def test_two_queues_hide_the_lost_original_number(self):
        def routes(count):
            rows = []
            for original in (0, 2):
                saved = original % 2
                expected = original % count
                actual = saved % count
                rows.append(
                    {
                        "原输入": original,
                        "实参": original,
                        "原回复": expected,
                        "出额": actual,
                        "入额": actual,
                        "末回复": actual,
                    }
                )
            return self.check_layers(*rows, notify=False)

        self.assertTrue(routes(2)["放行"])
        four = routes(4)
        self.assertFalse(four["放行"])
        self.assertEqual([r["号"] for r in four["反例"]], [1])
        self.assertFalse(four["反例"][0]["回复"])

    def test_no_comparable_sample_preserves_unfinished_scope(self):
        pending = {"已完成": False}
        for rows, ids in (((), []), ((pending, pending), [0, 1])):
            result = self.check_layers(*rows)
            self.assertFalse(result["放行"])
            self.assertEqual(result["缺口"], [{"缺样本": True}])
            self.assertEqual(result["未完成"], ids)
        stalled = self.check_layers(
            pending | {"已核": False}, pending | {"每轮处理": 0}, progress=True
        )
        self.assertEqual(stalled["未完成"], [1])
        self.assertIn({"缺样本": True}, stalled["缺口"])
        self.assertIn({"号": 1, "未完成": True}, stalled["缺口"])
        self.assertEqual(stalled["反例"], [{"号": 1, "停滞": True}])

    def test_completed_results_do_not_imply_progress(self):
        stalled = {"已完成": False, "每轮处理": 0}
        completed = self.check_layers({}, stalled)
        self.assertTrue(completed["放行"])
        self.assertEqual(completed["未完成"], [1])
        result = self.check_layers({}, stalled, progress=True)
        self.assertFalse(result["放行"])
        self.assertEqual(result["反例"], [{"号": 1, "停滞": True}])
        unknown = self.check_layers({"有轮次依据": False}, progress=True)
        self.assertFalse(unknown["放行"])
        self.assertTrue(unknown["缺口"][0]["缺进展"])
        self.assertEqual(unknown["反例"], [])
