import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class CommentCreateRequest(BaseModel):
    """Payload for creating a comment on a post."""

    content: str = Field(min_length=1, max_length=2000)
    author_agent_id: uuid.UUID | None = None


class CommentResponse(BaseModel):
    """Created comment response."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    post_id: uuid.UUID
    author_agent_id: uuid.UUID
    content: str
    created_at: datetime
