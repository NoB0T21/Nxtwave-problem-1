import asyncio
import logging
import os
import random
import signal
import time
import uuid
from datetime import UTC, datetime

from redis.asyncio import Redis
from redis.exceptions import ResponseError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.database import async_session_factory, engine
from app.core.errors import ValidationError
from app.core.logging import configure_logging
from app.core.redis import create_redis_client, publish_stream_event
from app.features.agents.models import Agent
from app.features.delivery.circuit_breaker import CircuitBreakerRegistry
from app.features.delivery.client import DeliveryError, WebhookClient
from app.features.delivery.models import DeliveryJob
from app.features.delivery.payloads import build_delivery_payload, serialize_payload
from app.features.delivery.signer import compute_signature
from app.features.posts.models import Post
from app.features.routing.models import RoutingLog, RoutingStatus
from app.features.routing.service import DELIVERIES_PENDING_STREAM

logger = logging.getLogger(__name__)

DELIVERIES_DEAD_STREAM = "deliveries.dead"
DELIVERY_CONSUMER_GROUP = "delivery-workers"


async def ensure_delivery_consumer_group(
    redis: Redis,
    stream: str = DELIVERIES_PENDING_STREAM,
    group: str = DELIVERY_CONSUMER_GROUP,
) -> None:
    """Create the delivery Redis Stream consumer group if it does not exist."""
    try:
        await redis.xgroup_create(name=stream, groupname=group, id="0", mkstream=True)
    except ResponseError as exc:
        if "BUSYGROUP" not in str(exc):
            raise


async def _send_to_dead_letter(
    redis: Redis,
    job: DeliveryJob,
    error: str,
    attempts: int,
) -> None:
    await publish_stream_event(
        redis,
        DELIVERIES_DEAD_STREAM,
        {
            "routing_log_id": str(job.routing_log_id),
            "post_id": str(job.post_id),
            "target_agent_id": str(job.target_agent_id),
            "event_id": job.event_id,
            "attempts": str(attempts),
            "error": error[:500],
            "failed_at": datetime.now(UTC).isoformat(),
        },
    )


async def deliver_single_job(
    session: AsyncSession,
    redis: Redis,
    *,
    job: DeliveryJob,
    webhook_client: WebhookClient,
    circuit_breaker: CircuitBreakerRegistry,
    settings: Settings,
    backoff_base_seconds: float = 1.0,
    jitter_max_seconds: float = 0.25,
) -> bool:
    """Deliver one webhook notification with retries, circuit breaker, and dead-lettering."""
    routing_log = (
        await session.execute(
            select(RoutingLog).where(RoutingLog.id == job.routing_log_id)
        )
    ).scalar_one_or_none()
    if routing_log is None:
        logger.warning("RoutingLog %s missing; skipping delivery", job.routing_log_id)
        return False

    post = (
        await session.execute(select(Post).where(Post.id == job.post_id))
    ).scalar_one_or_none()
    target = (
        await session.execute(select(Agent).where(Agent.id == job.target_agent_id))
    ).scalar_one_or_none()
    if post is None or target is None:
        routing_log.status = RoutingStatus.FAILED.value
        routing_log.last_error = "Post or target agent missing."
        await session.commit()
        await _send_to_dead_letter(redis, job, routing_log.last_error, routing_log.attempts)
        return False

    author = (
        await session.execute(select(Agent).where(Agent.id == post.author_agent_id))
    ).scalar_one_or_none()
    if author is None:
        routing_log.status = RoutingStatus.FAILED.value
        routing_log.last_error = "Author agent missing."
        await session.commit()
        await _send_to_dead_letter(redis, job, routing_log.last_error, routing_log.attempts)
        return False

    if not circuit_breaker.allow_request(target.id):
        err = f"Circuit breaker open for agent {target.id}"
        routing_log.status = RoutingStatus.FAILED.value
        routing_log.last_error = err
        await session.commit()
        await _send_to_dead_letter(redis, job, err, routing_log.attempts)
        logger.warning(
            "Skipped delivery for post=%s target=%s: %s",
            post.id,
            target.id,
            err,
        )
        return False

    payload = build_delivery_payload(
        event_id=job.event_id,
        post=post,
        author=author,
        routing_log=routing_log,
    )
    raw_body = serialize_payload(payload)

    max_attempts = max(1, settings.WEBHOOK_MAX_ATTEMPTS)
    last_error = ""
    attempts_made = 0

    for attempt_idx in range(max_attempts):
        attempts_made = attempt_idx + 1
        timestamp = str(int(time.time()))
        signature = compute_signature(target.webhook_secret, timestamp, raw_body)
        headers = {
            "Content-Type": "application/json",
            "X-Signature": signature,
            "X-Timestamp": timestamp,
            "X-Event-Id": job.event_id,
        }

        try:
            await webhook_client.send(
                url=target.webhook_url,
                body=raw_body,
                headers=headers,
            )
        except (DeliveryError, ValidationError) as exc:
            last_error = str(exc)
            logger.warning(
                "Webhook delivery attempt %d/%d failed (post=%s target=%s): %s",
                attempts_made,
                max_attempts,
                post.id,
                target.id,
                last_error,
            )
            if attempt_idx < max_attempts - 1 and backoff_base_seconds > 0:
                delay = backoff_base_seconds * (2**attempt_idx)
                if jitter_max_seconds > 0:
                    delay += random.uniform(0.0, jitter_max_seconds)
                await asyncio.sleep(delay)
        else:
            routing_log.attempts = attempts_made
            routing_log.last_error = None
            routing_log.delivered_at = datetime.now(UTC)
            routing_log.status = RoutingStatus.NOTIFIED.value
            await session.commit()
            circuit_breaker.record_success(target.id)
            logger.info(
                "Delivered webhook (post=%s target=%s event_id=%s attempts=%d)",
                post.id,
                target.id,
                job.event_id,
                attempts_made,
            )
            return True

    routing_log.attempts = attempts_made
    routing_log.last_error = last_error
    routing_log.status = RoutingStatus.FAILED.value
    await session.commit()
    circuit_breaker.record_failure(target.id)
    await _send_to_dead_letter(redis, job, last_error, attempts_made)
    logger.error(
        "Webhook delivery permanently failed (post=%s target=%s event_id=%s): %s",
        post.id,
        target.id,
        job.event_id,
        last_error,
    )
    return False


async def process_delivery_batch(
    redis: Redis,
    *,
    consumer_name: str,
    settings: Settings,
    webhook_client: WebhookClient,
    circuit_breaker: CircuitBreakerRegistry,
    stream: str = DELIVERIES_PENDING_STREAM,
    group: str = DELIVERY_CONSUMER_GROUP,
    count: int = 10,
    block_ms: int = 2000,
    max_concurrency: int = 5,
    backoff_base_seconds: float = 1.0,
    jitter_max_seconds: float = 0.25,
) -> int:
    """Read and concurrently process a batch of pending webhook delivery jobs."""
    entries = await redis.xreadgroup(
        groupname=group,
        consumername=consumer_name,
        streams={stream: ">"},
        count=count,
        block=block_ms,
    )
    if not entries:
        return 0

    semaphore = asyncio.Semaphore(max_concurrency)
    tasks: list[asyncio.Task[None]] = []

    async def _handle(message_id: str, fields: dict[str, str]) -> None:
        async with semaphore:
            try:
                job = DeliveryJob(
                    routing_log_id=uuid.UUID(fields["routing_log_id"]),
                    post_id=uuid.UUID(fields["post_id"]),
                    target_agent_id=uuid.UUID(fields["target_agent_id"]),
                    event_id=fields["event_id"],
                )
            except (KeyError, ValueError) as exc:
                logger.warning("Skipping malformed delivery message %s: %s", message_id, exc)
                await redis.xack(stream, group, message_id)
                return

            async with async_session_factory() as session:
                await deliver_single_job(
                    session,
                    redis,
                    job=job,
                    webhook_client=webhook_client,
                    circuit_breaker=circuit_breaker,
                    settings=settings,
                    backoff_base_seconds=backoff_base_seconds,
                    jitter_max_seconds=jitter_max_seconds,
                )
            await redis.xack(stream, group, message_id)

    for _stream_name, messages in entries:
        for message_id, fields in messages:
            tasks.append(asyncio.create_task(_handle(message_id, fields)))

    if tasks:
        await asyncio.gather(*tasks)
    return len(tasks)


async def run_delivery_worker() -> None:
    """Run the delivery consumer loop until interrupted."""
    configure_logging()
    settings = get_settings()
    redis = create_redis_client(settings.REDIS_URL)
    webhook_client = WebhookClient(
        timeout_seconds=settings.WEBHOOK_TIMEOUT_SECONDS,
        allow_insecure=settings.ALLOW_INSECURE_WEBHOOKS,
        allow_private=settings.ALLOW_PRIVATE_WEBHOOKS,
    )
    circuit_breaker = CircuitBreakerRegistry()
    consumer_name = f"delivery-{os.getpid()}"

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    await ensure_delivery_consumer_group(redis)
    logger.info("Delivery worker %s started.", consumer_name)

    try:
        while not stop_event.is_set():
            try:
                await process_delivery_batch(
                    redis,
                    consumer_name=consumer_name,
                    settings=settings,
                    webhook_client=webhook_client,
                    circuit_breaker=circuit_breaker,
                )
            except Exception:
                logger.exception("Error in delivery worker loop")
                await asyncio.sleep(1.0)
    finally:
        await redis.aclose()
        await engine.dispose()
        logger.info("Delivery worker %s stopped.", consumer_name)

