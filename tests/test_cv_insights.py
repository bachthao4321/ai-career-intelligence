from dataclasses import replace
from datetime import UTC, datetime

import pytest

from app.schemas.cv import CVPage, CVProfile
from app.schemas.search import SearchDocument, SourceSkillEvidence
from app.services.cv.extraction import extract_skills
from app.services.cv.insights import (
    build_insights,
    estimate_experience,
    fit_score,
    in_family,
    role_family,
    skill_groups,
    suggest_roles,
)
from tests.retrieval_helpers import document

TODAY = datetime(2026, 12, 2, tzinfo=UTC)


def cv(text: str) -> CVProfile:
    return extract_skills([CVPage(number=1, text=text)], [])


def job(identity: int, title: str, *slugs: str) -> SearchDocument:
    evidence = tuple(
        SourceSkillEvidence(
            slug=slug, source_field="description", start=0, end=1, text=slug, requirement="required"
        )
        for slug in slugs
    )
    return replace(
        document(f"{title} {identity}", identity=identity),
        title=title,
        skills=slugs,
        skill_evidence=evidence,
    )


def test_skills_are_grouped_and_unknown_slugs_are_kept() -> None:
    groups = {group.key: group.skills for group in skill_groups({"python", "docker", "cobol"})}
    assert groups == {"languages": ["python"], "cloud": ["docker"], "other": ["cobol"]}


@pytest.mark.parametrize(
    ("text", "years", "level", "basis"),
    [
        ("Backend developer with over 5 years of experience", 5, "senior", "stated"),
        ("3 năm kinh nghiệm Python", 3, "mid", "stated"),
        ("Acme 2024 - Present\nHanoi University 2016 - 2020", 2, "junior", "date_ranges"),
        ("Kỹ sư phần mềm 03/2021 - 05/2024", 3, "mid", "date_ranges"),
        ("Scrum Master Jan 2022 - Dec 2024", 2, "junior", "date_ranges"),
        ("EDUCATION\nBKHN\n2014 - 2019\nEXPERIENCE\nAcme 2025 - now", 1, "junior", "date_ranges"),
    ],
)
def test_experience_prefers_statements_and_skips_education(
    text: str, years: int, level: str, basis: str
) -> None:
    estimate = estimate_experience(cv(text), TODAY)
    assert estimate is not None
    assert (estimate.years, estimate.level, estimate.basis) == (years, level, basis)
    assert estimate.evidence in text


def test_experience_is_unknown_without_evidence() -> None:
    assert estimate_experience(cv("Python developer"), TODAY) is None


@pytest.mark.parametrize(
    ("title", "family"),
    [
        ("Senior Data Engineer", "data_engineer"),
        ("Fullstackutvecklare Java", "fullstack"),
        ("Senior iOS Engineer", "mobile"),
        ("AI Engineer, Zalopay", "ml_ai"),
        ("Systemutvecklare", "software"),
    ],
)
def test_titles_map_to_role_families(title: str, family: str) -> None:
    match = role_family(title)
    assert match is not None and match[0] == family


def test_family_filter_keeps_only_that_role() -> None:
    docs = [job(1, "Backend Developer"), job(2, "DevOps Engineer"), job(3, "Recruiter")]
    assert [doc.title for doc in in_family(docs, "backend")] == ["Backend Developer"]


def test_fit_penalises_listings_that_use_little_of_the_cv() -> None:
    assert fit_score(1.0, 6, 12) == pytest.approx(1.0)
    assert fit_score(1.0, 2, 12) == pytest.approx(0.5)
    assert fit_score(0.0, 0, 12) == 0.0


def test_roles_rank_by_best_fit_and_report_recurring_gaps() -> None:
    profile = cv("Python, FastAPI, PostgreSQL, Docker")
    docs = [
        *(job(i, "Backend Developer", "python", "fastapi", "docker", "kafka") for i in range(1, 4)),
        *(job(i, "QA Engineer", "python", "docker") for i in range(4, 7)),
        # One shared skill, or too few listings, is no signal.
        *(job(i, "Frontend Developer", "python", "react") for i in range(7, 12)),
        job(12, "Data Engineer", "python", "postgresql"),
    ]
    roles = suggest_roles(profile, docs)
    assert [role.key for role in roles] == ["backend", "qa"]
    assert roles[0].matching_listings == 3 and roles[0].good_fit_listings == 3
    assert roles[0].common_gaps == ["kafka"]


def test_gaps_and_overlapping_jobs_are_not_counted_as_experience() -> None:
    text = "Acme 2010 - 2012\nBeta 2011 - 2012\nGamma 2024 - 2025"
    estimate = estimate_experience(cv(text), TODAY)
    assert estimate is not None and estimate.years == 3


def test_role_named_in_the_cv_comes_first() -> None:
    docs = [
        *(job(i, "DevOps Engineer", "python", "docker") for i in range(1, 4)),
        *(job(i, "Backend Developer", "python", "docker", "java", "spring") for i in range(4, 7)),
    ]
    roles = suggest_roles(cv("Senior Backend Developer. Python, Docker"), docs)
    assert [(role.key, role.stated_in_cv) for role in roles] == [
        ("backend", True),
        ("devops", False),
    ]


def test_weak_families_are_hidden_unless_the_cv_names_them() -> None:
    weak = ("python", "docker", "java", "spring", "kafka", "react", "angular", "aws", "azure")
    docs = [job(i, "DevOps Engineer", *weak) for i in range(1, 4)]
    skills = "Python, Docker, PyTorch, pandas, NumPy, TensorFlow"
    assert suggest_roles(cv(skills), docs) == []
    assert [r.key for r in suggest_roles(cv(f"DevOps Engineer. {skills}"), docs)] == ["devops"]


def test_insights_without_skills_suggest_nothing() -> None:
    insights = build_insights(cv("Hello"), [job(1, "Backend Developer", "python")])
    assert insights.roles == [] and insights.summary.skill_groups == []
