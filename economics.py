"""Пересчёт по журналу без API."""
import json
import math
import sys
from pathlib import Path

from evaluate import benchmark
from measure import OSS, PRICES, cost

DEMAND = 20 * 10
HOURS = 22 * 8
FIXED = 485600 / 36 + 2000 + 1500 + 0.1 * HOURS * 10


def quantile(values, p):
    s = sorted(values)
    rank = (len(s) - 1) * p
    lo = int(rank)
    return s[lo] + (s[math.ceil(rank)] - s[lo]) * (rank - lo)


def load(path):
    cases = {c["id"]: c for c in benchmark()}
    groups = {model: {} for model in PRICES}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        model, key = r["model"], r["case"]
        c = cases[key]
        if key in groups[model] or r["calls"] != 1 or r["candidates"] != c["hybrid"]:
            raise ValueError(f"{key}: повтор или изменился поиск")
        n = r["selected"]
        actual = [] if n is None else [n]
        expected = "error" if r["error"] else "solved" if actual == c["gold"] else "miss"
        if expected != r["status"] or (n is not None and (type(n) != int or n not in c["hybrid"])):
            raise ValueError(f"{key}: неверный исход")
        if r["rub"] != cost(model, r["input"], r["cached"], r["output"]):
            raise ValueError(f"{key}: неверная цена")
        groups[model][key] = r
    if any(g.keys() != cases.keys() for g in groups.values()):
        raise ValueError("Нужны все 40 вопросов для каждой модели")
    return {m: list(g.values()) for m, g in groups.items()}


def totals(rows):
    solved = sum(r["status"] == "solved" for r in rows)
    total = None if any(r["rub"] is None for r in rows) else sum(r["rub"] for r in rows)
    unit = total / solved if total is not None and solved else None
    return solved, total, unit


def server(rows):
    solved = totals(rows)[0]
    if not solved or any(r["input"] is None or r["output"] is None for r in rows):
        return None
    seconds = sum(r["input"]/4000 + r["output"]/100 + 0.1*r["calls"] for r in rows) / solved
    return seconds, math.floor(HOURS*3600*0.8/2/seconds), seconds*0.4*10/3600


def fmt(x):
    return "н/д" if x is None else f"{x:.8f}"


def report(groups, figure="cost.svg", journal="runs.jsonl"):
    lines = ["# Замеры одного запроса и бюджет пилота", "",
             "| API | Запуски | Решено | Набор, ₽ | ₽/решение | 200 решений, ₽ | Полная ₽/решение |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    for m, rows in groups.items():
        n, total, unit = totals(rows)
        month = unit * DEMAND if unit is not None else None
        lines.append(f"| {m} | {len(rows)} | {n} | {fmt(total)} | {fmt(unit)} | {fmt(month)} | {fmt(unit)} |")
    lines.extend(["", f"![Сравнение расходов]({figure})" if figure else "", "",
                  f"[Протокол и допущения](ECONOMICS.md) · [Журнал]({journal})", ""])
    for m, rows in groups.items():
        lines.extend(["", f"## {m}", "", "В ответах API — " +
                      ", ".join(sorted({r["returned_model"] or "н/д" for r in rows})), "",
                      "| За запуск | N | p50 | p90 | p95 |", "|---|---:|---:|---:|---:|"])
        for name, keys in [("Секунды", ["seconds"]), ("Вход", ["input"]),
                           ("Выход", ["output"]), ("Всего", ["input", "output"])]:
            v = [sum(r[k] for k in keys) for r in rows if all(r[k] is not None for k in keys)]
            qs = [f"{quantile(v,p):.3f}" if v else "н/д" for p in (.5,.9,.95)]
            lines.append(f"| {name} | {len(v)} | " + " | ".join(qs) + " |")
        for name, ids in [
            ("Ошибки", [r["case"]+" ("+r["error"]+")" for r in rows if r["error"]]),
            ("Неполные или неверные", [r["case"] for r in rows if r["status"]=="miss"]),
            ("Неизвестна цена", [r["case"] for r in rows if r["rub"] is None]),
            ("Нет счётчика кэша", [r["case"] for r in rows if r["cached"] is None])]:
            lines.extend(["", f"{name} ({len(ids)}) — " + (", ".join(ids) or "нет") + "."])
        if all(r["input"] is not None and r["output"] is not None for r in rows):
            inp = sum(r["input"] for r in rows)
            out = sum(r["output"] for r in rows)
            longest = max(r["input"] + r["output"] for r in rows)
            cached = (sum(r["cached"] for r in rows)
                      if all(r["cached"] is not None for r in rows) else "н/д")
            calls = sum(r["calls"] for r in rows)
            solved = totals(rows)[0]
            lines.extend(["", f"Вызовов {calls}. Вход {inp}, в том числе кэш {cached}. "
                          f"Выход {out}. Максимум за запуск {longest} токенов."])
            if solved:
                lines.extend(["", f"На решение приходится {calls/solved:.3f} вызова. "
                              f"Для {DEMAND} решений ожидаем около {DEMAND*calls/solved:.1f} вызова."])
        r = rows[0]
        if r["rub"] is not None:
            a,b,c = PRICES[m]
            x = r["cached"] or 0
            lines.extend(["", f'{r["case"]} — (({r["input"]} − {x}) × {a} + {x} × {b} + {r["output"]} × {c}) / 1 000 000 = {fmt(r["rub"])} ₽.'])
    local = server(groups[OSS])
    if local:
        t, cap, rate = local
        lines.extend(["", "## Один сервер", "",
                      f"На решение {t:.4f} с и {rate:.8f} ₽ переменных расходов. Предел {cap} решений/мес.",
                      f"При {DEMAND} решениях {FIXED+rate*DEMAND:.2f} ₽/мес. или {FIXED/DEMAND+rate:.4f} ₽/решение.", ""])
        lines.extend([f"При предельной нагрузке {cap} решений в месяц сервер стоит "
                      f"{FIXED+rate*cap:.2f} ₽/мес.", ""])
        for m, rows in groups.items():
            u = totals(rows)[2]
            if u is None:
                lines.append(f"- {m} — данных недостаточно.")
            elif u <= rate:
                lines.append(f"- {m} — API дешевле при любом объёме.")
            else:
                cross = FIXED/(u-rate)
                interval = f"дешевле от {math.floor(cross)+1} до {cap}" if cross < cap else "нет экономии в пределах мощности"
                lines.append(f"- {m} — {u*cap:.2f} ₽ при той же нагрузке, расчётное равенство при {cross:.1f} решениях/мес., {interval}.")
    return "\n".join(lines)


def graph(groups):
    local = server(groups[OSS])
    if not local or any(totals(rows)[2] is None for rows in groups.values()):
        raise ValueError("Недостаточно данных для графика")
    _, cap, rate = local
    lines = [(m.split("/")[1]+" · API", 0, totals(rows)[2], color)
             for (m,rows), color in zip(groups.items(), ["#076e94","#b44521"])]
    lines.append(("Свой gpt-oss-20b", FIXED, rate, "#6842a2"))
    # Логарифмические оси позволяют увидеть пилот и предел на одном поле.
    xmax = math.log10(cap*1.35)
    ymin = math.floor(math.log10(min(u for _,_,u,_ in lines)))
    ymax = math.ceil(math.log10(max(f+u*cap for _,f,u,_ in lines)))
    def x(v):
        return 110 + 815*math.log10(v)/xmax
    def y(v):
        return 435 - 330*(math.log10(v)-ymin)/(ymax-ymin)
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="550" viewBox="0 0 1000 550">',
           '<rect width="100%" height="100%" fill="#f8fafc"/>',
           '<g font-family="Arial,sans-serif" font-size="15" fill="#17283c">']
    def label(a,b,s,align="start",color="#17283c"):
        svg.append(f'<text x="{a:.1f}" y="{b:.1f}" text-anchor="{align}" fill="{color}">{s}</text>')
    def line(a,b,c,d,color="#d4dee8",width=1):
        svg.append(f'<path d="M{a:.2f} {b:.2f}L{c:.2f} {d:.2f}" stroke="{color}" stroke-width="{width}"/>')
    label(35,28,"АИДА   /   Полные расходы за месяц, ₽   ·   обе шкалы логарифмические")
    for j in range(ymin,ymax+1):
        b = y(10**j)
        line(110,b,925,b)
        label(99,b+5,str(10**j),"end")
    for j in range(int(xmax)+1):
        a = x(10**j)
        line(a,105,a,435)
        label(a,459,str(10**j),"middle")
    for v,s in [(DEMAND,"Пилот"),(cap,"Предел")]:
        line(x(v),88,x(v),435,"#687b91",2)
        label(x(v),80,f"{s} · {v}","middle")
    for i,(name,f,u,color) in enumerate(lines):
        label(110+i*275,55,"━  "+name,color=color)
        end = cap if f else 10**xmax
        pts = [(x(v), y(f+u*v)) for v in (end**(j/100) for j in range(101))]
        points = " ".join(f"{a:.2f},{b:.2f}" for a,b in pts)
        svg.append(f'<polyline points="{points}" stroke="{color}" stroke-width="3" fill="none"/>')
        if not f:
            cross = FIXED/(u-rate) if u>rate else math.inf
            if cross<=cap:
                svg.append(f'<circle cx="{x(cross)}" cy="{y(cross*u)}" r="6" fill="{color}"/>')
            info = f"{cross:.0f}" if cross<math.inf else "нет"
            label(35+480*i,526,name+" = сервер при "+info+(" (> мощности)" if cap<cross<math.inf else ""),color=color)
    label(510,492,"Решённых задач за месяц","middle")
    return "\n".join(svg+["</g></svg>",""])


if __name__ == "__main__":
    groups = load(sys.argv[1])
    print(report(groups, sys.argv[2] if len(sys.argv)>2 else None, sys.argv[1]))
    if len(sys.argv)>2:
        Path(sys.argv[2]).write_text(graph(groups), encoding="utf-8")
