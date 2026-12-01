"""Offline retrieval evaluation against graded relevance judgments (qrels).

Judgments are keyed by `source:source_job_id` so they survive re-imports, which give
jobs new database ids. Retrieved jobs without a judgment count as not relevant, as in
standard pooled evaluation; `judged_at_k` reports how much of each ranking was labelled
so a corpus that drifted after labelling is visible instead of silently scored.
"""

import math
from collections.abc import Awaitable, Callable, Mapping, Sequence
from statistics import mean
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Mode = Literal["bm25", "dense", "hybrid"]
Grade = Literal[0, 1, 2]


class Judged(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z0-9_-]+$")
    query: str = Field(min_length=2, max_length=500)
    judgments: dict[str, Grade]


class Qrels(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    rubric: str
    queries: list[Judged] = Field(min_length=1)


def job_key(source: str, source_job_id: str) -> str:
    return f"{source}:{source_job_id}"


def dcg(gains: Sequence[int]) -> float:
    return float(sum((2**gain - 1) / math.log2(rank + 2) for rank, gain in enumerate(gains)))


def ndcg_at_k(ranking: Sequence[str], judgments: Mapping[str, int], k: int) -> float:
    ideal = dcg(sorted(judgments.values(), reverse=True)[:k])
    if ideal == 0:
        return 0.0
    return dcg([judgments.get(key, 0) for key in ranking[:k]]) / ideal


def reciprocal_rank(ranking: Sequence[str], judgments: Mapping[str, int], k: int) -> float:
    for rank, key in enumerate(ranking[:k], start=1):
        if judgments.get(key, 0) > 0:
            return 1 / rank
    return 0.0


def recall_at_k(ranking: Sequence[str], judgments: Mapping[str, int], k: int) -> float:
    relevant = {key for key, grade in judgments.items() if grade > 0}
    if not relevant:
        return 0.0
    return len(relevant & set(ranking[:k])) / len(relevant)


def judged_at_k(ranking: Sequence[str], judgments: Mapping[str, int], k: int) -> float:
    top = ranking[:k]
    return sum(key in judgments for key in top) / len(top) if top else 1.0


class ModeScore(BaseModel):
    mode: Mode
    ndcg_at_10: float
    mrr_at_10: float
    recall_at_10: float
    judged_at_10: float
    queries: int


class QueryScore(BaseModel):
    id: str
    query: str
    ndcg_at_10: dict[str, float]


class EvaluationReport(BaseModel):
    k: int
    modes: list[ModeScore]
    per_query: list[QueryScore]
    effective_modes: dict[str, list[str]]


Searcher = Callable[[str, Mode, int], Awaitable[tuple[list[str], str]]]


async def evaluate(
    qrels: Qrels, search: Searcher, modes: Sequence[Mode], k: int = 10
) -> EvaluationReport:
    """Score each mode; `search` returns ranked job keys and the mode that actually ran."""
    scores: dict[Mode, dict[str, list[float]]] = {
        mode: {"ndcg": [], "rr": [], "recall": [], "judged": []} for mode in modes
    }
    per_query = []
    effective: dict[str, list[str]] = {mode: [] for mode in modes}
    for item in qrels.queries:
        row = {}
        for mode in modes:
            ranking, ran = await search(item.query, mode, k)
            if ran != mode:
                effective[mode].append(f"{item.id}:{ran}")
            bucket = scores[mode]
            bucket["ndcg"].append(ndcg_at_k(ranking, item.judgments, k))
            bucket["rr"].append(reciprocal_rank(ranking, item.judgments, k))
            bucket["recall"].append(recall_at_k(ranking, item.judgments, k))
            bucket["judged"].append(judged_at_k(ranking, item.judgments, k))
            row[mode] = round(bucket["ndcg"][-1], 4)
        per_query.append(QueryScore(id=item.id, query=item.query, ndcg_at_10=row))
    return EvaluationReport(
        k=k,
        modes=[
            ModeScore(
                mode=mode,
                ndcg_at_10=round(mean(values["ndcg"]), 4),
                mrr_at_10=round(mean(values["rr"]), 4),
                recall_at_10=round(mean(values["recall"]), 4),
                judged_at_10=round(mean(values["judged"]), 4),
                queries=len(values["ndcg"]),
            )
            for mode, values in scores.items()
        ],
        per_query=per_query,
        effective_modes={mode: runs for mode, runs in effective.items() if runs},
    )
