"""Deterministic CV summary and role suggestions; no model call, so the CV never leaves.

The summary groups curated skills and estimates experience from explicit statements
("5 years of experience") or, failing that, from work date ranges. Role suggestions
classify the titles of jobs whose skills overlap the CV and rank role families by how
many of those jobs the CV covers well, so every suggestion is backed by real listings.
"""

import re
from collections import Counter
from datetime import UTC, datetime
from statistics import mean

from app.ingestion.facts import _EXPERIENCE, _count
from app.schemas.cv import (
    CVInsights,
    CVProfile,
    CVSummary,
    ExperienceEstimate,
    RoleSuggestion,
    SkillGroup,
)
from app.schemas.search import SearchDocument
from app.services.cv.matching import weighted_coverage
from app.services.search.documents import deduplicate

SKILL_GROUPS: tuple[tuple[str, str, frozenset[str]], ...] = (
    (
        "languages",
        "Ngôn ngữ",
        frozenset(
            "python javascript typescript java golang rust cpp csharp php ruby kotlin swift "
            "sql".split()
        ),
    ),
    (
        "backend",
        "Backend",
        frozenset("fastapi django flask nodejs dotnet spring graphql rest kafka".split()),
    ),
    (
        "frontend",
        "Frontend & mobile",
        frozenset("react react-native nextjs vue angular html css tailwind".split()),
    ),
    (
        "data",
        "Dữ liệu & AI",
        frozenset(
            "postgresql mysql mongodb redis qdrant spark airflow dbt pandas numpy pytorch "
            "tensorflow tensorflow-lite scikit-learn langchain langgraph".split()
        ),
    ),
    (
        "cloud",
        "Cloud & DevOps",
        frozenset(
            "docker kubernetes terraform ansible aws azure azure-devops gcp linux git "
            "github-actions gitlab-ci cicd".split()
        ),
    ),
    ("testing", "Kiểm thử", frozenset("selenium playwright pytest jest".split())),
)

# Order matters: the first family whose pattern matches a title wins.
ROLE_FAMILIES: tuple[tuple[str, str, re.Pattern[str]], ...] = tuple(
    (key, label, re.compile(pattern, re.I))
    for key, label, pattern in (
        ("ml_ai", "AI / Machine Learning", r"machine learning|\bml\b|\bai\b|\bllm|data scien|"
         r"computer vision|ai-|maskininlärning"),
        ("data_engineer", "Data Engineer", r"data ?engineer|dataingenjör|\betl\b|data platform"),
        ("data_analyst", "Data / BI Analyst", r"data analy|\bbi\b|business intelligence|power bi"),
        ("devops", "DevOps / Cloud", r"devops|devsecops|\bsre\b|site reliability|platform engineer|"
         r"cloud|infrastructure|kubernetes"),
        ("mobile", "Mobile", r"\bios\b|android|mobile|flutter|react native|apputvecklare"),
        ("fullstack", "Fullstack", r"full.?stack"),
        ("frontend", "Frontend", r"front.?end|frontendutvecklare|\bui developer"),
        ("backend", "Backend", r"back.?end|backendutvecklare|\bapi\b|java developer|"
         r"javautvecklare|\.net|golang|python developer"),
        ("qa", "QA / Test", r"\bqa\b|\bqc\b|test|quality assurance"),
        ("embedded", "Embedded", r"embedded|firmware|inbyggda|fpga"),
        ("security", "Security", r"secur|säkerhet|cyber"),
        ("software", "Software Engineer", r"software|developer|engineer|utvecklare|programmer"),
    )
)  # fmt: skip

GOOD_FIT = 0.5  # weighted coverage at which a listing counts as a good fit
MIN_FIT = 0.4  # weaker families are not worth calling suitable
MIN_SHARED = 2  # a single shared skill (often Git) says nothing about the role
MIN_LISTINGS = 3  # families with fewer matching listings are noise
TOP_MATCHES = 10  # a family is scored by its best listings, not its size
CV_FOCUS = 6  # a listing that uses this many CV skills fully reflects the CV


def fit_score(coverage: float, shared: int, cv_size: int) -> float:
    """Harmonic mean of job coverage and how much of the CV the job uses.

    Coverage alone saturates: a QA listing asking only for Python and Linux is fully
    "covered" by a broad backend CV while using little of it.
    """
    used = shared / min(cv_size, CV_FOCUS)
    return (
        0.0 if not coverage or not used else 2 * coverage * min(used, 1) / (coverage + min(used, 1))
    )


EDUCATION = re.compile(
    r"universit|college|bachelor|master(?:'s|\s+of|\s+degree)|degree|\bgpa\b|đại học|cao đẳng|"
    r"cử nhân|thạc sĩ",
    re.I,
)
EDUCATION_HEADING = re.compile(r"^\W*(?:education|academic|học vấn|trình độ)", re.I)
WORK_HEADING = re.compile(
    r"^\W*(?:work|employment|professional|experience|career|projects?|kinh nghiệm|dự án)", re.I
)
_MONTH = r"(?:\d{1,2}\s*[/.]\s*|[^\W\d_]{3,9}\.?\s+)?"
DATE_RANGE = re.compile(
    r"\b((?:19|20)\d{2})\s*(?:-|–|—|to|đến)\s*(?:"
    + _MONTH
    + r"((?:19|20)\d{2})\b|(?:present|now|current|nay|hiện tại)\b)",
    re.I,
)
# "Senior Backend Developer": up to three words before the job noun name the role.
STATED_ROLE = re.compile(
    r"(?:[\w/&.+#-]+[ ]){1,3}(?:developer|engineer|analyst|scientist|tester|utvecklare)\b", re.I
)


def skill_groups(slugs: set[str]) -> list[SkillGroup]:
    groups = [
        SkillGroup(key=key, label=label, skills=sorted(slugs & members))
        for key, label, members in SKILL_GROUPS
    ]
    known = set().union(*(members for _, _, members in SKILL_GROUPS))
    if other := sorted(slugs - known):
        groups.append(SkillGroup(key="other", label="Khác", skills=other))
    return [group for group in groups if group.skills]


def level_for(years: int) -> str:
    if years < 1:
        return "intern"
    if years < 3:
        return "junior"
    if years < 5:
        return "mid"
    return "senior"


def estimate_experience(
    profile: CVProfile, today: datetime | None = None
) -> ExperienceEstimate | None:
    """Prefer an explicit statement; otherwise span work date ranges, skipping education."""
    text = "\n".join(page.text for page in profile.pages)
    stated: tuple[int, str] | None = None
    for match in _EXPERIENCE.finditer(text):
        years = _count(match.group(1))
        if years is not None and 0 <= years <= 40 and (stated is None or years > stated[0]):
            stated = (years, match.group()[:120])
    if stated:
        return ExperienceEstimate(
            years=stated[0], level=level_for(stated[0]), basis="stated", evidence=stated[1]
        )
    current = (today or datetime.now(UTC)).year
    worked: set[int] = set()
    evidence = []
    in_education = False
    previous = ""
    for line in text.splitlines():
        if EDUCATION_HEADING.search(line):
            in_education = True
        elif WORK_HEADING.search(line):
            in_education = False
        # PDF text often puts the school and its dates on separate lines.
        skip = in_education or EDUCATION.search(line) or EDUCATION.search(previous)
        previous = line
        if skip:
            continue
        for match in DATE_RANGE.finditer(line):
            start, end = int(match.group(1)), int(match.group(2) or current)
            if start <= end <= current:
                # Whole years covered; overlapping jobs count once and gaps do not count.
                worked.update(range(start, end))
                evidence.append(match.group())
    if not evidence:
        return None
    years = min(len(worked), 60)
    return ExperienceEstimate(
        years=years,
        level=level_for(years),
        basis="date_ranges",
        evidence=", ".join(evidence[:3])[:200],
    )


def stated_family(profile: CVProfile) -> str | None:
    """Role family of the first job title the CV itself names."""
    for page in profile.pages:
        for match in STATED_ROLE.finditer(page.text):
            family = role_family(match.group())
            if family and family[0] != "software":
                return family[0]
    return None


def role_family(title: str) -> tuple[str, str] | None:
    for key, label, pattern in ROLE_FAMILIES:
        if pattern.search(title):
            return key, label
    return None


def in_family(docs: list[SearchDocument], key: str) -> list[SearchDocument]:
    return [doc for doc in docs if (family := role_family(doc.title)) and family[0] == key]


def suggest_roles(
    profile: CVProfile, all_docs: list[SearchDocument], limit: int = 4
) -> list[RoleSuggestion]:
    """Rank role families by how well the CV covers their best-matching listings.

    A family's score is the mean fit of its TOP_MATCHES best listings, so a
    large family (Embedded) cannot win on volume alone. Listings sharing a single skill
    (often just Git) carry no signal and are ignored. The catch-all "software" family is
    only used to fill the list when too few specific families qualify.
    """
    cv_skills = {item.slug for item in profile.skills}
    if len(cv_skills) < 2:
        return []
    docs, _ = deduplicate(all_docs)
    rows_by_family: dict[str, list[tuple[float, float, set[str], set[str]]]] = {}
    labels: dict[str, str] = {}
    for doc in docs:
        family = role_family(doc.title)
        if family is None:
            continue
        job_skills = {e.slug: e for e in doc.skill_evidence if e.requirement != "negated"}
        shared = job_skills.keys() & cv_skills
        coverage = weighted_coverage(job_skills, shared)
        if coverage is None or len(shared) < MIN_SHARED:
            continue
        gaps = {
            slug
            for slug, e in job_skills.items()
            if slug not in cv_skills and e.requirement != "preferred"
        }
        fit = fit_score(coverage, len(shared), len(cv_skills))
        rows_by_family.setdefault(family[0], []).append((fit, coverage, shared, gaps))
        labels[family[0]] = family[1]
    scored = []
    for key, rows in rows_by_family.items():
        if len(rows) < MIN_LISTINGS:
            continue
        top = sorted(rows, key=lambda row: -row[0])[:TOP_MATCHES]
        scored.append((mean(row[0] for row in top), key, rows, top))
    scored.sort(key=lambda item: (-item[0], item[1]))
    specific = [item for item in scored if item[1] != "software"]
    chosen = specific[:limit] if len(specific) >= 2 else scored[:limit]
    chosen = [item for item in chosen if item[0] >= MIN_FIT]
    # The role the CV names outranks any skill-overlap guess.
    stated = stated_family(profile)
    if own := [item for item in scored if item[1] == stated]:
        chosen = (own + [item for item in chosen if item[1] != stated])[:limit]
    suggestions = []
    for score, key, rows, top in chosen:
        shared_counts = Counter(slug for _, _, shared, _ in top for slug in shared)
        gap_counts = Counter(slug for _, _, _, gaps in top for slug in gaps)
        suggestions.append(
            RoleSuggestion(
                key=key,
                label=labels[key],
                stated_in_cv=key == stated,
                matching_listings=len(rows),
                good_fit_listings=sum(row[1] >= GOOD_FIT for row in rows),
                fit=round(score, 4),
                average_coverage=round(mean(row[1] for row in top), 4),
                top_shared_skills=[slug for slug, _ in shared_counts.most_common(4)],
                # A gap must recur in at least a third of the top matches to be worth showing.
                common_gaps=[
                    slug for slug, count in gap_counts.most_common(3) if count * 3 >= len(top)
                ],
            )
        )
    return suggestions


def build_insights(profile: CVProfile, all_docs: list[SearchDocument]) -> CVInsights:
    return CVInsights(
        summary=CVSummary(
            skill_groups=skill_groups({item.slug for item in profile.skills}),
            experience=estimate_experience(profile),
        ),
        roles=suggest_roles(profile, all_docs),
        eligible_listings=len(all_docs),
    )
