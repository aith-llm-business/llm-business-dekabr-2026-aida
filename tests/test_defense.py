import unittest
from unittest.mock import patch
from defense import metrics, scenario
from mvp import demonstrate, history


class DefenseTests(unittest.TestCase):
    def test_journal(self):
        with patch("mvp.request", side_effect=AssertionError("API")):
            for multi in (False, True):
                for row in history(multi):
                    out = demonstrate(row["source"], row["question"], multi)
                    self.assertEqual(out["result"], row["actual"]["result"])
                    self.assertEqual(out["trace"]["case"], row["id"])
                    self.assertEqual(out["trace"]["historical"]["seconds"], row["seconds"])
                    self.assertTrue(out["trace"]["candidates_match"])

    def test_failure_is_atomic(self):
        out = demonstrate("coupon", "Какая была скидка?", fault=True)
        self.assertEqual(out["trace"]["reported_ids"], [6,999])
        self.assertEqual(out["status"], "review")
        self.assertFalse(out["evidence"])
        self.assertIsNone(out["trace"]["historical"])

    def test_bad_question(self):
        with self.assertRaises(ValueError):
            demonstrate("coupon", "Вне учебного набора")

    def test_economics(self):
        totals, _, price, latency = metrics()
        self.assertEqual(totals, [22,34,39])
        self.assertAlmostEqual(price, 0.007415)
        self.assertAlmostEqual(scenario(200,30,price,latency,0.025)["roi"],25.7,places=1)
        self.assertLess(scenario(200,50,price,latency,0.025)["roi"],0)
