"""Локальная сборка контекста по одному вымышленному интервью. Python 3.11+."""
import argparse
import json
import math
import re
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

INTERVIEWER = "Интервьюер"
RESPONDENT = "Респондент"
METHODS = ("exact", "hybrid")
MIN_SCORE = 0.12
BM25_K1 = 1.2
BM25_B = 0.75
CAUSE_BONUS = 0.16
STOP = set("""
а бы был была были было в во вы где да для до его ее за и из или им как
какая какие каким какой какую когда кто к ли мне на не но о об он она от по
почему при с со так то у что чем это я мы ваш вам вас пользователь
пользователя респондент покупатель сколько
""".split())
WHY = re.compile(r"\b(почему|зачем|причин\w*|из-за чего|что помешало)\b")
CAUSE = re.compile(r"\b(поэтому|потому что|так как|из-за|помешал\w*|причин\w*)\b")


@dataclass(frozen=True)
class Turn:
    id: int
    role: str
    text: str


@dataclass(frozen=True)
class Fragment:
    interviewer: Turn | None
    respondent: Turn


def fragments(turns):
    """Реплики идут в исходном порядке. Вопрос может отсутствовать."""
    previous_id = 0
    cue = None
    blocks = []
    for row in turns:
        if not isinstance(row, dict):
            raise ValueError("Ожидается объект с id, role и text.")
        number, role, text = row.get("id"), row.get("role"), row.get("text")
        if type(number) is not int or number <= previous_id:
            raise ValueError("Номера должны быть положительными и строго возрастать.")
        if role not in (INTERVIEWER, RESPONDENT) or not isinstance(text, str) or not text.strip():
            raise ValueError(f"Проверьте роль и текст реплики Р{number}.")
        previous_id = number
        turn = Turn(number, role, text)
        if role == INTERVIEWER:
            cue = turn
        else:
            blocks.append(Fragment(cue, turn))
    return blocks


def normalize(text):
    return text.casefold().replace("ё", "е")


def words(text):
    return [w for w in re.findall(r"[а-яa-z0-9]+", normalize(text)) if w not in STOP]


def trigrams(tokens):
    return Counter(w[i:i + 3] for w in tokens for i in range(len(w) - 2))


def cosine(a, b):
    norm = math.sqrt(sum(x * x for x in a.values()) * sum(y * y for y in b.values()))
    return sum(v * b[k] for k, v in a.items()) / norm if norm else 0.0


def hybrid_scores(question, query, blocks):
    """BM25 по словам и косинус по символьным триграммам. Корпус — одно интервью."""
    docs = [words(b.respondent.text) + (words(b.interviewer.text) if b.interviewer else [])
            for b in blocks]
    n = len(docs)
    avg_len = sum(map(len, docs)) / n or 1
    df = Counter(w for doc in docs for w in set(doc))
    grams = trigrams(query)
    why = WHY.search(normalize(question))
    for block, doc in zip(blocks, docs):
        counts = Counter(doc)
        length_penalty = BM25_K1 * (1 - BM25_B + BM25_B * len(doc) / avg_len)
        bm25 = 0.0
        for word in dict.fromkeys(query):
            tf = counts[word]
            idf = math.log1p((n - df[word] + 0.5) / (df[word] + 0.5))
            bm25 += idf * tf * (BM25_K1 + 1) / (tf + length_penalty)
        score = 0.5 * bm25 / (bm25 + 1) + 0.5 * cosine(grams, trigrams(doc))
        if why and CAUSE.search(normalize(block.respondent.text)):
            score += CAUSE_BONUS
        yield score


def build_context(interview, question, *, k=2, method="hybrid"):
    """Возвращает только вопрос и исходные блоки. Порядок блоков — по релевантности."""
    if type(k) is not int or k < 1 or method not in METHODS:
        raise ValueError("Проверьте метод и положительный целый K.")
    if not isinstance(question, str) or not question.strip():
        raise ValueError("Вопрос не может быть пустым.")
    if not isinstance(interview, dict) or interview.get("synthetic") is not True:
        raise ValueError("Для практикума требуется вымышленное интервью с synthetic=true.")
    if not isinstance(interview.get("turns"), list):
        raise ValueError("Поле turns должно быть списком.")
    blocks = fragments(interview["turns"])
    query = words(question)
    result = {"question": question, "fragments": []}
    if not blocks or not query:
        return result
    if method == "exact":
        terms = set(query)
        scores = [len(terms.intersection(words(b.respondent.text))) for b in blocks]
    else:
        scores = hybrid_scores(question, query, blocks)
    # Стабильная сортировка сохраняет исходный порядок при равенстве оценок.
    ranked = sorted(zip(scores, blocks), key=lambda item: -item[0])
    minimum = 1 if method == "exact" else MIN_SCORE
    selected = [b for score, b in ranked if score >= minimum][:k]
    result["fragments"] = [asdict(b) for b in selected]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("interview", type=Path, help="JSON с вымышленной расшифровкой")
    parser.add_argument("question", help="Один исследовательский вопрос")
    parser.add_argument("-k", type=int, default=2)
    parser.add_argument("--method", choices=METHODS, default="hybrid")
    args = parser.parse_args()
    try:
        source = json.loads(args.interview.read_text(encoding="utf-8"))
        result = build_context(source, args.question, k=args.k, method=args.method)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
