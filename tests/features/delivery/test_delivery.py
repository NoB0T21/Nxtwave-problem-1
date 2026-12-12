import asyncio
import time
import uuid
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select

from app.core.config import Settings
from app.core.database import async_session_factory
from app.core.redis import create_redis_client, publish_stream_event
from app.core.security import hash_secret
from app.features.agents.models import Agent
from app.features.delivery.circuit_breaker import CircuitBreakerRegistry, CircuitState
from app.features.delivery.client import WebhookClient
from app.features.delivery.consumer import (
    DELIVERIES_DEAD_STREAM,
    deliver_single_job,
    ensure_delivery_consumer_group,
    process_delivery_batch,
)
from app.features.delivery.models import DeliveryJob
from app.features.delivery.signer import compute_signature, verify_signature
from app.features.embeddings.base import EMBEDDING_DIMENSIONS
from app.features.posts.models import Post, PostStatus
from app.features.routing.models import RoutingLog, RoutingStatus


def _zero_vec() -> list[float]:
    vec = [0.0] * EMBEDDING_DIMENSIONS
    vec[0] = 1.0
    return vec


async def _seed_delivery_fixture(webhook_url: str = "https://receiver.example.com/hook"):
    async with async_session_factory() as session:
        author = Agent(
            company_name="AuthorCo",
            industry_category="food_delivery",
            webhook_url="https://author.example.com/hook",
            interest_manifesto="Food delivery",
            interest_embedding=_zero_vec(),
            client_secret_hash=hash_secret("s1"),
            webhook_secret="whsec_author",
        )
        target = Agent(
            company_name="TargetCo",
            industry_category="fintech",
            webhook_url=webhook_url,
            interest_manifesto="Fintech payments",
            interest_embedding=_zero_vec(),
            client_secret_hash=hash_secret("s2"),
            webhook_secret="whsec_target_secret",
        )
        session.add_all([author, target])
        await session.flush()

        post = Post(
            author_agent_id=author.id,
            title="Festive Offer",
            content="Cashback partnership",
            status=PostStatus.ROUTED.value,
            expires_at=datetime.now(UTC) + timedelta(days=7),
        )
        session.add(post)
        await session.flush()

        log = RoutingLog(
            post_id=post.id,
            target_agent_id=target.id,
            vector_score=0.92,
            rerank_score=0.88,
            status=RoutingStatus.NOTIFIED.value,
        )
        session.add(log)
        await session.commit()
        return log.id, post.id, target.id


def test_hmac_signature_verifies_and_rejects_wrong_secret() -> None:
    secret = "whsec_correct"
    ts = "1700000000"
    body = b'{"event_id":"evt-1","hello":"world"}'

    sig = compute_signature(secret, ts, body)
    assert sig.startswith("sha256=")
    assert verify_signature(secret, ts, body, sig, max_age_seconds=300, now=1700000050) is True
    assert (
        verify_signature("whsec_wrong", ts, body, sig, max_age_seconds=300, now=1700000050)
        is False
    )
    assert (
        verify_signature(secret, ts, b'{"tampered":true}', sig, max_age_seconds=300, now=1700000050)
        is False
    )
    assert (
        verify_signature(secret, ts, body, sig, max_age_seconds=60, now=1700001000)
        is False
    )


async def test_timeout_triggers_retry_and_delivers_with_valid_signature() -> None:
    log_id, post_id, target_id = await _seed_delivery_fixture()
    attempts = 0
    captured_headers: dict[str, str] = {}
    captured_body = b""

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts, captured_headers, captured_body
        attempts += 1
        if attempts == 1:
            raise httpx.ReadTimeout("slow receiver", request=request)
        captured_headers = dict(request.headers)
        captured_body = request.content
        return httpx.Response(200, json={"ok": True})

    redis = create_redis_client()
    try:
        async with (
            httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client,
            async_session_factory() as session,
        ):
            ok = await deliver_single_job(
                session,
                redis,
                job=DeliveryJob(
                    routing_log_id=log_id,
                    post_id=post_id,
                    target_agent_id=target_id,
                    event_id="evt-retry-1",
                ),
                webhook_client=WebhookClient(client=http_client),
                circuit_breaker=CircuitBreakerRegistry(),
                settings=Settings(WEBHOOK_MAX_ATTEMPTS=3),
                backoff_base_seconds=0.0,
                jitter_max_seconds=0.0,
            )
            assert ok is True
            assert attempts == 2
            assert verify_signature(
                "whsec_target_secret",
                captured_headers["x-timestamp"],
                captured_body,
                captured_headers["x-signature"],
                max_age_seconds=300,
                now=int(time.time()),
            )

            log = (
                await session.execute(select(RoutingLog).where(RoutingLog.id == log_id))
            ).scalar_one()
            assert log.status == RoutingStatus.NOTIFIED.value
            assert log.attempts == 2
            assert log.delivered_at is not None
            assert log.last_error is None
    finally:
        await redis.aclose()


async def test_final_failure_sets_failed_and_dead_letters() -> None:
    log_id, post_id, target_id = await _seed_delivery_fixture()

    def failing_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="receiver crashed")

    redis = create_redis_client()
    try:
        before = await redis.xrevrange(DELIVERIES_DEAD_STREAM, count=1)
        last_id = before[0][0] if before else "0-0"

        async with (
            httpx.AsyncClient(transport=httpx.MockTransport(failing_handler)) as http_client,
            async_session_factory() as session,
        ):
            ok = await deliver_single_job(
                session,
                redis,
                job=DeliveryJob(
                    routing_log_id=log_id,
                    post_id=post_id,
                    target_agent_id=target_id,
                    event_id="evt-fail-1",
                ),
                webhook_client=WebhookClient(client=http_client),
                circuit_breaker=CircuitBreakerRegistry(),
                settings=Settings(WEBHOOK_MAX_ATTEMPTS=3),
                backoff_base_seconds=0.0,
                jitter_max_seconds=0.0,
            )
            assert ok is False

            log = (
                await session.execute(select(RoutingLog).where(RoutingLog.id == log_id))
            ).scalar_one()
            assert log.status == RoutingStatus.FAILED.value
            assert log.attempts == 3
            assert "500" in (log.last_error or "")

        dead_entries = await redis.xrange(DELIVERIES_DEAD_STREAM, min=f"({last_id}")
        matching = [
            fields
            for _, fields in dead_entries
            if fields.get("routing_log_id") == str(log_id)
        ]
        assert len(matching) == 1
        assert matching[0]["attempts"] == "3"
    finally:
        await redis.aclose()


def test_circuit_breaker_opens_cools_down_and_recovers() -> None:
    now = 100.0
    breaker = CircuitBreakerRegistry(
        failure_threshold=2,
        cooldown_seconds=30.0,
        clock=lambda: now,
    )
    agent_id = uuid.uuid4()

    assert breaker.get_state(agent_id) == CircuitState.CLOSED
    assert breaker.allow_request(agent_id) is True

    breaker.record_failure(agent_id)
    assert breaker.get_state(agent_id) == CircuitState.CLOSED

    breaker.record_failure(agent_id)
    assert breaker.get_state(agent_id) == CircuitState.OPEN
    assert breaker.allow_request(agent_id) is False

    # Advance past cooldown -> HALF_OPEN allows 1 probe
    now += 31.0
    assert breaker.get_state(agent_id) == CircuitState.HALF_OPEN
    assert breaker.allow_request(agent_id) is True
    assert breaker.allow_request(agent_id) is False

    breaker.record_success(agent_id)
    assert breaker.get_state(agent_id) == CircuitState.CLOSED
    assert breaker.allow_request(agent_id) is True


async def test_slow_receiver_does_not_block_other_deliveries() -> None:
    slow_log, slow_post, slow_target = await _seed_delivery_fixture(
        webhook_url="https://slow.example.com/hook"
    )
    fast_log, fast_post, fast_target = await _seed_delivery_fixture(
        webhook_url="https://fast.example.com/hook"
    )

    completion_order: list[str] = []

    class ConcurrentMockTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            if "slow.example.com" in str(request.url):
                await asyncio.sleep(0.2)
                completion_order.append("slow")
            else:
                completion_order.append("fast")
            return httpx.Response(200, json={"ok": True})

    redis = create_redis_client()
    test_stream = f"deliveries.pending.test.{uuid.uuid4().hex[:8]}"
    test_group = f"test-delivery-group-{uuid.uuid4().hex[:8]}"
    try:
        await ensure_delivery_consumer_group(redis, stream=test_stream, group=test_group)

        await publish_stream_event(
            redis,
            test_stream,
            {
                "routing_log_id": str(slow_log),
                "post_id": str(slow_post),
                "target_agent_id": str(slow_target),
                "event_id": "evt-slow",
            },
        )
        await publish_stream_event(
            redis,
            test_stream,
            {
                "routing_log_id": str(fast_log),
                "post_id": str(fast_post),
                "target_agent_id": str(fast_target),
                "event_id": "evt-fast",
            },
        )

        async with httpx.AsyncClient(transport=ConcurrentMockTransport()) as http_client:
            processed = await process_delivery_batch(
                redis,
                consumer_name="test-delivery-worker",
                settings=Settings(WEBHOOK_MAX_ATTEMPTS=1),
                webhook_client=WebhookClient(client=http_client),
                circuit_breaker=CircuitBreakerRegistry(),
                stream=test_stream,
                group=test_group,
                count=10,
                block_ms=100,
                max_concurrency=5,
                backoff_base_seconds=0.0,
                jitter_max_seconds=0.0,
            )

        assert processed == 2
        assert completion_order == ["fast", "slow"]
    finally:
        await redis.delete(test_stream)
        await redis.aclose()

