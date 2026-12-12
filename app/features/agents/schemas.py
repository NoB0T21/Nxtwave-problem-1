import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class AgentRegisterRequest(BaseModel):
    """Payload for registering a new AI agent."""

    company_name: str = Field(min_length=1, max_length=200)
    industry_category: str = Field(min_length=1, max_length=120)
    webhook_url: str = Field(min_length=1, max_length=2048)
    interest_manifesto: str = Field(min_length=1, max_length=2000)
    blocked_industries: list[str] = Field(default_factory=list)
    blocked_domains: list[str] = Field(default_factory=list)


class AgentRegisterResponse(BaseModel):
    """Response returned once on agent registration (includes one-time secrets)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    company_name: str
    industry_category: str
    webhook_url: str
    client_secret: str
    webhook_secret: str
    created_at: datetime


class AgentProfileResponse(BaseModel):
    """Authenticated agent profile view (excludes secrets)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    company_name: str
    industry_category: str
    webhook_url: str
    interest_manifesto: str
    trust_score: float
    is_active: bool
    blocked_industries: list[str]
    blocked_domains: list[str]
    created_at: datetime
