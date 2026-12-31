import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from end_to_end import reason, references, report
from mvp import ROOT, answer, catalog


def response(content):
    return {"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}


class MVPTests(unittest.TestCase):
    def setUp(self):
        self.question = "Почему пользователь не завершил заказ?"

    def test_published_replay(self):
        records = [json.loads(line) for line in (ROOT / "replay.jsonl").read_text().splitlines()]
        with patch("mvp.request", side_effect=AssertionError("Запрещена сеть")):
            for ref, row in zip(references(), records, strict=True):
                result = answer(ref["source"], ref["question"])
                self.assertEqual(result, row["actual"])
                self.assertEqual(result["mode"], "replay")
        buf = io.StringIO()
        with redirect_stdout(buf):
            report(ROOT / "replay.jsonl")
        self.assertEqual(buf.getvalue(), (ROOT / "REPLAY.md").read_text())

    def test_no_labels(self):
        def fake(model, messages):
            payload = json.loads(messages[1]["content"])
            self.assertEqual(set(payload), {"question", "fragments"})
            self.assertEqual(payload["question"], self.question)
            return response('{"id":4}')
        r = answer("delivery", self.question, fake)
        self.assertEqual(r["status"], "quote")
        self.assertEqual(r["result"], references()[0]["expected"]["result"])
        self.assertNotIn("gold", json.dumps(catalog()))

    def test_manual_not_absence(self):
        for raw in ('{"id":1}', '{"id":999}', '{"id":2}', '{"id":true}', '{}', '...'):
            r = answer("delivery", self.question, lambda *_: response(raw))
            self.assertEqual(r["status"], "review")
            self.assertEqual(r["evidence"], [])
        r = answer("delivery", self.question, lambda *_: response('{"id":null}'))
        self.assertEqual(r["status"], "missing")
        self.assertNotEqual(reason(references()[0]["expected"], r), "Да")

    def test_invalid_input_never_sent(self):
        for source,q in (("delivery"," "), ("../runs", "x"), ("delivery","а"*241),
                         ("cases","x"), ("delivery",None)):
            with self.assertRaises(ValueError):
                answer(source,q,lambda *_: self.fail("Обращение к API"))

    def test_timeout(self):
        def fail(*args):
            raise TimeoutError
        r = answer("delivery", self.question, fail)
        self.assertEqual(r["status"], "review")
        self.assertEqual(r["result"], "Проверить вручную")

    def test_wrong_text_or_role_never_counted(self):
        expected = references()[0]["expected"]
        result = answer("delivery", self.question)
        self.assertEqual(reason(expected, result), "Да")
        self.assertNotEqual(reason(expected, dict(result, result="Р4. Другая фраза")), "Да")
        result["evidence"][0]["role"] = "Интервьюер"
        self.assertNotEqual(reason(expected, result), "Да")

    def test_qwen_replay_matches_live(self):
        from mvp import QWEN
        rows = list(map(json.loads, (ROOT / "live.jsonl").read_text().splitlines()))
        with patch("mvp.request", side_effect=AssertionError("Запрещена сеть")):
            for ref, row in zip(references(), rows, strict=True):
                actual = row["actual"]
                self.assertEqual(actual["returned_model"], QWEN)
                self.assertEqual(actual["mode"], "live")
                replay = answer(ref["source"], ref["question"], model=QWEN)
                self.assertEqual(replay["mode"], "replay")
                for field in ("status", "result", "evidence", "model", "error", "candidates"):
                    self.assertEqual(replay[field], actual[field])
        buf = io.StringIO()
        with redirect_stdout(buf):
            report(ROOT / "live.jsonl")
        self.assertEqual(buf.getvalue(), (ROOT / "LIVE.md").read_text())

    def test_qwen_upper_cost(self):
        from mvp import QWEN
        def fake(model, messages):
            self.assertEqual(model, QWEN)
            return dict(response('{"id":4}'), model=model,
                        usage=dict(prompt_tokens=200, completion_tokens=10,
                                   prompt_tokens_details=dict(cached_tokens=100)))
        result = answer("delivery", self.question, fake, model=QWEN)
        self.assertEqual(result["rub_upper"], 0.0026)
        self.assertEqual(result["cached"], 100)

    def test_multi_order_and_validation(self):
        from mvp import QWEN
        def ask(raw):
            return answer("pickup", "Сколько стоила доставка?", lambda *_: response(raw), QWEN, True)
        result = ask('{"ids":[8,6]}')
        self.assertEqual([x["id"] for x in result["evidence"]], [6, 8])
        self.assertEqual(result["result"], next(c for c in references() if c["id"]=="P3")["expected"]["result"])
        self.assertEqual(ask('{"ids":[]}')["status"], "missing")
        self.assertEqual(ask('{"ids":[8]}')["status"], "quote")
        for raw in ('{"ids":[8,8]}', '{"ids":[6,7]}', '{"ids":[6,999]}', '{"ids":[true]}',
                    '{"ids":[],"ids":[6]}', '{"ids":null}', '{"id":6}', '{"ids":[6,"8"]}'):
            r = ask(raw)
            self.assertEqual(r["status"], "review")
            self.assertEqual(r["evidence"], [])

    def test_multi_journal_and_baseline(self):
        from mvp import QWEN
        def rows(name):
            return map(json.loads, (ROOT / name).read_text().splitlines())
        for ref, old, new in zip(references(), rows("live.jsonl"), rows("multi.jsonl"), strict=True):
            actual = new["actual"]
            for field in ("id", "source", "question"):
                self.assertEqual(ref[field], new[field])
                self.assertEqual(old[field], new[field])
            self.assertEqual(actual["candidates"], old["actual"]["candidates"])
            self.assertEqual(actual["returned_model"], QWEN)
            self.assertEqual(actual["mode"], "live")
            replay = answer(ref["source"], ref["question"], model=QWEN, multi=True)
            for field in ("status", "result", "evidence", "model", "error", "candidates", "variant"):
                self.assertEqual(replay[field], actual[field])
        buf = io.StringIO()
        with redirect_stdout(buf):
            report(ROOT / "multi.jsonl")
        self.assertEqual(buf.getvalue(), (ROOT / "MULTI.md").read_text())
