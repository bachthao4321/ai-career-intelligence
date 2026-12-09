import uuid
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.countries import Country
from app.core.policies import local_research_only
from app.schemas.ingestion import EvidenceField, Requirement, json_hash

Slug = Annotated[str, Field(pattern=r"^[a-z0-9_-]+$", min_length=1, max_length=100)]


class SearchFilters(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    source: Slug | None = None
    location: str | None = Field(default=None, min_length=1, max_length=120)
    workplace_type: Literal["remote", "hybrid", "onsite", "unknown"] | None = None
    country: Country | None = None
    skills: list[Slug] = Field(default_factory=list, max_length=16)
    # Fact filters match only listings that state the fact; "unknown" is never a match.
    seniority: Literal["intern", "junior", "mid", "senior", "lead"] | None = None
    max_experience_years: int | None = Field(default=None, ge=0, le=30)
    # Listings without a stated deadline are kept: absence is not expiry.
    active_only: bool = False


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str = Field(min_length=2, max_length=500)
    mode: Literal["bm25", "dense", "hybrid"] = "hybrid"
    top_k: int = Field(default=5, ge=1, le=20)
    candidate_k: int = Field(default=50, ge=20, le=100)
    filters: SearchFilters = Field(default_factory=SearchFilters)
    rerank: bool = False


class SourceSkillEvidence(BaseModel):
    slug: str
    source_field: EvidenceField
    start: int
    end: int
    text: str
    requirement: Requirement = "unspecified"
    requirement_cue: str | None = None
    # The surrounding line of the source text, so a reader can judge the mention.
    context: str = ""


@dataclass(frozen=True)
class SearchDocument:
    job_id: uuid.UUID
    content_hash: str
    source: str
    source_job_id: str
    source_url: str
    title: str
    company: str | None
    location: str | None
    workplace_type: str
    text: str
    skills: tuple[str, ...]
    truncated: bool = False
    skill_evidence: tuple[SourceSkillEvidence, ...] = ()

    @property
    def private(self) -> bool:
        return local_research_only(self.source, self.source_url)

    @property
    def index_hash(self) -> str:
        return json_hash(
            {
                "text": self.text,
                "source": self.source,
                "source_url": self.source_url,
                "location": self.location,
                "workplace_type": self.workplace_type,
                "scope": self.private,
                "content_hash": self.content_hash,
                "format": "search-document-v1",
            }
        )


@dataclass(frozen=True)
class RankedHit:
    job_id: uuid.UUID
    score: float
    chunk_index: int | None = None


class SearchHit(BaseModel):
    job_id: uuid.UUID
    title: str
    company: str | None
    location: str | None
    workplace_type: str
    source: str
    source_job_id: str
    source_url: str
    usage_scope: Literal["local_research_only", "source_terms_apply"]
    content_hash: str
    duplicate_listings: int
    score: float
    bm25_score: float | None
    dense_score: float | None
    excerpt: str
    rerank_score: float | None = None


class RerankInfo(BaseModel):
    status: Literal["not_requested", "disabled", "applied", "fallback"] = "not_requested"
    reason: str | None = None
    candidates: int = 0
    cache_hit: bool = False
    model: str | None = None
    attempts: int = 0


class SearchResponse(BaseModel):
    requested_mode: str
    effective_mode: str
    items: list[SearchHit]
    applied_filters: SearchFilters
    eligible_listings: int
    unique_documents: int
    indexed_documents: int | None
    warnings: list[str]
    latency_ms: float
    model_signature: str | None = None
    rrf_k: int = 60
    rrf_weights: tuple[float, float] = (0.5, 1.0)
    rerank: RerankInfo = Field(default_factory=RerankInfo)


class SimilarJob(BaseModel):
    job_id: uuid.UUID
    title: str
    company: str | None
    location: str | None
    workplace_type: str
    source: str
    score: float


class SimilarJobs(BaseModel):
    items: list[SimilarJob]
