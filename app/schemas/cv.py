import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.ingestion import Requirement
from app.schemas.search import SearchFilters, SourceSkillEvidence

MAX_PDF_BYTES = 2 * 1024 * 1024
MAX_PAGES = 10
MAX_TEXT_CHARACTERS = 40000
MAX_CONTENT_BYTES = 4 * 1024 * 1024
PARSER_TIMEOUT_SECONDS = 6


class CVError(ValueError):
    """Safe fixed codes only; never include input, paths or parser diagnostics."""


class CVPage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    number: int = Field(ge=1, le=MAX_PAGES)
    text: str = Field(max_length=MAX_TEXT_CHARACTERS)


class CVEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page: int = Field(ge=1, le=MAX_PAGES)
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    text: str = Field(min_length=1, max_length=100)


class CVSkill(BaseModel):
    slug: str
    name: str
    evidence: list[CVEvidence] = Field(min_length=1, max_length=5)


class CVProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pages: list[CVPage] = Field(min_length=1, max_length=MAX_PAGES)
    skills: list[CVSkill] = Field(max_length=128)
    warnings: list[str]
    extraction_version: str
    catalog_version: str


class CVView(BaseModel):
    id: uuid.UUID
    created_at: datetime
    expires_at: datetime
    profile: CVProfile


class CVUploaded(CVView):
    access_token: str


class MatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    target_role: str | None = Field(default=None, min_length=2, max_length=200)
    # Restrict to listings whose title falls in a suggested role family (RoleSuggestion.key).
    role: str | None = Field(default=None, pattern=r"^[a-z_]{2,30}$")
    top_k: int = Field(default=5, ge=1, le=20)
    # Paging through the ranked pool, which holds at most 100 listings.
    offset: int = Field(default=0, ge=0, le=95)
    filters: SearchFilters = Field(default_factory=SearchFilters)


class MatchedSkill(BaseModel):
    slug: str
    cv_evidence: list[CVEvidence]
    job_evidence: SourceSkillEvidence


class NotSeenSkill(BaseModel):
    slug: str
    requirement: Requirement = "unspecified"
    job_evidence: SourceSkillEvidence


class CVJobMatch(BaseModel):
    job_id: uuid.UUID
    content_hash: str
    title: str
    company: str | None
    location: str | None
    source: str
    source_url: str
    usage_scope: Literal["local_research_only", "source_terms_apply"]
    duplicate_listings: int
    score: float
    bm25_score: float
    skill_coverage: float | None
    # Coverage balanced against how much of the CV the job uses; what the UI shows.
    fit: float = 0.0
    matched_skills: list[MatchedSkill]
    skills_not_seen_in_cv: list[NotSeenSkill]
    cv_skills_not_mentioned_in_job: list[str]
    negated_job_skills: list[str] = Field(default_factory=list)


class MatchReport(BaseModel):
    cv_id: uuid.UUID
    expires_at: datetime
    algorithm: str = "cv-bm25-fit-v3"
    eligible_listings: int
    unique_documents: int
    candidate_documents: int
    total_matches: int = 0
    offset: int = 0
    filters: SearchFilters
    items: list[CVJobMatch]
    warnings: list[str]


class SkillGroup(BaseModel):
    key: str
    label: str
    skills: list[str]


class ExperienceEstimate(BaseModel):
    years: int = Field(ge=0, le=60)
    level: Literal["intern", "junior", "mid", "senior"]
    # "stated": the CV says "N years of experience"; "date_ranges": span of work dates.
    basis: Literal["stated", "date_ranges"]
    evidence: str = Field(max_length=200)


class CVSummary(BaseModel):
    skill_groups: list[SkillGroup]
    experience: ExperienceEstimate | None


class RoleSuggestion(BaseModel):
    key: str
    label: str
    stated_in_cv: bool  # the CV names this role itself
    matching_listings: int  # listings sharing at least two CV skills
    good_fit_listings: int  # of those, listings whose skills the CV covers at least half
    fit: float  # ranking score: job coverage combined with how much of the CV is used
    average_coverage: float  # mean coverage of the family's best-matching listings
    top_shared_skills: list[str]
    common_gaps: list[str]


class CVInsights(BaseModel):
    summary: CVSummary
    roles: list[RoleSuggestion]
    eligible_listings: int
