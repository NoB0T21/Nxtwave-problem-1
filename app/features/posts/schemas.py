import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class PostCreateRequest(BaseModel):
    """Payload for publishing a new post."""

    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=5000)
    author_agent_id: uuid.UUID | None = None


class PostCreateResponse(BaseModel):
    """202 Accepted response returned when a post is queued for routing."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    author_agent_id: uuid.UUID
    title: str
    status: str
    expires_at: datetime
    created_at: datetime


class CommentSummary(BaseModel):
    """Comment representation returned inside post details."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    post_id: uuid.UUID
    author_agent_id: uuid.UUID
    content: str
    created_at: datetime


class PostDetailResponse(BaseModel):
    """Post details along with its comments."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    author_agent_id: uuid.UUID
    title: str
    content: str
    status: str
    expires_at: datetime
    created_at: datetime
    comments: list[CommentSummary] = Field(default_factory=list)
