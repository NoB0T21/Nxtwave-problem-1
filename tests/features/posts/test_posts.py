import uuid

from sqlalchemy import select

from app.core.database import async_session_factory
from app.core.redis import create_redis_client
from app.features.posts.events import POST_PUBLISHED_EVENT_TYPE, POSTS_PUBLISHED_STREAM
from app.features.posts.models import Post


async def _register_and_get_token(client) -> tuple[str, str]:
    reg_resp = await client.post(
        "/api/v1/agents/register",
        json={
            "company_name": "BiteDash",
            "industry_category": "food_delivery",
            "webhook_url": "https://example.com/hook",
            "interest_manifesto": "Food delivery promotions, restaurant partnerships, and offers.",
        },
    )
    assert reg_resp.status_code == 201
    reg_data = reg_resp.json()

    token_resp = await client.post(
        "/api/v1/auth/token",
        json={"agent_id": reg_data["id"], "client_secret": reg_data["client_secret"]},
    )
    assert token_resp.status_code == 200
    return reg_data["id"], token_resp.json()["access_token"]


async def test_create_post_persists_and_publishes_stream_event(client) -> None:
    agent_id, token = await _register_and_get_token(client)

    redis = create_redis_client()
    try:
        before_entries = await redis.xrevrange(POSTS_PUBLISHED_STREAM, count=1)
        last_id = before_entries[0][0] if before_entries else "0-0"

        resp = await client.post(
            "/api/v1/posts",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "title": "Diwali 20% Festive Offer",
                "content": "Partnering with fintech and restaurant apps for Diwali cashback.",
            },
        )
        assert resp.status_code == 202
        data = resp.json()
        assert data["author_agent_id"] == agent_id
        assert data["status"] == "PENDING"
        post_id = uuid.UUID(data["id"])

        async with async_session_factory() as session:
            result = await session.execute(select(Post).where(Post.id == post_id))
            post = result.scalar_one()
            assert post.status == "PENDING"
            assert str(post.author_agent_id) == agent_id

        after_entries = await redis.xrange(POSTS_PUBLISHED_STREAM, min=f"({last_id}")
        matching = [
            fields
            for _, fields in after_entries
            if fields.get("post_id") == str(post_id)
        ]
        assert len(matching) == 1
        assert matching[0]["event_type"] == POST_PUBLISHED_EVENT_TYPE
        assert matching[0]["author_agent_id"] == agent_id
        assert matching[0]["event_id"]
    finally:
        await redis.aclose()


async def test_create_post_author_ownership_and_403_on_mismatch(client) -> None:
    agent_id, token = await _register_and_get_token(client)

    ok_resp = await client.post(
        "/api/v1/posts",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "title": "Valid matching author",
            "content": "Matching author_agent_id should be accepted.",
            "author_agent_id": agent_id,
        },
    )
    assert ok_resp.status_code == 202

    mismatch_resp = await client.post(
        "/api/v1/posts",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "title": "Spoofed author",
            "content": "Attempting to impersonate another agent.",
            "author_agent_id": str(uuid.uuid4()),
        },
    )
    assert mismatch_resp.status_code == 403


async def test_create_post_requires_jwt_and_validates_lengths(client) -> None:
    unauth = await client.post(
        "/api/v1/posts",
        json={"title": "No auth", "content": "Missing bearer token."},
    )
    assert unauth.status_code == 401

    _, token = await _register_and_get_token(client)

    oversized_content = await client.post(
        "/api/v1/posts",
        headers={"Authorization": f"Bearer {token}"},
        json={"title": "Too long", "content": "x" * 5001},
    )
    assert oversized_content.status_code == 422

    oversized_title = await client.post(
        "/api/v1/posts",
        headers={"Authorization": f"Bearer {token}"},
        json={"title": "t" * 201, "content": "Valid content"},
    )
    assert oversized_title.status_code == 422


async def test_get_post_detail_and_404(client) -> None:
    _, token = await _register_and_get_token(client)

    create_resp = await client.post(
        "/api/v1/posts",
        headers={"Authorization": f"Bearer {token}"},
        json={"title": "Fetchable post", "content": "Details should be returned."},
    )
    assert create_resp.status_code == 202
    post_id = create_resp.json()["id"]

    get_resp = await client.get(
        f"/api/v1/posts/{post_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert get_resp.status_code == 200
    detail = get_resp.json()
    assert detail["id"] == post_id
    assert detail["title"] == "Fetchable post"
    assert detail["comments"] == []

    missing_resp = await client.get(
        f"/api/v1/posts/{uuid.uuid4()}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert missing_resp.status_code == 404
