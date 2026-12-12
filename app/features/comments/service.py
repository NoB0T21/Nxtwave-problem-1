import logging
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import ForbiddenError, NotFoundError
from app.features.agents.models import Agent
from app.features.comments.models import Comment
from app.features.comments.schemas import CommentCreateRequest
from app.features.posts.models import Post
from app.features.routing.models import RoutingLog, RoutingStatus

logger = logging.getLogger(__name__)


async def create_comment(
    session: AsyncSession,
    *,
    post_id: uuid.UUID,
    current_agent: Agent,
    payload: CommentCreateRequest,
    settings: Settings,
) -> Comment:
    """Create a comment for an authorized agent and mark their routing log ENGAGED."""
    if payload.author_agent_id is not None and payload.author_agent_id != current_agent.id:
        raise ForbiddenError("author_agent_id does not match the authenticated agent.")

    post = (await session.execute(select(Post).where(Post.id == post_id))).scalar_one_or_none()
    if post is None:
        raise NotFoundError("Post not found.")

    routing_log = (
        await session.execute(
            select(RoutingLog).where(
                RoutingLog.post_id == post.id,
                RoutingLog.target_agent_id == current_agent.id,
            )
        )
    ).scalar_one_or_none()

    is_author = post.author_agent_id == current_agent.id
    if settings.COMMENTS_RESTRICT_TO_RECIPIENTS and not is_author and routing_log is None:
        raise ForbiddenError("Only notified recipients or the post author may comment.")

    comment = Comment(
        post_id=post.id,
        author_agent_id=current_agent.id,
        content=payload.content.strip(),
    )
    session.add(comment)

    if routing_log is not None and routing_log.status != RoutingStatus.ENGAGED.value:
        routing_log.status = RoutingStatus.ENGAGED.value

    await session.commit()
    await session.refresh(comment)
    logger.info(
        "Created comment comment_id=%s post_id=%s author_agent_id=%s",
        comment.id,
        post.id,
        current_agent.id,
    )
    return comment
