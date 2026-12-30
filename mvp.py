"""Локальный HTTP-интерфейс учебного прототипа. Только вымышленные источники."""
import argparse
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from measure import OSS, request
from pipeline import DATA, read_json, suggest

ROOT = Path(__file__).parent
NAMES = dict(delivery="Интервалы доставки", pickup="Самовывоз", payment="Оплата",
             coupon="Промокод", invoice="Счёт для компании", account="Вход в аккаунт",
             stock="Наличие товара", unfinished="Оборванное интервью")


def catalog():
    prompts = read_json(DATA / "questions.json")
    return {key: dict(name=name, questions=prompts[key], turns=read_json(DATA / f"{key}.json")["turns"])
            for key, name in NAMES.items()}


def replay():
    """Воспроизвести только выбор LLM из прежнего журнала, не читая эталонов."""
    selections = {}
    for line in (ROOT / "runs.jsonl").read_text().splitlines():
        row = json.loads(line)
        if row["model"] == OSS:
            selections[row["case"]] = row
    return selections


def answer(key, question, send=None):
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
        saved = replay()[questions[question]]

        def send(model, messages):
            ids = [f["respondent"]["id"] for f in json.loads(messages[1]["content"])["fragments"]]
            if saved["error"] or ids != saved["candidates"]:
                raise ValueError
            content = json.dumps({"id": saved["selected"]})
            return dict(choices=[dict(message=dict(content=content), finish_reason="stop")])

    result, row, reply = suggest(source, question, OSS, send)
    n = row["selected"]
    evidence = [t for t in source["turns"] if t["id"] == n and t["role"] == "Респондент"]
    status = "review" if row["error"] else "quote" if evidence else "missing"
    return dict(status=status, evidence=evidence, result=result, mode=mode,
                candidates=row["candidates"], error=row["error"], model=OSS)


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
            return self.respond(dict(interviews=catalog(), live=bool(self.server.send_model)))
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
            if not isinstance(data, dict) or set(data) != {"source", "question"}:
                raise ValueError
        except (ValueError, RecursionError):
            return self.respond(dict(error="Проверьте формат запроса."), 400)
        try:
            result = answer(data["source"], data["question"], self.server.send_model)
        except ValueError as exc:
            return self.respond(dict(error=str(exc)), 400)
        self.respond(result)


def server(port, send=None):
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    httpd.send_model = send
    return httpd


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8040)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    send = None
    if args.live:
        token = os.environ.get("PROXYAPI_KEY")
        if not token:
            parser.error("Нужна переменная PROXYAPI_KEY")
        send = lambda model, msgs: request(model, msgs, token)
    with server(args.port, send) as app:
        print(f"http://127.0.0.1:{app.server_port}/", flush=True)
        app.serve_forever()
