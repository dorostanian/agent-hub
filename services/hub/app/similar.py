"""Threads that look like one topic, for the merge dialog's suggestions (2026-11-03).

Deterministic and local, no outside service: each thread is a TF-IDF vector of its title and one
of its body (title, pinned text, note and latest messages); two threads are as similar as the
weighted cosines of both. Average-linkage grouping above a threshold, then a common name per
group: the words every title shares, else the group's top terms."""

import math
import re
from collections import Counter
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from .core import thread_pins
from .models import Host, Message, Thread
from .render import plain

WORD = re.compile(r"[^\W_]+")
STOP = frozenset(
    """a about after again all also am an and any are as at be because been before being both but
    by can could did do does doing done for from get got had has have having here how i if in into
    is it its just let me more most my no not now of off ok okay on once one only or other our out
    over please so some such than that the their them then there these they this those through to
    too two under until up us very via was we were what when where which while who why will with
    would yes yet you your de het een en van ik je dat die niet op te zijn voor met als maar om ook
    er nog wel naar bij http https www com nl html""".split()
)
# how much the titles count next to the bodies
TITLE_WEIGHT = 0.4
# the least average similarity of a group. On the live threads (2026-11-05) a topic split in
# two scores 0.45+ with the same title and mostly 0.18+ with one title word shared, split in
# three it still groups in 21 of 27, while pairs with only a shared word or a catch-all thread
# score 0.15 to 0.17
THRESHOLD = 0.18
# latest messages per thread, and characters per message
MESSAGES = 30
MESSAGE_CHARS = 600


@dataclass
class Doc:
    id: int
    title: str
    body: str


def norm(word: str) -> str:
    """Lower case without a plural ending: threads -> thread, entries -> entry."""
    w = word.casefold()
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        return w[:-1]
    return w


def tokens(text: str) -> list[str]:
    return [
        w
        for w in (norm(m) for m in WORD.findall(text))
        if len(w) > 1 and not w.isdigit() and w not in STOP
    ]


def vectors(docs: list[list[str]]) -> list[dict[str, float]]:
    """Unit TF-IDF vectors; a term in every doc still counts a little, so two docs can match."""
    n = len(docs)
    df = Counter(t for d in docs for t in set(d))
    out = []
    for d in docs:
        v = {t: (1 + math.log(c)) * math.log((n + 1) / df[t]) for t, c in Counter(d).items()}
        size = math.sqrt(sum(x * x for x in v.values())) or 1.0
        out.append({t: x / size for t, x in v.items()})
    return out


def cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(x * b.get(t, 0.0) for t, x in a.items())


def surface(texts: list[str]) -> dict[str, str]:
    """The most used spelling of each term: "Betabrain" for betabrain, "Jira" for jira."""
    seen: dict[str, Counter] = {}
    for text in texts:
        for m in WORD.findall(text):
            seen.setdefault(norm(m), Counter())[m] += 1
    return {t: c.most_common(1)[0][0] for t, c in seen.items()}


def common_name(titles: list[str], terms: list[str]) -> str:
    """The words of the shortest title that every title has ("Jira tickets" for "Jira tickets"
    and "Betabrain Jira tickets"), else the top two terms ("Mail calendar")."""
    shortest = min(titles, key=lambda t: (len(t), t))
    sets = [set(tokens(t)) for t in titles]
    shared = [
        w for w in shortest.split() if (ts := tokens(w)) and all(t in s for s in sets for t in ts)
    ]
    name = " ".join(shared) or " ".join(terms[:2])
    return name[:1].upper() + name[1:]


def groups(docs: list[Doc], threshold: float = THRESHOLD) -> list[dict]:
    """Groups of 2+ similar docs, most alike first: {"title", "score", "terms", "ids"}."""
    if len(docs) < 2:
        return []
    titles = vectors([tokens(d.title) for d in docs])
    bodies = vectors([tokens(f"{d.title}\n{d.body}") for d in docs])
    n = len(docs)
    sim = [
        [
            TITLE_WEIGHT * cosine(titles[i], titles[j])
            + (1 - TITLE_WEIGHT) * cosine(bodies[i], bodies[j])
            for j in range(n)
        ]
        for i in range(n)
    ]

    def link(a: list[int], b: list[int]) -> float:
        return sum(sim[i][j] for i in a for j in b) / (len(a) * len(b))

    clusters = [[i] for i in range(n)]
    while len(clusters) > 1:
        score, x, y = max(
            (link(clusters[x], clusters[y]), x, y)
            for x in range(len(clusters))
            for y in range(x + 1, len(clusters))
        )
        if score < threshold:
            break
        clusters[x] += clusters.pop(y)

    spelled = surface([d.title for d in docs] + [d.body for d in docs])
    out = []
    for c in clusters:
        if len(c) < 2:
            continue
        c.sort(key=lambda i: docs[i].id)
        pairs = [(i, j) for k, i in enumerate(c) for j in c[k + 1 :]]
        score = sum(sim[i][j] for i, j in pairs) / len(pairs)
        # terms most members have, then the heaviest
        weight: Counter = Counter()
        members: Counter = Counter()
        for i in c:
            for t, x in bodies[i].items():
                weight[t] += x
                members[t] += 1
        top = sorted(
            (t for t in weight if members[t] > 1), key=lambda t: (-members[t], -weight[t], t)
        )
        terms = [spelled.get(t, t) for t in top[:5]]
        title = common_name([docs[i].title for i in c], terms)
        out.append(
            {
                "title": title,
                "score": round(score, 3),
                "terms": terms,
                "ids": [docs[i].id for i in c],
            }
        )
    return sorted(out, key=lambda g: (-g["score"], g["ids"]))


def thread_docs(s: Session, h: Host) -> list[Doc]:
    """Each of the host's threads: title, and pins, note and latest messages as body."""
    docs = []
    for t in s.scalars(select(Thread).where(Thread.host_id == h.id).order_by(Thread.id)):
        rows = s.scalars(
            select(Message)
            .where(Message.thread_id == t.id)
            .order_by(Message.id.desc())
            .limit(MESSAGES)
        )
        texts = [(plain(m.html) if m.html else m.text)[:MESSAGE_CHARS] for m in rows]
        pins = [f"{p.title}\n{p.text}" for p in thread_pins(s, t)]
        docs.append(Doc(t.id, t.title, "\n".join([*pins, t.note, *texts])))
    return docs


def similar_threads(s: Session, h: Host) -> list[dict]:
    return groups(thread_docs(s, h))
