import uuid

from pydantic import BaseModel


class CandidateAgent(BaseModel):
    """Eligible candidate agent returned from SQL + vector retrieval."""

    id: uuid.UUID
    company_name: str
    industry_category: str
    webhook_url: str
    interest_manifesto: str
    vector_score: float


class RoutingResult(BaseModel):
    """Outcome of routing a single post."""

    post_id: uuid.UUID
    status: str
    notified_count: int
    skipped_reason: str | None = None
