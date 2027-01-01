"""Локальный HTTP-интерфейс учебного прототипа. Только вымышленные источники."""
import argparse
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from measure import OSS, request
from pipeline import DATA, read_json, suggest

QWEN = "qwen/qwen4-35b-a3b"
ROOT = Path(__file__).parent
NAMES = dict(delivery="Интервалы доставки", pickup="Самовывоз", payment="Оплата",
             coupon="Промокод", invoice="Счёт для компании", account="Вход в аккаунт",
             stock="Наличие товара", unfinished="Оборванное интервью")


def catalog():
    prompts = read_json(DATA / "questions.json")
    return {key: dict(name=name, questions=prompts[key], turns=read_json(DATA / f"{key}.json")["turns"])
            for key, name in NAMES.items()}


def history(multi):
    path = ROOT / ("multi.jsonl" if multi else "live.jsonl")
    return [json.loads(line) for line in path.read_text().splitlines()]


def replay(model, multi=False):
    """Воспроизвести только выбор LLM из прежнего журнала, не читая эталонов."""
    selections = {}
    if model == QWEN:
        for item in history(multi):
            actual = item["actual"]
            if actual["model"] != QWEN or actual["mode"] != "live":
                raise ValueError("Неверный журнал")
            ids = [t["id"] for t in actual["evidence"]]
            selections[item["id"]] = dict(selected=ids if multi else (ids[0] if ids else None),
                candidates=actual["candidates"], error=actual["error"])
        return selections
    for line in (ROOT / "runs.jsonl").read_text().splitlines():
        row = json.loads(line)
        if row["model"] == OSS:
            selections[row["case"]] = row
    return selections


def answer(key, question, send=None, model=OSS, multi=False):
    if not isinstance(key, str) or key not in NAMES:
        raise ValueError("Выберите учебное интервью.")
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 240:
        raise ValueError("Введите вопрос длиной от 1 до 240 символов.")
    question = question.strip()
    source = read_json(DATA / f"{key}.json")
    mode = "live" if send else "replay"
    if not send:
        questions = read_json(DATA / "questions.json")[key]
        if question not in questions:
            raise ValueError("В режиме повтора выберите вопрос из списка.")
        saved = replay(model, multi)[questions[question]]

        def send(model, messages):
            ids = [f["respondent"]["id"] for f in json.loads(messages[1]["content"])["fragments"]]
            if saved["error"] or ids != saved["candidates"]:
                raise ValueError
            content = json.dumps({("ids" if multi else "id"): saved["selected"]})
            return dict(choices=[dict(message=dict(content=content), finish_reason="stop")])

    result, row, reply = suggest(source, question, model, send, multi)
    n = row["selected"]
    ids = (n or []) if multi else [n]
    evidence = [t for t in source["turns"] if t["id"] in ids and t["role"] == "Респондент"]
    status = "review" if row["error"] else "quote" if evidence else "missing"
    output = dict(status=status, evidence=evidence, result=result, mode=mode,
                candidates=row["candidates"], error=row["error"], model=model)
    if multi:
        output["variant"] = "multi"
    if mode == "live" and model == QWEN:
        usage = reply.get("usage") or {}
        inp, out = usage.get("prompt_tokens"), usage.get("completion_tokens")
        cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
        output.update(input=inp, output=out, cached=cached, returned_model=reply.get("model"),
                      rub_upper=(10*inp + 60*out)/1e6 if type(inp) == type(out) == int else None)
    return output


def demonstrate(key, question, multi=True, fault=False):
    """Доступ только к зафиксированным входам. Эталонов и сетевого клиента здесь нет."""
    item = next((r for r in history(multi)
                 if r["source"] == key and r["question"] == question), None)
    if not item:
        raise ValueError("Выберите пример из каталога.")
    a = item["actual"]
    if fault:
        def inject(model, messages):
            ids = [f["respondent"]["id"] for f in json.loads(messages[1]["content"])["fragments"]]
            choice = {"ids": ids[:1] + [999]} if multi else {"id": 999}
            return {"choices": [{"message": {"content": json.dumps(choice)}, "finish_reason": "stop"}]}
        out = answer(key, question, inject, QWEN, multi)
        out["mode"] = "test"
    else:
        out = answer(key, question, model=QWEN, multi=multi)
    ids = [t["id"] for t in out["evidence"]]
    match = out["candidates"] == a["candidates"]
    if fault:
        check = "Тест. Р999 вне списка кандидатов. Весь ответ отклонён."
    elif not match:
        check = "Изменились кандидаты. Повтор остановлен."
    elif a["error"]:
        check = "В журнале ошибка " + a["error"] + ". Ответ не прошёл проверку."
    elif ids:
        check = "Номера допустимы, автор каждой цитаты — респондент."
    else:
        check = "Выбор пуст. Нужно проверить интервью."
    out["trace"] = dict(case=item["id"], check=check, candidates_match=match,
                        journal=None if fault else ("multi.jsonl" if multi else "live.jsonl"),
                        historical=None if fault else dict(seconds=item["seconds"], input=a["input"],
                            output=a["output"], rub=a["rub_upper"], error=a["error"]),
                        reported_ids=(out["candidates"][:1] if multi else []) + [999]
                            if fault else (None if out["error"] else ids))
    return out


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, obj, code=200, mime="application/json"):
        body = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):
        path = self.path.partition("?")[0]
        if path == "/api/catalog":
            return self.respond(dict(interviews=catalog(), model=self.server.model, multi=self.server.multi, live=bool(self.server.send_model)))
        files = {"/": ("index.html", "text/html"), "/ui.js": ("ui.js", "text/javascript"),
                 "/ui.css": ("ui.css", "text/css")}
        if path not in files:
            return self.respond({}, 404)
        name, mime = files[path]
        self.respond((ROOT / "web" / name).read_bytes(), mime=mime)

    do_HEAD = do_GET

    def do_POST(self):
        if self.path != "/api/ask":
            return self.respond({}, 404)
        try:
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 4096 or self.headers.get_content_type() != "application/json":
                raise ValueError
            data = json.loads(self.rfile.read(length))
            multi = self.server.multi
            fault = False
            if multi and not self.server.send_model and isinstance(data, dict):
                variant = data.pop("variant", "multi")
                if variant not in ("single", "multi", "fault"):
                    raise ValueError
                fault = variant == "fault"
                multi = variant != "single"
            if not isinstance(data, dict) or set(data) != {"source", "question"}:
                raise ValueError
        except (ValueError, RecursionError):
            return self.respond(dict(error="Проверьте формат запроса."), 400)
        try:
            if self.server.multi and self.server.model == QWEN and not self.server.send_model:
                result = demonstrate(data["source"], data["question"], multi, fault)
            else:
                result = answer(data["source"], data["question"], self.server.send_model, self.server.model, multi)
        except ValueError as exc:
            return self.respond(dict(error=str(exc)), 400)
        self.respond(result)


def server(port, send=None, model=OSS, multi=False):
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    httpd.multi = multi
    httpd.model = model
    httpd.send_model = send
    return httpd


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8040)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--qwen-replay", action="store_true")
    parser.add_argument("--single", action="store_true")
    args = parser.parse_args()
    if args.live and args.qwen_replay:
        parser.error("Выберите один режим")
    send = None
    if args.live:
        token = os.environ.get("PROXYAPI_KEY")
        if not token:
            parser.error("Нужна переменная PROXYAPI_KEY")
        send = lambda model, msgs: request(model, msgs, token)
    model = QWEN if args.live or args.qwen_replay else OSS
    with server(args.port, send, model, model == QWEN and not args.single) as app:
        print(f"http://127.0.0.1:{app.server_port}/", flush=True)
        app.serve_forever()
