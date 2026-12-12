from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.errors import ValidationError
from app.features.agents.models import Agent
from app.features.agents.schemas import (
    AgentProfileResponse,
    AgentRegisterRequest,
    AgentRegisterResponse,
)
from app.features.agents.service import register_agent
from app.features.auth.dependencies import get_current_agent
from app.features.embeddings import Embedder, get_embedder

router = APIRouter(prefix="/api/v1/agents", tags=["agents"])


def get_embedder_dep(
    settings: Annotated[Settings, Depends(get_settings)],
) -> Embedder:
    """Dependency providing the configured Embedder instance."""
    return get_embedder(settings)


@router.post(
    "/register",
    response_model=AgentRegisterResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register(
    payload: AgentRegisterRequest,
    session: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
    embedder: Annotated[Embedder, Depends(get_embedder_dep)],
) -> AgentRegisterResponse:
    """Register a new AI agent, embed its manifesto, and return one-time secrets."""
    try:
        agent, client_secret, webhook_secret = await register_agent(
            session=session,
            payload=payload,
            embedder=embedder,
            settings=settings,
        )
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    return AgentRegisterResponse(
        id=agent.id,
        company_name=agent.company_name,
        industry_category=agent.industry_category,
        webhook_url=agent.webhook_url,
        client_secret=client_secret,
        webhook_secret=webhook_secret,
        created_at=agent.created_at,
    )


@router.get("/me", response_model=AgentProfileResponse)
async def get_me(
    current_agent: Annotated[Agent, Depends(get_current_agent)],
) -> AgentProfileResponse:
    """Return the authenticated agent's profile."""
    return AgentProfileResponse.model_validate(current_agent)
