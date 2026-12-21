"""Офлайн-замер. Эталоны и пояснения используются только в этом модуле."""
import json
from pathlib import Path

from context import INTERVIEWER, RESPONDENT, METHODS, build_context

DATA = Path(__file__).parent / "data"
K = 2
KINDS = {"direct": "Обычные", "hard": "Сложные", "ambiguous": "Неоднозначные",
         "absent": "Нет ответа"}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def check_case(case, source):
    gold = case["gold"]
    kind = case["kind"]
    if kind not in KINDS or (kind == "absent") != (gold == []):
        raise ValueError(f"{case['id']}: проверьте тип примера и разметку.")
    if not isinstance(gold, list) or not all(type(i) is int for i in gold):
        raise ValueError("Эталон должен быть списком номеров.")
    if len(set(gold)) != len(gold) or (kind == "ambiguous" and len(gold) < 2):
        raise ValueError(f"{case['id']}: проверьте различимость требуемых реплик.")
    valid = {row["id"] for row in source["turns"] if row["role"] == RESPONDENT}
    if not set(gold) <= valid:
        raise ValueError(f"{case['id']}: эталон ссылается на отсутствующую или чужую реплику.")


def returned_ids(result, source):
    """Проверяем дословность и окружение всех кандидатов независимо от поиска."""
    by_id = {row["id"]: row for row in source["turns"]}
    ids = []
    for block in result["fragments"]:
        answer = block["respondent"]
        number = answer["id"]
        if answer.get("role") != RESPONDENT or by_id.get(number) != answer:
            raise ValueError("Кандидат не совпадает с исходной репликой респондента.")
        cue = next((t for t in reversed(source["turns"])
                    if t["id"] < number and t["role"] == INTERVIEWER), None)
        if block["interviewer"] != cue:
            raise ValueError("Потерян или подменён вопрос интервьюера.")
        ids.append(number)
    if len(ids) != len(set(ids)) or len(ids) > K:
        raise ValueError("Повтор кандидата или превышение K.")
    return ids


def measure(cases, sources):
    rows = []
    seen = set()
    for case in cases:
        key = case["id"]
        if key in seen:
            raise ValueError(f"Повтор номера примера {key}.")
        seen.add(key)
        source = sources[case["source"]]
        check_case(case, source)
        row = dict(case)
        for method in METHODS:
            result = build_context(source, case["question"], k=K, method=method)
            row[method] = returned_ids(result, source)
        rows.append(row)
    return rows


def success(gold, found):
    return set(gold) <= set(found) if gold else not found


def ratio(a, b):
    return a / b if b else None


def metrics(rows, method):
    positive = [r for r in rows if r["gold"]]
    negative = [r for r in rows if not r["gold"]]
    n = len(positive)
    counts = [len(set(r["gold"]) & set(r[method])) for r in positive]
    recall_sum = sum(c / len(r["gold"]) for c, r in zip(counts, positive))
    return {
        "hit1": ratio(sum(bool(set(r[method][:1]) & set(r["gold"])) for r in positive), n),
        "hit2": ratio(sum(c > 0 for c in counts), n),
        "recall2": ratio(recall_sum, n),
        "complete2": ratio(sum(success(r["gold"], r[method]) for r in positive), n),
        "empty": ratio(sum(not r[method] for r in negative), len(negative)),
        "passed": ratio(sum(success(r["gold"], r[method]) for r in rows), len(rows)),
    }


def pct(value):
    return "—" if value is None else f"{100 * value:.2f} %".replace(".", ",")


def label(numbers):
    return ", ".join(f"Р{i}" for i in numbers) or "∅"


def report(rows):
    n = sum(bool(r["gold"]) for r in rows)
    out = ["# Чекпоинт 2 · Замер сборки контекста", "",
           f"Вымышленные интервью · {len(set(r['source'] for r in rows))} источников · "
           f"{len(rows)} вопросов · до {K} блоков на запрос.",
           f"С эталонными репликами — {n}, без ответа — {len(rows)-n}.",
           "", "[Методика и разбор ошибок](README.md#evaluation) · [Разметка](data/cases.json)", "",
           "| Метод | Hit@1 | Hit@2 | Recall@2 | Полный контекст@2 | Пусто при отсутствии ответа | Успех по всем |",
           "|---|---:|---:|---:|---:|---:|---:|"]
    names = {"exact": "Точные слова", "hybrid": "Гибридный"}
    for m in METHODS:
        out.append(f"| {names[m]} | " + " | ".join(pct(v) for v in metrics(rows, m).values()) + " |")
    out += ["", "## Сколько материала нужно просмотреть", "",
            "| Метод | Все эталоны на первом месте | Все эталоны в двух блоках | "
            "Эталонных блоков среди всех выданных |",
            "|---|---:|---:|---:|"]
    for m in METHODS:
        positive = [r for r in rows if r["gold"]]
        full1 = sum(success(r["gold"], r[m][:1]) for r in positive)
        full2 = sum(success(r["gold"], r[m]) for r in positive)
        relevant = sum(len(set(r["gold"]) & set(r[m])) for r in rows)
        total = sum(len(r[m]) for r in rows)
        out.append(f"| {names[m]} | {full1}/{n} | {full2}/{n} | "
                   f"{relevant}/{total} · {pct(ratio(relevant, total))} |")
    out += ["", "## Успешные случаи по типам", "",
            "| Тип | Точные слова | Гибридный |", "|---|---:|---:|"]
    for kind, title in [*KINDS.items(), (None, "Всего")]:
        group = [r for r in rows if kind is None or r["kind"] == kind]
        cells = [f"{sum(success(r['gold'], r[m]) for r in group)}/{len(group)}" for m in METHODS]
        out.append(f"| {title} | " + " | ".join(cells) + " |")
    out += ["", "## Все примеры", "",
            "В таблице показаны номера респондента в порядке выдачи. "
            "Пустая выдача обозначена ∅. Каждый непустой блок проверен по исходному тексту и роли. "
            "Знак ✓ означает, что выполнено условие успеха, знак × означает ошибку.",
            "", "| ID и текст | Тип | Вопрос | Эталон | Точные слова | Гибридный |",
            "|---|---|---|---|---|---|"]
    for row in rows:
        cells = [f"[{row['id']}](data/{row['source']}.json)", KINDS[row["kind"]],
                 row["question"], label(row["gold"])]
        for m in METHODS:
            mark = "✓" if success(row["gold"], row[m]) else "×"
            cells.append(f"{mark} {label(row[m])}")
        out.append("| " + " | ".join(cells) + " |")
    return "\n".join(out)


def benchmark():
    cases = read_json(DATA / "cases.json")
    sources = {key: read_json(DATA / f"{key}.json") for key in {c["source"] for c in cases}}
    return measure(cases, sources)


if __name__ == "__main__":
    print(report(benchmark()))
