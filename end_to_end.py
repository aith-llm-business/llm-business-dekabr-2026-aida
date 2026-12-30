"""Запуск 40 запросов через HTTP и независимая оценка сохранённых ответов."""
import argparse
import json
from collections import Counter
from pathlib import Path
from time import perf_counter
from urllib.request import Request, urlopen

from evaluate import DATA, read_json
from context import RESPONDENT


def references():
    cases = read_json(DATA / "acceptance.json")
    original = read_json(DATA / "cases.json")
    if len(cases) != 40 or len({c["id"] for c in cases}) != 40:
        raise ValueError("Нужно 40 разных примеров")
    for case, old in zip(cases, original, strict=True):
        source = read_json(DATA / (old["source"] + ".json"))
        turns = {t["id"]: t for t in source["turns"] if t["role"] == RESPONDENT}
        expected = case["expected"]
        gold = [turns[i] for i in old["gold"]]
        text = "\n".join(f"Р{t['id']}. {t['text']}" for t in gold)
        if (any(case[k] != old[k] for k in ("id", "source", "question")) or
                expected != dict(status="quote" if gold else "missing", evidence=gold,
                                 result=text or "Ответ не найден. Проверить по интервью")):
            raise ValueError(f"Проверьте эталон {case['id']}")
    return cases


def collect(path, port, live):
    url = f"http://127.0.0.1:{port}/api/"
    with urlopen(url + "catalog", timeout=5) as res:
        catalog = json.load(res)
    if catalog["live"] != live:
        raise ValueError("Режим сервера отличается от выбранного режима проверки")
    with path.open("x", encoding="utf-8") as file:
        for case in references():
            payload = {k: case[k] for k in ("source", "question")}
            req = Request(url+"ask", json.dumps(payload).encode(),
                          headers={"Content-Type": "application/json"})
            start = perf_counter()
            try:
                with urlopen(req, timeout=70) as res:
                    actual = json.load(res)
            except (OSError, ValueError) as exc:
                actual = dict(status="review", result="Проверить вручную", evidence=[],
                              error=type(exc).__name__, candidates=[])
            row = dict(id=case["id"], **payload, actual=actual, seconds=round(perf_counter()-start,6))
            print(json.dumps(row, ensure_ascii=False), file=file, flush=True)


def reason(expected, actual):
    if actual.get("error") or actual["status"] == "review":
        return "Сбой"
    if all(actual.get(k) == v for k,v in expected.items()):
        return "Да"
    if not expected["evidence"]:
        return "Ложный ответ"
    if any(t["id"] not in actual["candidates"] for t in expected["evidence"]):
        return "Поиск"
    if len(expected["evidence"]) > 1:
        return "Неполный ответ"
    return "Выбор или вывод"


def show(result):
    if not result["evidence"]:
        return "Нет ответа" if result["status"] == "missing" else "Вручную"
    return " + ".join(f"Р{t['id']}" for t in result["evidence"])


def report(path):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    stats = Counter()
    table = []
    for case,row in zip(references(), rows, strict=True):
        if any(case[k] != row[k] for k in ("id","source","question")):
            raise ValueError("Изменился порядок или входные данные")
        expected, actual = case["expected"], row["actual"]
        mark = reason(expected, actual)
        stats[mark] += 1
        table.append(f"| {case['id']} | {case['source']} | {case['question']} | "
                     f"{show(expected)} | {show(actual)} | {mark} |")
    print("# Сквозная проверка АИДА\n")
    print(f"**{stats['Да']}/{len(rows)} ({100*stats['Да']/len(rows):.1f} %)**. "
          "Успех требует совпадения статуса, реплик, ролей и всего текста результата.\n")
    print(" · ".join(f"{key} — {stats[key]}" for key in sorted(stats)))
    print("\n| ID | Интервью | Вопрос | Эталон | Факт | Решена или причина ошибки |")
    print("|---|---|---|---|---|---|")
    print("\n".join(table))


if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("journal", type=Path)
    p.add_argument("--collect",action="store_true")
    p.add_argument("--live",action="store_true")
    p.add_argument("--port",default=8040,type=int)
    args=p.parse_args()
    if args.collect:
        collect(args.journal,args.port,args.live)
    report(args.journal)
