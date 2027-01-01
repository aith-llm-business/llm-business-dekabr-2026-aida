"""Офлайн-проверка альтернативы без LLM, расходов и сценариев внедрения."""
from statistics import mean
from math import ceil
from end_to_end import references, reason
from mvp import history, DATA, read_json
from context import build_context


def metrics():
    base, new = history(False), history(True)
    totals = [0, 0, 0]
    changes = []
    for case, first, last in zip(references(), base, new, strict=True):
        source = read_json(DATA / (case["source"] + ".json"))
        ctx = build_context(source, case["question"])
        ids = [f["respondent"]["id"] for f in ctx["fragments"]]
        for r in (first, last):
            if any(r[k] != case[k] for k in ("id", "source", "question")) or r["actual"]["candidates"] != ids:
                raise ValueError("Разные входы или кандидаты")
        evidence = [t for t in source["turns"] if t["id"] in ids]
        text = "\n".join(f"Р{t['id']}. {t['text']}" for t in evidence)
        simple = dict(status="quote" if ids else "missing", evidence=evidence, candidates=ids,
                      result=text or "Ответ не найден. Проверить по интервью")
        marks = [reason(case["expected"], result) == "Да"
                 for result in (simple, first["actual"], last["actual"])]
        totals = [a + b for a,b in zip(totals, marks)]
        changes.append((case["id"], marks))
    return totals, changes, mean(r["actual"]["rub_upper"] for r in new), mean(r["seconds"] for r in new)


def scenario(n, review, price, latency, correction, manual=90, rate=1200, setup=24000, support=1000):
    # Все времена в секундах. Ставка включает затраты работодателя.
    seconds = review + latency + correction * manual
    freed = n * (manual-seconds) * rate/3600
    cost = setup + 12 * (support + n*price)
    return dict(seconds=seconds, saved=freed, cost=cost, net=12*freed-cost,
                roi=(12*freed/cost-1)*100,
                threshold=manual-latency-correction*manual-cost*3600/(12*n*rate))


if __name__ == "__main__":
    scores, changes, price, wait = metrics()
    print("Только поиск / одна / до двух",scores)
    print("Случаи с ошибками хотя бы одного метода", [x for x in changes if not all(x[1])])
    print("API на вход, ₽", price, "Среднее ожидание, с", wait)
    for n,review in [(100,30),(200,30),(200,50),(400,30)]:
        print(n,review,{k:round(v,3) for k,v in scenario(n,review,price,wait,1-scores[2]/40).items()})
    result = scenario(200,30,price,wait,1-scores[2]/40)
    print("Порог операций в месяц",ceil(3000/(result["saved"]/200-price)))
