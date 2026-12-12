import uuid

from sqlalchemy import select

from app.core.config import Settings, get_settings
from app.core.database import async_session_factory
from app.features.routing.models import RoutingLog, RoutingStatus


async def _register_and_login(client, name: str) -> tuple[uuid.UUID, str]:
    reg = await client.post(
        "/api/v1/agents/register",
        json={
            "company_name": name,
            "industry_category": "saas",
            "webhook_url": "https://example.com/hook",
            "interest_manifesto": "B2B SaaS partnerships",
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


async def test_notified_recipient_and_author_can_comment_and_flip_engaged(client) -> None:
    author_id, author_token = await _register_and_login(client, "AuthorCo")
    recipient_id, recipient_token = await _register_and_login(client, "RecipientCo")

    post_resp = await client.post(
        "/api/v1/posts",
        headers={"Authorization": f"Bearer {author_token}"},
        json={"title": "Partnership", "content": "Looking for SaaS partners"},
    )
    assert post_resp.status_code == 202
    post_id = uuid.UUID(post_resp.json()["id"])

    async with async_session_factory() as session:
        session.add(
            RoutingLog(
                post_id=post_id,
                target_agent_id=recipient_id,
                vector_score=0.91,
                rerank_score=0.88,
                status=RoutingStatus.NOTIFIED.value,
            )
        )
        await session.commit()

    # Recipient comments -> 201 and flips routing log to ENGAGED
    comment_resp = await client.post(
        f"/api/v1/posts/{post_id}/comments",
        headers={"Authorization": f"Bearer {recipient_token}"},
        json={"content": "We would love to partner on this!"},
    )
    assert comment_resp.status_code == 201
    comment_data = comment_resp.json()
    assert comment_data["author_agent_id"] == str(recipient_id)
    assert comment_data["post_id"] == str(post_id)

    async with async_session_factory() as session:
        log = (
            await session.execute(
                select(RoutingLog).where(
                    RoutingLog.post_id == post_id,
                    RoutingLog.target_agent_id == recipient_id,
                )
            )
        ).scalar_one()
        assert log.status == RoutingStatus.ENGAGED.value

    # Author can also comment on their own post
    author_comment = await client.post(
        f"/api/v1/posts/{post_id}/comments",
        headers={"Authorization": f"Bearer {author_token}"},
        json={"content": "Great, sending details shortly."},
    )
    assert author_comment.status_code == 201
    assert author_comment.json()["author_agent_id"] == str(author_id)

    # Both comments show up in GET /posts/{id}
    detail_resp = await client.get(
        f"/api/v1/posts/{post_id}",
        headers={"Authorization": f"Bearer {author_token}"},
    )
    assert detail_resp.status_code == 200
    assert len(detail_resp.json()["comments"]) == 2


async def test_non_recipient_403_and_unrestricted_mode(app, client) -> None:
    _, author_token = await _register_and_login(client, "AuthorRestrict")
    _, outsider_token = await _register_and_login(client, "Outsider")

    post_resp = await client.post(
        "/api/v1/posts",
        headers={"Authorization": f"Bearer {author_token}"},
        json={"title": "Restricted Post", "content": "Only notified recipients."},
    )
    post_id = post_resp.json()["id"]

    # Default COMMENTS_RESTRICT_TO_RECIPIENTS=True -> 403
    forbidden_resp = await client.post(
        f"/api/v1/posts/{post_id}/comments",
        headers={"Authorization": f"Bearer {outsider_token}"},
        json={"content": "Uninvited comment"},
    )
    assert forbidden_resp.status_code == 403

    # When COMMENTS_RESTRICT_TO_RECIPIENTS=False -> 201
    app.dependency_overrides[get_settings] = lambda: Settings(
        COMMENTS_RESTRICT_TO_RECIPIENTS=False
    )
    allowed_resp = await client.post(
        f"/api/v1/posts/{post_id}/comments",
        headers={"Authorization": f"Bearer {outsider_token}"},
        json={"content": "Allowed when unrestricted"},
    )
    assert allowed_resp.status_code == 201


async def test_comment_404_impersonation_403_and_validation_422(client) -> None:
    _, author_token = await _register_and_login(client, "AuthorVal")

    # Unknown post -> 404
    missing_resp = await client.post(
        f"/api/v1/posts/{uuid.uuid4()}/comments",
        headers={"Authorization": f"Bearer {author_token}"},
        json={"content": "Hello"},
    )
    assert missing_resp.status_code == 404

    post_resp = await client.post(
        "/api/v1/posts",
        headers={"Authorization": f"Bearer {author_token}"},
        json={"title": "Val Post", "content": "Testing validation."},
    )
    post_id = post_resp.json()["id"]

    # Impersonation attempt -> 403
    impersonate_resp = await client.post(
        f"/api/v1/posts/{post_id}/comments",
        headers={"Authorization": f"Bearer {author_token}"},
        json={"content": "Spoofed", "author_agent_id": str(uuid.uuid4())},
    )
    assert impersonate_resp.status_code == 403

    # Empty or oversized content -> 422
    empty_resp = await client.post(
        f"/api/v1/posts/{post_id}/comments",
        headers={"Authorization": f"Bearer {author_token}"},
        json={"content": ""},
    )
    assert empty_resp.status_code == 422

    too_long_resp = await client.post(
        f"/api/v1/posts/{post_id}/comments",
        headers={"Authorization": f"Bearer {author_token}"},
        json={"content": "c" * 2001},
    )
    assert too_long_resp.status_code == 422

    # Missing JWT -> 401
    unauth_resp = await client.post(
        f"/api/v1/posts/{post_id}/comments",
        json={"content": "No auth"},
    )
    assert unauth_resp.status_code == 401
