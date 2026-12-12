import asyncio
import logging
import os
import signal
import uuid

from redis.asyncio import Redis
from redis.exceptions import ResponseError

from app.core.config import Settings, get_settings
from app.core.database import async_session_factory, engine
from app.core.logging import configure_logging
from app.core.redis import create_redis_client
from app.features.embeddings import Embedder, get_embedder
from app.features.moderation import ModerationService, get_moderation_service
from app.features.posts.events import POSTS_PUBLISHED_STREAM
from app.features.routing.rerank import Reranker, get_reranker
from app.features.routing.service import route_post

logger = logging.getLogger(__name__)

ROUTING_CONSUMER_GROUP = "routing-workers"


async def ensure_consumer_group(
    redis: Redis,
    stream: str = POSTS_PUBLISHED_STREAM,
    group: str = ROUTING_CONSUMER_GROUP,
) -> None:
    """Create the Redis Stream consumer group if it does not already exist."""
    try:
        await redis.xgroup_create(name=stream, groupname=group, id="0", mkstream=True)
    except ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise


async def process_routing_batch(
    redis: Redis,
    *,
    consumer_name: str,
    settings: Settings,
    embedder: Embedder,
    reranker: Reranker,
    moderation_service: ModerationService,
    count: int = 10,
    block_ms: int = 2000,
) -> int:
    """Read and process one batch of post.published events from Redis Streams."""
    entries = await redis.xreadgroup(
        groupname=ROUTING_CONSUMER_GROUP,
        consumername=consumer_name,
        streams={POSTS_PUBLISHED_STREAM: ">"},
        count=count,
        block=block_ms,
    )
    if not entries:
        return 0

    processed = 0
    for _stream_name, messages in entries:
        for message_id, fields in messages:
            raw_post_id = fields.get("post_id")
            event_id = fields.get("event_id")
            if not raw_post_id:
                logger.warning("Skipping malformed stream message %s: missing post_id", message_id)
                await redis.xack(POSTS_PUBLISHED_STREAM, ROUTING_CONSUMER_GROUP, message_id)
                continue

            post_id = uuid.UUID(raw_post_id)
            async with async_session_factory() as session:
                await route_post(
                    session,
                    redis,
                    post_id=post_id,
                    embedder=embedder,
                    reranker=reranker,
                    moderation_service=moderation_service,
                    settings=settings,
                    event_id=event_id,
                )

            await redis.xack(POSTS_PUBLISHED_STREAM, ROUTING_CONSUMER_GROUP, message_id)
            processed += 1

    return processed


async def run_routing_worker() -> None:
    """Run the routing consumer loop until interrupted."""
    configure_logging()
    settings = get_settings()
    redis = create_redis_client(settings.REDIS_URL)
    embedder = get_embedder(settings)
    reranker = get_reranker(settings)
    moderation_service = get_moderation_service(settings)
    consumer_name = f"routing-{os.getpid()}"

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    await ensure_consumer_group(redis)
    logger.info("Routing worker %s started.", consumer_name)

    try:
        while not stop_event.is_set():
            try:
                await process_routing_batch(
                    redis,
                    consumer_name=consumer_name,
                    settings=settings,
                    embedder=embedder,
                    reranker=reranker,
                    moderation_service=moderation_service,
                )
            except Exception:
                logger.exception("Error in routing worker loop")
                await asyncio.sleep(1.0)
    finally:
        await redis.aclose()
        await engine.dispose()
        logger.info("Routing worker %s stopped.", consumer_name)
