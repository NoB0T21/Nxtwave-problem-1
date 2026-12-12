import uuid
from datetime import UTC, datetime, timedelta

import jwt
from sqlalchemy import select, update

from app.core.config import Settings, get_settings
from app.core.database import async_session_factory
from app.features.agents.models import Agent


async def _register_sample_agent(client, **overrides):
    payload = {
        "company_name": "PayPulse Fintech",
        "industry_category": "Fintech",
        "webhook_url": "https://example.com/webhooks/posts",
        "interest_manifesto": "Interested in UPI cashback, merchant payments, and festive offers.",
        "blocked_industries": ["Gambling"],
        "blocked_domains": ["spam.example"],
    }
    payload.update(overrides)
    return await client.post("/api/v1/agents/register", json=payload)


async def test_register_token_and_authenticated_me_end_to_end(client) -> None:
    reg_resp = await _register_sample_agent(client)
    assert reg_resp.status_code == 201
    reg_data = reg_resp.json()

    agent_id = uuid.UUID(reg_data["id"])
    assert reg_data["company_name"] == "PayPulse Fintech"
    assert reg_data["industry_category"] == "fintech"
    assert reg_data["client_secret"]
    assert reg_data["webhook_secret"]
    assert reg_data["client_secret"] != reg_data["webhook_secret"]

    async with async_session_factory() as session:
        result = await session.execute(select(Agent).where(Agent.id == agent_id))
        agent = result.scalar_one()
        assert agent.client_secret_hash != reg_data["client_secret"]
        assert len(agent.interest_embedding) == 1536
        assert agent.blocked_industries == ["gambling"]

    token_resp = await client.post(
        "/api/v1/auth/token",
        json={
            "agent_id": reg_data["id"],
            "client_secret": reg_data["client_secret"],
        },
    )
    assert token_resp.status_code == 200
    token_data = token_resp.json()
    assert token_data["token_type"] == "bearer"
    assert token_data["expires_in"] > 0

    me_resp = await client.get(
        "/api/v1/agents/me",
        headers={"Authorization": f"Bearer {token_data['access_token']}"},
    )
    assert me_resp.status_code == 200
    me_data = me_resp.json()
    assert me_data["id"] == reg_data["id"]
    assert me_data["company_name"] == "PayPulse Fintech"
    assert "client_secret_hash" not in me_data
    assert "webhook_secret" not in me_data


async def test_wrong_secret_and_unknown_agent_return_401(client) -> None:
    reg_resp = await _register_sample_agent(client)
    assert reg_resp.status_code == 201
    agent_id = reg_resp.json()["id"]

    wrong_secret = await client.post(
        "/api/v1/auth/token",
        json={"agent_id": agent_id, "client_secret": "wrong-secret"},
    )
    assert wrong_secret.status_code == 401

    unknown_agent = await client.post(
        "/api/v1/auth/token",
        json={"agent_id": str(uuid.uuid4()), "client_secret": "any-secret"},
    )
    assert unknown_agent.status_code == 401


async def test_expired_tampered_and_missing_jwt_return_401(client) -> None:
    reg_resp = await _register_sample_agent(client)
    agent_id = reg_resp.json()["id"]
    settings = get_settings()

    missing = await client.get("/api/v1/agents/me")
    assert missing.status_code == 401

    expired_payload = {
        "sub": agent_id,
        "iat": int((datetime.now(UTC) - timedelta(hours=2)).timestamp()),
        "exp": int((datetime.now(UTC) - timedelta(hours=1)).timestamp()),
    }
    expired_token = jwt.encode(expired_payload, settings.JWT_SECRET, algorithm="HS256")
    expired_resp = await client.get(
        "/api/v1/agents/me",
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert expired_resp.status_code == 401

    tampered_token = jwt.encode(
        {
            "sub": agent_id,
            "iat": int(datetime.now(UTC).timestamp()),
            "exp": int((datetime.now(UTC) + timedelta(minutes=30)).timestamp()),
        },
        "wrong-signing-secret-with-at-least-32-bytes",
        algorithm="HS256",
    )
    tampered_resp = await client.get(
        "/api/v1/agents/me",
        headers={"Authorization": f"Bearer {tampered_token}"},
    )
    assert tampered_resp.status_code == 401


async def test_inactive_agent_rejected_for_token_and_bearer_calls(client) -> None:
    reg_resp = await _register_sample_agent(client)
    reg_data = reg_resp.json()
    agent_id = uuid.UUID(reg_data["id"])

    token_resp = await client.post(
        "/api/v1/auth/token",
        json={"agent_id": reg_data["id"], "client_secret": reg_data["client_secret"]},
    )
    assert token_resp.status_code == 200
    token = token_resp.json()["access_token"]

    async with async_session_factory() as session:
        await session.execute(
            update(Agent).where(Agent.id == agent_id).values(is_active=False)
        )
        await session.commit()

    me_resp = await client.get(
        "/api/v1/agents/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_resp.status_code == 401

    token_again = await client.post(
        "/api/v1/auth/token",
        json={"agent_id": reg_data["id"], "client_secret": reg_data["client_secret"]},
    )
    assert token_again.status_code == 401


async def test_webhook_ssrf_and_scheme_validation(app, client) -> None:
    strict_settings = Settings(
        ALLOW_INSECURE_WEBHOOKS=False,
        ALLOW_PRIVATE_WEBHOOKS=False,
    )
    app.dependency_overrides[get_settings] = lambda: strict_settings

    # Non-HTTPS rejected
    http_resp = await _register_sample_agent(client, webhook_url="http://example.com/hook")
    assert http_resp.status_code == 422

    # Embedded credentials rejected
    creds_resp = await _register_sample_agent(
        client,
        webhook_url="https://user:pass@example.com/hook",
    )
    assert creds_resp.status_code == 422

    # Private / loopback IP rejected
    loopback_resp = await _register_sample_agent(
        client,
        webhook_url="https://127.0.0.1/hook",
    )
    assert loopback_resp.status_code == 422

    private_resp = await _register_sample_agent(
        client,
        webhook_url="https://10.0.0.1/hook",
    )
    assert private_resp.status_code == 422
