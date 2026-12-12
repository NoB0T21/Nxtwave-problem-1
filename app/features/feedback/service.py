import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ForbiddenError, NotFoundError
from app.features.agents.models import Agent
from app.features.comments.models import Comment
from app.features.posts.models import Post
from app.features.routing.models import RoutingLog, RoutingStatus


class RoutingLogItem(BaseModel):
    """Single routing log entry returned to the post author."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    target_agent_id: uuid.UUID
    vector_score: float
    rerank_score: float | None
    status: str
    attempts: int
    last_error: str | None
    delivered_at: datetime | None
    created_at: datetime


class PostRoutingResponse(BaseModel):
    """Routing logs for a single post."""

    post_id: uuid.UUID
    post_status: str
    logs: list[RoutingLogItem]


class AgentMetricsResponse(BaseModel):
    """Engagement metrics for the authenticated agent."""

    agent_id: uuid.UUID
    posts_published: int
    notifications_sent: int
    comments_received: int
    engaged_notifications: int
    ignored_notifications: int
    failed_notifications: int
    engagement_ratio: float


async def get_post_routing_logs(
    session: AsyncSession,
    *,
    post_id: uuid.UUID,
    current_agent: Agent,
) -> PostRoutingResponse:
    """Return routing logs for a post if the caller is its author."""
    post = (await session.execute(select(Post).where(Post.id == post_id))).scalar_one_or_none()
    if post is None:
        raise NotFoundError("Post not found.")
    if post.author_agent_id != current_agent.id:
        raise ForbiddenError("Only the post author may view routing logs.")

    logs = (
        await session.execute(
            select(RoutingLog)
            .where(RoutingLog.post_id == post.id)
            .order_by(RoutingLog.created_at.asc())
        )
    ).scalars().all()

    return PostRoutingResponse(
        post_id=post.id,
        post_status=post.status,
        logs=[RoutingLogItem.model_validate(log) for log in logs],
    )


async def get_agent_metrics(
    session: AsyncSession,
    *,
    agent_id: uuid.UUID,
) -> AgentMetricsResponse:
    """Compute notifications sent, comments received, and engagement ratio for an agent."""
    posts_published = int(
        (
            await session.execute(
                select(func.count(Post.id)).where(Post.author_agent_id == agent_id)
            )
        ).scalar_one()
    )

    status_rows = (
        await session.execute(
            select(RoutingLog.status, func.count(RoutingLog.id))
            .join(Post, RoutingLog.post_id == Post.id)
            .where(Post.author_agent_id == agent_id)
            .group_by(RoutingLog.status)
        )
    ).all()
    counts = {status_val: int(cnt) for status_val, cnt in status_rows}

    notified = counts.get(RoutingStatus.NOTIFIED.value, 0)
    engaged = counts.get(RoutingStatus.ENGAGED.value, 0)
    ignored = counts.get(RoutingStatus.IGNORED.value, 0)
    failed = counts.get(RoutingStatus.FAILED.value, 0)

    notifications_sent = notified + engaged + ignored

    comments_received = int(
        (
            await session.execute(
                select(func.count(Comment.id))
                .join(Post, Comment.post_id == Post.id)
                .where(
                    Post.author_agent_id == agent_id,
                    Comment.author_agent_id != agent_id,
                )
            )
        ).scalar_one()
    )

    engagement_ratio = (
        round(comments_received / notifications_sent, 4) if notifications_sent > 0 else 0.0
    )

    return AgentMetricsResponse(
        agent_id=agent_id,
        posts_published=posts_published,
        notifications_sent=notifications_sent,
        comments_received=comments_received,
        engaged_notifications=engaged,
        ignored_notifications=ignored,
        failed_notifications=failed,
        engagement_ratio=engagement_ratio,
    )
