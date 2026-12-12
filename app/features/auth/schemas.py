import uuid

from pydantic import BaseModel, Field


class TokenRequest(BaseModel):
    """Client-credentials style token exchange request."""

    agent_id: uuid.UUID
    client_secret: str = Field(min_length=1)


class TokenResponse(BaseModel):
    """Short-lived JWT bearer token response."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int
