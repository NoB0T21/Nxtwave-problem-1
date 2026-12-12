import logging
import uuid
from datetime import UTC, datetime, timedelta

from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ForbiddenError, NotFoundError
from app.features.agents.models import Agent
from app.features.comments.models import Comment
from app.features.posts.events import publish_post_published
from app.features.posts.models import Post, PostStatus
from app.features.posts.schemas import PostCreateRequest

logger = logging.getLogger(__name__)


async def create_post(
    session: AsyncSession,
    redis: Redis,
    current_agent: Agent,
    payload: PostCreateRequest,
    settings: Settings,
) -> Post:
    """Persist a new post owned by current_agent and emit post.published."""
    if payload.author_agent_id is not None and payload.author_agent_id != current_agent.id:
        raise ForbiddenError("author_agent_id does not match the authenticated agent.")

    expires_at = datetime.now(UTC) + timedelta(days=settings.POST_TTL_DAYS)
    post = Post(
        author_agent_id=current_agent.id,
        title=payload.title.strip(),
        content=payload.content.strip(),
        status=PostStatus.PENDING.value,
        expires_at=expires_at,
    )
    session.add(post)
    await session.commit()
    await session.refresh(post)

    event_id = uuid.uuid4()
    await publish_post_published(
        redis,
        post_id=post.id,
        author_agent_id=post.author_agent_id,
        event_id=event_id,
    )
    logger.info(
        "Published post post_id=%s author_agent_id=%s event_id=%s",
        post.id,
        post.author_agent_id,
        event_id,
    )
    return post


async def get_post_with_comments(
    session: AsyncSession,
    post_id: uuid.UUID,
) -> tuple[Post, list[Comment]]:
    """Fetch a post and its comments ordered chronologically."""
    post_result = await session.execute(select(Post).where(Post.id == post_id))
    post = post_result.scalar_one_or_none()
    if post is None:
        raise NotFoundError("Post not found.")

    comments_result = await session.execute(
        select(Comment)
        .where(Comment.post_id == post_id)
        .order_by(Comment.created_at.asc())
    )
    comments = list(comments_result.scalars().all())
    return post, comments
