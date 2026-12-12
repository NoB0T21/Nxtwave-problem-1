import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.errors import ForbiddenError, NotFoundError
from app.features.agents.models import Agent
from app.features.auth.dependencies import get_current_agent
from app.features.comments.schemas import CommentCreateRequest, CommentResponse
from app.features.comments.service import create_comment

router = APIRouter(prefix="/api/v1/posts/{post_id}/comments", tags=["comments"])


@router.post("", response_model=CommentResponse, status_code=status.HTTP_201_CREATED)
async def post_comment(
    post_id: uuid.UUID,
    payload: CommentCreateRequest,
    current_agent: Annotated[Agent, Depends(get_current_agent)],
    session: Annotated[AsyncSession, Depends(get_db)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> CommentResponse:
    """Create a comment on a post as the authenticated agent."""
    try:
        comment = await create_comment(
            session,
            post_id=post_id,
            current_agent=current_agent,
            payload=payload,
            settings=settings,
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

    return CommentResponse.model_validate(comment)
