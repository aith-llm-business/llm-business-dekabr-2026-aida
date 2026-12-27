import unittest

from measure import MINI, OSS, cost, record
from pipeline import DATA, read_json, run, select


class PipelineTest(unittest.TestCase):
    def simulate(self, content, i=0):
        def fake(model, messages):
            self.assertNotIn('"gold"', messages[1]["content"])
            return dict(choices=[dict(message=dict(content=content), finish_reason="stop")],
                        usage=dict(prompt_tokens=200, completion_tokens=5))
        return run(read_json(DATA / "cases.json")[i], MINI, fake)

    def test_quote(self):
        result, row, _ = self.simulate('{"id":4}')
        self.assertEqual(row["status"], "solved")
        self.assertEqual(result, "Р4. " + read_json(DATA / "delivery.json")["turns"][3]["text"])

    def test_absence(self):
        self.assertEqual(self.simulate('{"id":null}', 1)[1]["status"], "solved")
        self.assertEqual(self.simulate('{"id":null}')[1]["status"], "miss")

    def test_invalid_is_charged(self):
        for text in ['{"id":1}', '{"id":999}', '{"id":2}', 'нет', '{"id":4,"id":4}']:
            result, row, reply = self.simulate(text)
            self.assertEqual(result, "Проверить вручную")
            self.assertEqual(row["status"], "error")
            self.assertGreater(record(row, reply)["rub"], 0)
        with self.assertRaises(ValueError):
            select('{"id":true}', [1])

    def test_timeout(self):
        def fail(*args):
            raise TimeoutError
        _, row, reply = run(read_json(DATA / "cases.json")[0], OSS, fail)
        self.assertEqual(row["status"], "error")
        self.assertIsNone(record(row, reply)["rub"])

    def test_cache(self):
        self.assertEqual(cost(MINI, 2000, 1024, 10), (976*39+1024*20+1550)/1e6)
        self.assertIsNone(cost(MINI, 2000, None, 10))
        self.assertIsNone(cost(OSS, 20, 21, 10))


class EconomicsTest(unittest.TestCase):
    def test_quantiles(self):
        from economics import quantile
        self.assertAlmostEqual(quantile([40, 10, 30, 20], .95), 38.5)
        self.assertEqual(quantile([2, 1], .5), 1.5)

    def test_failure_cost_and_capacity(self):
        from economics import totals, server
        rows = [dict(status=s, input=400, output=80, calls=1, rub=.01)
                for s in ("error", "solved")]
        self.assertEqual(totals(rows), (1, .02, .02))
        self.assertEqual(totals(rows[:1]), (0, .01, None))
        self.assertEqual(server(rows)[:2], (2, 126720))
        rows[0]["rub"] = None
        self.assertIsNone(totals(rows)[2])

    def test_full_offline_replay(self):
        import json
        import tempfile
        import xml.etree.ElementTree as ET
        from pathlib import Path
        from economics import graph, load, report
        from evaluate import benchmark

        rows = []
        for model in (OSS, MINI):
            for case in benchmark():
                selected = next(iter(case["hybrid"]), None)
                outcome = "solved" if case["gold"] == case["hybrid"][:1] else "miss"
                rows.append(dict(case=case["id"], model=model, returned_model=model,
                                 input=250, output=30, cached=0, calls=1, error=None,
                                 seconds=1, candidates=case["hybrid"], selected=selected,
                                 status=outcome, rub=cost(model, 250, 0, 30)))
        with tempfile.TemporaryDirectory() as tmp:
            journal = Path(tmp)/"test.jsonl"
            journal.write_text("\n".join(map(json.dumps, rows)))
            groups = load(journal)
            self.assertIn("p95", report(groups))
            self.assertTrue(ET.fromstring(graph(groups)).tag.endswith("svg"))
            journal.write_text(json.dumps(rows[0]))
            with self.assertRaises(ValueError):
                load(journal)

    def test_committed_measurements(self):
        from pathlib import Path
        from economics import load, report, graph

        root = Path(__file__).resolve().parents[1]
        groups = load(root / "runs.jsonl")
        self.assertEqual(report(groups) + "\n", (root / "MEASUREMENTS.md").read_text())
        self.assertEqual(graph(groups), (root / "cost.svg").read_text())
        for model, runs in groups.items():
            self.assertEqual(len(runs), 40)
            for row in runs:
                self.assertGreater(row["seconds"], 0)
                self.assertIsNotNone(row["rub"])
                self.assertNotIn("messages", row)
                self.assertNotIn("choices", row)
