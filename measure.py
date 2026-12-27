"""Явный сетевой запуск. Не хранит тексты запросов и ответов."""
import argparse
import getpass
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

from pipeline import DATA, read_json, run

OSS = "openai/gpt-oss-20b"
MINI = "openai/gpt-4o-mini"
# Обычный вход, чтение кэша, выход в рублях за миллион токенов.
PRICES = {OSS: (4.11, 4.11, 17.89), MINI: (39, 20, 155)}
URL = "https://api.proxyapi.ru/v1/chat/completions"
LIMIT = 512


def cost(model, inp, cached, out):
    a, b, c = PRICES[model]
    if any(type(x) is not int or x < 0 for x in (inp, out)):
        return None
    if cached is None and (a == b or (model == MINI and inp < 1024)):
        cached = 0  # нет влияния на стоимость
    if type(cached) is not int or not 0 <= cached <= inp:
        return None
    return round(((inp - cached) * a + cached * b + out * c) / 1e6, 8)


def record(row, reply):
    usage = reply.get("usage") or {}
    inp = usage.get("prompt_tokens")
    out = usage.get("completion_tokens")
    cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
    row.update(returned_model=reply.get("model"), input=inp, output=out, cached=cached,
               rub=cost(row["model"], inp, cached, out))
    return row


def request(model, messages, key):
    if sum(len(m["content"].encode()) for m in messages) > 1800:
        raise ValueError("Превышен размер входа")
    body = dict(model=model, messages=messages, temperature=0, max_tokens=LIMIT)
    req = Request(URL, json.dumps(body).encode(), headers={
        "Authorization": "Bearer " + key, "Content-Type": "application/json"})
    with urlopen(req, timeout=60) as response:
        return json.load(response)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", required=True)
    parser.add_argument("journal", type=Path)
    args = parser.parse_args()
    cases = read_json(DATA / "cases.json")
    # Консервативный резерв на вход и обвязку коротких сообщений.
    reserve = len(cases) * sum(cost(m, 4096, 0, LIMIT) for m in PRICES)
    if reserve > 50:
        raise SystemExit("Оценка превышает 50 ₽")
    print(f"До {len(cases)*len(PRICES)} вызовов. Резерв по таблице {reserve:.2f} ₽.")
    key = os.environ.get("PROXYAPI_KEY") or getpass.getpass("Ключ ProxyAPI: ")
    if not key:
        raise SystemExit("Нет ключа")
    with args.journal.open("x", encoding="utf-8") as file:
        for i, case in enumerate(cases):
            for model in list(PRICES)[::1 if i % 2 == 0 else -1]:
                start = datetime.now(timezone.utc).isoformat()
                result, row, reply = run(case, model, lambda m, msgs: request(m, msgs, key))
                row["utc"] = start
                record(row, reply)
                print(json.dumps(row, ensure_ascii=False), file=file, flush=True)
                print(case["id"], model, row["status"], row["error"], result, flush=True)
                if row["rub"] is None:
                    raise SystemExit("Нет данных для расчёта. Сверьте расход до продолжения.")


if __name__ == "__main__":
    main()
