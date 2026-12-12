import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.database import async_session_factory
from app.features.comments.models import Comment
from app.features.feedback.sweeper import sweep_ignored_logs
from app.features.routing.models import RoutingLog, RoutingStatus


async def _register_and_login(client, name: str) -> tuple[uuid.UUID, str]:
    reg = await client.post(
        "/api/v1/agents/register",
        json={
            "company_name": name,
            "industry_category": "fintech",
            "webhook_url": "https://example.com/hook",
            "interest_manifesto": "Fintech and payments",
        },
    )
    assert reg.status_code == 201
    reg_data = reg.json()
    tok = await client.post(
        "/api/v1/auth/token",
        json={"agent_id": reg_data["id"], "client_secret": reg_data["client_secret"]},
    )
    assert tok.status_code == 200
    return uuid.UUID(reg_data["id"]), tok.json()["access_token"]


async def test_post_routing_endpoint_author_only_and_404(client) -> None:
    _, author_token = await _register_and_login(client, "RoutingAuthor")
    r1_id, r1_token = await _register_and_login(client, "RoutingRecip1")

    post_resp = await client.post(
        "/api/v1/posts",
        headers={"Authorization": f"Bearer {author_token}"},
        json={"title": "Offer", "content": "Cashback campaign"},
    )
    post_id = uuid.UUID(post_resp.json()["id"])

    async with async_session_factory() as session:
        session.add(
            RoutingLog(
                post_id=post_id,
                target_agent_id=r1_id,
                vector_score=0.93,
                rerank_score=0.87,
                status=RoutingStatus.NOTIFIED.value,
            )
        )
        await session.commit()

    author_resp = await client.get(
        f"/api/v1/posts/{post_id}/routing",
        headers={"Authorization": f"Bearer {author_token}"},
    )
    assert author_resp.status_code == 200
    data = author_resp.json()
    assert data["post_id"] == str(post_id)
    assert len(data["logs"]) == 1
    assert data["logs"][0]["target_agent_id"] == str(r1_id)
    assert data["logs"][0]["vector_score"] == 0.93
    assert data["logs"][0]["rerank_score"] == 0.87
    assert data["logs"][0]["status"] == "NOTIFIED"

    non_author_resp = await client.get(
        f"/api/v1/posts/{post_id}/routing",
        headers={"Authorization": f"Bearer {r1_token}"},
    )
    assert non_author_resp.status_code == 403

    missing_resp = await client.get(
        f"/api/v1/posts/{uuid.uuid4()}/routing",
        headers={"Authorization": f"Bearer {author_token}"},
    )
    assert missing_resp.status_code == 404


async def test_agent_metrics_engagement_ratio(client) -> None:
    author_id, author_token = await _register_and_login(client, "MetricsAuthor")
    r1_id, _ = await _register_and_login(client, "MetricsR1")
    r2_id, _ = await _register_and_login(client, "MetricsR2")
    r3_id, _ = await _register_and_login(client, "MetricsR3")
    r4_id, _ = await _register_and_login(client, "MetricsR4")

    # Zero notifications -> engagement_ratio == 0.0
    empty_metrics = await client.get(
        "/api/v1/agents/me/metrics",
        headers={"Authorization": f"Bearer {author_token}"},
    )
    assert empty_metrics.status_code == 200
    assert empty_metrics.json()["engagement_ratio"] == 0.0

    post_resp = await client.post(
        "/api/v1/posts",
        headers={"Authorization": f"Bearer {author_token}"},
        json={"title": "Metrics Post", "content": "Testing engagement ratio"},
    )
    post_id = uuid.UUID(post_resp.json()["id"])

    async with async_session_factory() as session:
        session.add_all(
            [
                RoutingLog(
                    post_id=post_id,
                    target_agent_id=r1_id,
                    vector_score=0.9,
                    rerank_score=0.9,
                    status=RoutingStatus.ENGAGED.value,
                ),
                RoutingLog(
                    post_id=post_id,
                    target_agent_id=r2_id,
                    vector_score=0.85,
                    rerank_score=0.8,
                    status=RoutingStatus.NOTIFIED.value,
                ),
                RoutingLog(
                    post_id=post_id,
                    target_agent_id=r3_id,
                    vector_score=0.82,
                    rerank_score=0.78,
                    status=RoutingStatus.IGNORED.value,
                ),
                RoutingLog(
                    post_id=post_id,
                    target_agent_id=r4_id,
                    vector_score=0.81,
                    rerank_score=0.76,
                    status=RoutingStatus.FAILED.value,
                ),
                Comment(post_id=post_id, author_agent_id=r1_id, content="Interested!"),
                # Author's own reply should not inflate comments_received
                Comment(post_id=post_id, author_agent_id=author_id, content="Thanks!"),
            ]
        )
        await session.commit()

    metrics_resp = await client.get(
        "/api/v1/agents/me/metrics",
        headers={"Authorization": f"Bearer {author_token}"},
    )
    assert metrics_resp.status_code == 200
    metrics = metrics_resp.json()
    assert metrics["posts_published"] == 1
    assert metrics["notifications_sent"] == 3  # ENGAGED + NOTIFIED + IGNORED (excludes FAILED)
    assert metrics["comments_received"] == 1
    assert metrics["engaged_notifications"] == 1
    assert metrics["ignored_notifications"] == 1
    assert metrics["failed_notifications"] == 1
    assert metrics["engagement_ratio"] == round(1 / 3, 4)


async def test_sweeper_marks_stale_notified_logs_ignored(client) -> None:
    _, author_token = await _register_and_login(client, "SweepAuthor")
    r_old_id, _ = await _register_and_login(client, "SweepOld")
    r_fresh_id, _ = await _register_and_login(client, "SweepFresh")
    r_engaged_id, _ = await _register_and_login(client, "SweepEngaged")

    post_resp = await client.post(
        "/api/v1/posts",
        headers={"Authorization": f"Bearer {author_token}"},
        json={"title": "Sweep Post", "content": "Testing IGNORED sweep"},
    )
    post_id = uuid.UUID(post_resp.json()["id"])

    now = datetime.now(UTC)
    stale_time = now - timedelta(hours=30)
    fresh_time = now - timedelta(hours=2)

    async with async_session_factory() as session:
        old_log = RoutingLog(
            post_id=post_id,
            target_agent_id=r_old_id,
            vector_score=0.9,
            rerank_score=0.85,
            status=RoutingStatus.NOTIFIED.value,
            delivered_at=stale_time,
        )
        fresh_log = RoutingLog(
            post_id=post_id,
            target_agent_id=r_fresh_id,
            vector_score=0.9,
            rerank_score=0.85,
            status=RoutingStatus.NOTIFIED.value,
            delivered_at=fresh_time,
        )
        engaged_log = RoutingLog(
            post_id=post_id,
            target_agent_id=r_engaged_id,
            vector_score=0.9,
            rerank_score=0.85,
            status=RoutingStatus.ENGAGED.value,
            delivered_at=stale_time,
        )
        session.add_all([old_log, fresh_log, engaged_log])
        await session.commit()
        old_id, fresh_id, engaged_id = old_log.id, fresh_log.id, engaged_log.id

        updated_count = await sweep_ignored_logs(
            session,
            engagement_window_hours=24,
            now=now,
        )
        assert updated_count >= 1

        refreshed_old = (
            await session.execute(select(RoutingLog).where(RoutingLog.id == old_id))
        ).scalar_one()
        refreshed_fresh = (
            await session.execute(select(RoutingLog).where(RoutingLog.id == fresh_id))
        ).scalar_one()
        refreshed_engaged = (
            await session.execute(select(RoutingLog).where(RoutingLog.id == engaged_id))
        ).scalar_one()

        assert refreshed_old.status == RoutingStatus.IGNORED.value
        assert refreshed_fresh.status == RoutingStatus.NOTIFIED.value
        assert refreshed_engaged.status == RoutingStatus.ENGAGED.value
