import json
import uuid

import httpx
from sqlalchemy import select

from app.core.config import Settings
from app.core.database import async_session_factory
from app.core.redis import create_redis_client
from app.features.delivery.circuit_breaker import CircuitBreakerRegistry
from app.features.delivery.client import WebhookClient
from app.features.delivery.consumer import deliver_single_job
from app.features.delivery.models import DeliveryJob
from app.features.delivery.signer import verify_signature
from app.features.embeddings import FakeEmbedder
from app.features.moderation import FakeModerationProvider, ModerationService
from app.features.routing.models import RoutingLog
from app.features.routing.rerank import FakeReranker
from app.features.routing.service import route_post


async def test_full_end_to_end_register_post_route_deliver_comment_metrics(client) -> None:
    """E2E: register -> token -> post -> route -> signed delivery -> comment -> metrics."""
    tag = uuid.uuid4().hex[:8]

    # 1. Register author and recipient agents
    author_reg = await client.post(
        "/api/v1/agents/register",
        json={
            "company_name": f"FoodCo-{tag}",
            "industry_category": "food_delivery",
            "webhook_url": f"https://food-{tag}.example.com/hook",
            "interest_manifesto": f"Food delivery campaigns and restaurant promos {tag}",
        },
    )
    assert author_reg.status_code == 201
    author_data = author_reg.json()

    recipient_reg = await client.post(
        "/api/v1/agents/register",
        json={
            "company_name": f"PayCo-{tag}",
            "industry_category": "fintech",
            "webhook_url": f"https://pay-{tag}.example.com/hook",
            "interest_manifesto": f"Diwali UPI cashback restaurant food delivery offer {tag}",
        },
    )
    assert recipient_reg.status_code == 201
    recipient_data = recipient_reg.json()

    # 2. Authenticate both agents
    author_tok = (
        await client.post(
            "/api/v1/auth/token",
            json={
                "agent_id": author_data["id"],
                "client_secret": author_data["client_secret"],
            },
        )
    ).json()["access_token"]
    recipient_tok = (
        await client.post(
            "/api/v1/auth/token",
            json={
                "agent_id": recipient_data["id"],
                "client_secret": recipient_data["client_secret"],
            },
        )
    ).json()["access_token"]

    # 3. Author publishes a post
    post_resp = await client.post(
        "/api/v1/posts",
        headers={"Authorization": f"Bearer {author_tok}"},
        json={
            "title": f"Diwali UPI cashback offer {tag}",
            "content": f"Looking for restaurant and food delivery cashback partners {tag}.",
        },
    )
    assert post_resp.status_code == 202
    post_id = uuid.UUID(post_resp.json()["id"])

    # 4. Route the post and deliver to a local mock receiver transport
    delivered_payloads: list[dict] = []

    def receiver_handler(request: httpx.Request) -> httpx.Response:
        sig = request.headers["x-signature"]
        ts = request.headers["x-timestamp"]
        assert verify_signature(recipient_data["webhook_secret"], ts, request.content, sig)
        delivered_payloads.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"ok": True})

    redis = create_redis_client()
    try:
        async with async_session_factory() as session:
            await route_post(
                session,
                redis,
                post_id=post_id,
                embedder=FakeEmbedder(),
                reranker=FakeReranker(),
                moderation_service=ModerationService(provider=FakeModerationProvider()),
                settings=Settings(ROUTING_RERANK_THRESHOLD=0.65),
                event_id=f"e2e-{tag}",
            )

            log = (
                await session.execute(
                    select(RoutingLog).where(
                        RoutingLog.post_id == post_id,
                        RoutingLog.target_agent_id == uuid.UUID(recipient_data["id"]),
                    )
                )
            ).scalar_one()

            async with httpx.AsyncClient(
                transport=httpx.MockTransport(receiver_handler)
            ) as http_client:
                delivered = await deliver_single_job(
                    session,
                    redis,
                    job=DeliveryJob(
                        routing_log_id=log.id,
                        post_id=post_id,
                        target_agent_id=uuid.UUID(recipient_data["id"]),
                        event_id=f"e2e-{tag}",
                    ),
                    webhook_client=WebhookClient(client=http_client),
                    circuit_breaker=CircuitBreakerRegistry(),
                    settings=Settings(WEBHOOK_MAX_ATTEMPTS=2),
                    backoff_base_seconds=0.0,
                    jitter_max_seconds=0.0,
                )
            assert delivered is True
    finally:
        await redis.aclose()

    assert len(delivered_payloads) == 1
    comment_url = delivered_payloads[0]["comment_url"]

    # 5. Recipient comments via comment_url from webhook payload
    comment_resp = await client.post(
        comment_url,
        headers={"Authorization": f"Bearer {recipient_tok}"},
        json={"content": "Verified webhook and excited to co-market!"},
    )
    assert comment_resp.status_code == 201

    # 6. Author checks routing logs and metrics
    routing_view = await client.get(
        f"/api/v1/posts/{post_id}/routing",
        headers={"Authorization": f"Bearer {author_tok}"},
    )
    assert routing_view.status_code == 200
    statuses = {
        item["target_agent_id"]: item["status"] for item in routing_view.json()["logs"]
    }
    assert statuses[recipient_data["id"]] == "ENGAGED"

    metrics_resp = await client.get(
        "/api/v1/agents/me/metrics",
        headers={"Authorization": f"Bearer {author_tok}"},
    )
    assert metrics_resp.status_code == 200
    metrics = metrics_resp.json()
    assert metrics["comments_received"] == 1
    assert metrics["engaged_notifications"] == 1
    assert metrics["engagement_ratio"] > 0.0
