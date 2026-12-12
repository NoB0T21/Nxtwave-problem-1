import uuid
from datetime import UTC, datetime

from redis.asyncio import Redis

from app.core.redis import publish_stream_event

POSTS_PUBLISHED_STREAM = "posts.published"
POST_PUBLISHED_EVENT_TYPE = "post.published"


async def publish_post_published(
    redis: Redis,
    *,
    post_id: uuid.UUID,
    author_agent_id: uuid.UUID,
    event_id: uuid.UUID | None = None,
) -> str:
    """Publish a post.published event to the posts.published Redis stream."""
    resolved_event_id = event_id or uuid.uuid4()
    fields = {
        "event_id": str(resolved_event_id),
        "event_type": POST_PUBLISHED_EVENT_TYPE,
        "post_id": str(post_id),
        "author_agent_id": str(author_agent_id),
        "published_at": datetime.now(UTC).isoformat(),
    }
    return await publish_stream_event(redis, POSTS_PUBLISHED_STREAM, fields)
