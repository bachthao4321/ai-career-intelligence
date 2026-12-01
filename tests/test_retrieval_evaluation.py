import asyncio
import json
import math
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.services.search.evaluation import (
    Mode,
    Qrels,
    evaluate,
    judged_at_k,
    ndcg_at_k,
    recall_at_k,
    reciprocal_rank,
)

JUDGMENTS = {"a": 2, "b": 1, "c": 0}


def test_ndcg_is_one_for_the_ideal_order_and_lower_otherwise() -> None:
    assert ndcg_at_k(["a", "b", "c"], JUDGMENTS, 10) == pytest.approx(1.0)
    swapped = (1 + 3 / math.log2(3)) / (3 + 1 / math.log2(3))
    assert ndcg_at_k(["b", "a"], JUDGMENTS, 10) == pytest.approx(swapped)
    assert ndcg_at_k(["x", "y"], JUDGMENTS, 10) == 0.0
    assert ndcg_at_k(["a"], {"a": 0}, 10) == 0.0


def test_ndcg_cuts_the_ranking_and_the_ideal_at_k() -> None:
    assert ndcg_at_k(["c", "a"], JUDGMENTS, 1) == 0.0
    assert ndcg_at_k(["a", "c"], JUDGMENTS, 1) == pytest.approx(1.0)


def test_rank_recall_and_coverage() -> None:
    assert reciprocal_rank(["c", "x", "b"], JUDGMENTS, 10) == pytest.approx(1 / 3)
    assert reciprocal_rank(["c", "x", "b"], JUDGMENTS, 2) == 0.0
    assert recall_at_k(["b", "x"], JUDGMENTS, 10) == 0.5
    assert recall_at_k(["a"], {"a": 0}, 10) == 0.0
    # Unlabelled results count as not relevant but lower the judged share.
    assert judged_at_k(["a", "x", "c", "y"], JUDGMENTS, 10) == 0.5
    assert judged_at_k([], JUDGMENTS, 10) == 1.0


def test_evaluate_averages_per_mode_and_reports_fallbacks() -> None:
    qrels = Qrels(
        rubric="test",
        queries=[
            {"id": "q1", "query": "python", "judgments": {"a": 2, "b": 1}},
            {"id": "q2", "query": "java", "judgments": {"c": 2}},
        ],
    )
    rankings = {
        ("python", "bm25"): ["a", "b"],
        ("java", "bm25"): ["x", "c"],
        ("python", "hybrid"): ["b", "a"],
        ("java", "hybrid"): ["c"],
    }

    async def search(query: str, mode: Mode, k: int) -> tuple[list[str], str]:
        return rankings[(query, mode)], "bm25" if query == "java" else mode

    report = asyncio.run(evaluate(qrels, search, ["bm25", "hybrid"]))
    bm25, hybrid = report.modes
    assert bm25.mrr_at_10 == pytest.approx((1 + 0.5) / 2)
    assert hybrid.mrr_at_10 == pytest.approx(1.0)
    assert bm25.ndcg_at_10 > 0.8 and bm25.queries == 2
    assert report.effective_modes == {"hybrid": ["q2:bm25"]}
    assert [row.id for row in report.per_query] == ["q1", "q2"]


def test_qrels_reject_unknown_grades_and_fields() -> None:
    with pytest.raises(ValidationError):
        Qrels(rubric="x", queries=[{"id": "q1", "query": "go", "judgments": {"a": 3}}])
    with pytest.raises(ValidationError):
        Qrels.model_validate({"rubric": "x", "queries": [], "extra": 1})


def test_committed_qrels_are_valid_and_cover_every_listed_query() -> None:
    root = Path(__file__).resolve().parents[1] / "eval" / "retrieval"
    qrels = Qrels.model_validate_json((root / "qrels.json").read_text(encoding="utf-8"))
    listed = [
        line.split("\t", 1)[0]
        for line in (root / "queries.tsv").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("#")
    ]
    assert [item.id for item in qrels.queries] == listed
    assert all(any(grade > 0 for grade in item.judgments.values()) for item in qrels.queries)
    assert json.loads((root / "qrels.json").read_text(encoding="utf-8"))["version"] == 1
