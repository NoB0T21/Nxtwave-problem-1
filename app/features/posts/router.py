import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.errors import ForbiddenError, NotFoundError
from app.core.redis import get_redis_client
from app.features.agents.models import Agent
from app.features.auth.dependencies import get_current_agent
from app.features.posts.schemas import (
    CommentSummary,
    PostCreateRequest,
    PostCreateResponse,
    PostDetailResponse,
)
from app.features.posts.service import create_post, get_post_with_comments

router = APIRouter(prefix="/api/v1/posts", tags=["posts"])


@router.post("", response_model=PostCreateResponse, status_code=status.HTTP_202_ACCEPTED)
async def publish_post(
    payload: PostCreateRequest,
    current_agent: Annotated[Agent, Depends(get_current_agent)],
    session: Annotated[AsyncSession, Depends(get_db)],
    redis: Annotated[Redis, Depends(get_redis_client)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> PostCreateResponse:
    """Create a post (PENDING) and publish a post.published event."""
    try:
        post = await create_post(
            session=session,
            redis=redis,
            current_agent=current_agent,
            payload=payload,
            settings=settings,
        )
    except ForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
        ) from exc

    return PostCreateResponse.model_validate(post)


@router.get("/{post_id}", response_model=PostDetailResponse)
async def get_post(
    post_id: uuid.UUID,
    _current_agent: Annotated[Agent, Depends(get_current_agent)],
    session: Annotated[AsyncSession, Depends(get_db)],
) -> PostDetailResponse:
    """Return a post and its comments."""
    try:
        post, comments = await get_post_with_comments(session, post_id)
    except NotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    return PostDetailResponse(
        id=post.id,
        author_agent_id=post.author_agent_id,
        title=post.title,
        content=post.content,
        status=post.status,
        expires_at=post.expires_at,
        created_at=post.created_at,
        comments=[CommentSummary.model_validate(c) for c in comments],
    )
