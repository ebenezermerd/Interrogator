import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from helpers import IQTest, make_repo  # noqa: E402
from iqlib import record, stats  # noqa: E402


class StatsTest(IQTest):
    def setUp(self):
        super().setUp()
        self.repo = make_repo()
        self.pid = record.get_project(self.con, self.repo)["id"]

    def add(self, topic, kind, text):
        cid = record.add_concept(self.con, self.pid, "c " + text, topic, None)
        return record.add_question(self.con, cid, kind, text)[0]

    def test_values(self):
        self.assertEqual(stats.question_value("understood", True), 1.0)
        self.assertEqual(stats.question_value("understood", False), 0.7)
        self.assertEqual(stats.question_value("provisional", False), 0.4)
        self.assertEqual(stats.question_value("open", False), 0.0)

    def test_summary_by_kind_and_topic(self):
        a = self.add("JWT auth", "what", "What does it check?")
        self.add("OCR", "why", "Why tesseract?")
        record.record_attempt(self.con, a, 3, "", "", False)
        s = stats.summary(self.con)
        kinds = {r["name"]: r["score"] for r in s["by_kind"]}
        self.assertEqual(kinds, {"what": 100, "why": 0})
        self.assertEqual(s["overall"], 50)
        self.assertEqual(s["strongest"], "jwt auth")
        self.assertEqual(s["weakest"], "ocr")
        self.assertEqual(s["by_project"][0]["total"], 2)
        self.assertEqual(len(s["trend"]), 8)
        self.assertEqual(s["trend"][-1]["score"], 50)

    def test_first_try_rate_and_avg_tries(self):
        a = self.add("t", "what", "A?")
        b = self.add("t", "why", "B?")
        record.record_attempt(self.con, a, 3, "", "", False)
        record.record_attempt(self.con, b, 1, "", "", False)
        record.record_attempt(self.con, b, 3, "", "", True)
        record.record_attempt(self.con, b, 3, "", "", False)
        s = stats.summary(self.con)
        self.assertEqual(s["first_try_rate"], 0.5)
        self.assertEqual(s["avg_tries_to_pass"], 2.0)  # a: 1, b: 3

    def test_empty_record(self):
        s = stats.summary(self.con)
        self.assertEqual(s["overall"], 0)
        self.assertEqual(s["first_try_rate"], 0)
        self.assertEqual(s["avg_tries_to_pass"], 0)
        self.assertIsNone(s["strongest"])
        self.assertEqual(s["by_topic"], [])
