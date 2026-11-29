import math
import re
import unicodedata
import uuid
from collections import Counter

from app.schemas.search import RankedHit, SearchDocument

TOKEN = re.compile(r"(?:\.[^\W_]+|[^\W_]+)(?:[./#-][^\W_]+)*[+#]*", re.UNICODE)
STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "at",
    "be",
    "for",
    "from",
    "in",
    "is",
    "of",
    "on",
    "or",
    "the",
    "to",
    "with",
    "can",
    "tim",
    "viec",
    "lam",
    "mot",
    "cac",
    "co",
    "va",
    "cho",
    "voi",
    "o",
    "tai",
    "trong",
    "biet",
    "och",
    "att",
    "i",
    "en",
    "ett",
    "som",
    "med",
    "pa",
    "till",
    "av",
    "ar",
    "fran",
}


def tokenize(text: str) -> list[str]:
    lowered = unicodedata.normalize("NFD", text.casefold()).replace("đ", "d")
    lowered = "".join(character for character in lowered if not unicodedata.combining(character))
    return [token for token in TOKEN.findall(lowered) if token not in STOPWORDS]


# Extra weight for a term in the title (BM25F-style): a skill named in the title is the
# role itself, while the same word deep in a long description is often a side mention.
TITLE_BOOST = 2


def bm25(query: str, documents: list[SearchDocument], *, limit: int = 50) -> list[RankedHit]:
    """Positive-IDF BM25, k1=1.5, b=0.75; corpus is filtered and deduplicated first.

    Title terms count ``1 + TITLE_BOOST`` times; document length stays the body length.
    """
    terms = set(tokenize(query))
    if not terms or not documents:
        return []
    counters = {doc.job_id: Counter(tokenize(doc.text)) for doc in documents}
    lengths = {key: sum(counter.values()) for key, counter in counters.items()}
    for doc in documents:
        title = Counter(token for token in tokenize(doc.title) if token in terms)
        for term, count in title.items():
            counters[doc.job_id][term] += TITLE_BOOST * count
    average = sum(lengths.values()) / len(documents) or 1
    frequencies = {term: sum(term in counter for counter in counters.values()) for term in terms}
    hits: list[RankedHit] = []
    for document in documents:
        counter = counters[document.job_id]
        score = 0.0
        for term in terms:
            frequency = counter[term]
            if frequency:
                idf = math.log(
                    1 + (len(documents) - frequencies[term] + 0.5) / (frequencies[term] + 0.5)
                )
                score += (
                    idf
                    * frequency
                    * 2.5
                    / (frequency + 1.5 * (0.25 + 0.75 * lengths[document.job_id] / average))
                )
        if score > 0:
            hits.append(RankedHit(document.job_id, score))
    return sorted(hits, key=lambda value: (-value.score, str(value.job_id)))[:limit]


def reciprocal_rank_fusion(
    rankings: list[list[RankedHit]],
    *,
    k: int = 60,
    weights: list[float] | None = None,
) -> list[RankedHit]:
    if k < 1 or (
        weights is not None
        and (
            len(weights) != len(rankings)
            or any(w < 0 or not math.isfinite(w) for w in weights)
            or not any(weights)
        )
    ):
        raise ValueError("Invalid RRF parameters")
    totals: dict[uuid.UUID, float] = {}
    for ranking, weight in zip(rankings, weights or [1.0] * len(rankings), strict=True):
        seen: set[uuid.UUID] = set()
        for hit in ranking:
            if hit.job_id in seen:
                continue
            seen.add(hit.job_id)
            totals[hit.job_id] = totals.get(hit.job_id, 0) + weight / (k + len(seen))
    return sorted(
        (RankedHit(key, score) for key, score in totals.items()),
        key=lambda value: (-value.score, str(value.job_id)),
    )


def skill_tier(document: SearchDocument, slugs: set[str]) -> int:
    """0 per skill named in the title or required, 1 when only mentioned, 2 when absent."""
    evidence = {item.slug: item for item in document.skill_evidence}
    tier = 0
    for slug in slugs:
        item = evidence.get(slug)
        if item is None or item.requirement == "negated":
            tier += 2
        elif item.source_field != "title" and item.requirement != "required":
            tier += 1
    return tier


def prefer_skill_matches(
    ranking: list[RankedHit], documents: dict[uuid.UUID, SearchDocument], slugs: set[str]
) -> list[RankedHit]:
    """Stable re-order for a query that only names skills: jobs that require the skill
    come before jobs that merely mention it, which come before jobs that never do."""
    if not slugs:
        return ranking
    return sorted(ranking, key=lambda hit: skill_tier(documents[hit.job_id], slugs))
