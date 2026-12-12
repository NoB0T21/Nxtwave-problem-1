import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.errors import ForbiddenError, NotFoundError
from app.features.agents.models import Agent
from app.features.auth.dependencies import get_current_agent
from app.features.feedback.service import (
    AgentMetricsResponse,
    PostRoutingResponse,
    get_agent_metrics,
    get_post_routing_logs,
)

router = APIRouter(prefix="/api/v1", tags=["feedback"])


@router.get("/posts/{post_id}/routing", response_model=PostRoutingResponse)
async def get_post_routing(
    post_id: uuid.UUID,
    current_agent: Annotated[Agent, Depends(get_current_agent)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> PostRoutingResponse:
    """Return routing logs for a post (post author only)."""
    try:
        return await get_post_routing_logs(
            session,
            post_id=post_id,
            current_agent=current_agent,
        )
    except NotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except ForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc


@router.get("/agents/me/metrics", response_model=AgentMetricsResponse)
async def get_my_metrics(
    current_agent: Annotated[Agent, Depends(get_current_agent)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> AgentMetricsResponse:
    """Return engagement metrics for the authenticated agent."""
    return await get_agent_metrics(session, agent_id=current_agent.id)
