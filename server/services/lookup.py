"""Keyword lookup: "does the knowledge base already answer this question?"

`GET /entries` is a substring filter, useless for a whole natural-language question. This turns
the question into keywords and scores entries by how many of them they contain, weighted by where
(title/tags count most, summary least). Small teams only: it scores in Python over the newest
entries a user can see. Swap for full-text / pgvector when the knowledge base grows.
"""

import re
from dataclasses import dataclass

from models import Entry

# English + Turkish question words and glue. Kept short on purpose: unknown words just score.
STOP = set(
    """
    a an the and or but if so as of to in on at by for with from into about over under than then that this these those
    is are was were be been being am do does did done doing have has had having can could should would will shall may might must
    i you he she it we they me my your our their him her them its what which who whom whose when where why how
    not no yes any some all each every more most other such only own same too very just also there here
    exist exists existing explain tell show give need want like please
    bir ve veya ama ile için icin bu şu su o ne neden nasıl nasil nerede kim hangi mi mı mu mü da de ki gibi daha çok cok
    var yok olan olarak ben sen biz siz onlar
    """.split()
)
WORD = re.compile(r"[^\W_]{3,}", re.UNICODE)  # underscores split: refresh_token -> refresh, token

W_TITLE, W_TAGS, W_DECISION, W_FILES, W_SUMMARY = 3.0, 3.0, 2.0, 2.0, 1.0


def norm(word: str) -> str:
    """Whole-word match with a light plural strip, so 'sessions' finds 'session' but 'art' never finds 'start'."""
    w = word.lower()
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 4 and w.endswith("es") and w[-3] in "sxz":
        return w[:-2]
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        return w[:-1]
    return w


def tokens(text: str | None) -> set[str]:
    return {norm(w) for w in WORD.findall((text or "").lower())}


def keywords(question: str, limit: int = 12) -> list[str]:
    out: list[str] = []
    for w in WORD.findall(question.lower()):
        if w in STOP:
            continue
        n = norm(w)
        if n not in STOP and n not in out:
            out.append(n)
    return out[:limit]


@dataclass
class Hit:
    entry: Entry
    score: float
    matched: list[str]


def score_entry(e: Entry, terms: list[str]) -> Hit | None:
    fields = [
        (W_TITLE, tokens(e.title)),
        (W_TAGS, tokens(" ".join(e.tags or []))),
        (W_DECISION, tokens(e.decision)),
        (W_FILES, tokens(" ".join(e.files or []))),
        (W_SUMMARY, tokens(e.summary)),
    ]
    matched, score = [], 0.0
    for t in terms:
        best = max((w for w, toks in fields if t in toks), default=0.0)
        if best:
            matched.append(t)
            score += best
    # One shared word ("table") proves nothing; ask for two unless the question only has one keyword.
    if len(matched) < min(2, len(terms)):
        return None
    return Hit(e, score, matched)


def rank(entries, terms: list[str], limit: int) -> list[Hit]:
    hits = [h for e in entries if (h := score_entry(e, terms))]
    hits.sort(key=lambda h: (h.score, h.entry.created_at, h.entry.id), reverse=True)
    return hits[:limit]
