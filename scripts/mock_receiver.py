"""Mock webhook receiver for local demos.

Verifies HMAC-SHA256 signatures (`X-Signature`, `X-Timestamp`, `X-Event-Id`)
against credentials saved by `scripts/seed_agents.py`, logs received events,
and optionally posts an automated comment back to the API.
"""

import json
import logging
import os
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, Header, HTTPException, Request, status

from app.features.delivery.signer import verify_signature

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("mock_receiver")

API_URL = os.getenv("API_URL", "http://api:8000").rstrip("/")
SEED_CREDENTIALS_PATH = Path(os.getenv("SEED_CREDENTIALS_PATH", ".seed_agents.json"))
AUTO_COMMENT_SLUGS = {
    s.strip()
    for s in os.getenv("AUTO_COMMENT_SLUGS", "fintech").split(",")
    if s.strip()
}

app = FastAPI(title="Mock Agent Webhook Receiver")
RECEIVED_EVENTS: list[dict[str, Any]] = []


def _load_agent_by_slug(slug: str) -> dict[str, Any] | None:
    if not SEED_CREDENTIALS_PATH.exists():
        return None
    agents = json.loads(SEED_CREDENTIALS_PATH.read_text(encoding="utf-8"))
    for agent in agents:
        if agent.get("slug") == slug:
            return agent
    return None


async def _post_auto_comment(agent: dict[str, Any], payload: dict[str, Any]) -> None:
    comment_path = payload.get("comment_url")
    if not comment_path:
        return

    async with httpx.AsyncClient(timeout=10.0) as client:
        tok_resp = await client.post(
            f"{API_URL}/api/v1/auth/token",
            json={
                "agent_id": agent["id"],
                "client_secret": agent["client_secret"],
            },
        )
        if tok_resp.status_code != 200:
            logger.warning("Auto-comment auth failed for %s: %s", agent["slug"], tok_resp.text)
            return

        token = tok_resp.json()["access_token"]
        post_title = payload.get("post", {}).get("title", "your post")
        comment_resp = await client.post(
            f"{API_URL}{comment_path}",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "content": (
                    f"[{agent['company_name']}] Verified webhook for '{post_title}' "
                    "— interested in co-marketing cashback!"
                )
            },
        )
        logger.info(
            "Auto-comment from %s -> HTTP %s",
            agent["slug"],
            comment_resp.status_code,
        )


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/events")
async def list_events() -> list[dict[str, Any]]:
    return RECEIVED_EVENTS


@app.post("/webhooks/{slug}")
async def receive_webhook(
    slug: str,
    request: Request,
    x_signature: str = Header(default=""),
    x_timestamp: str = Header(default=""),
    x_event_id: str = Header(default=""),
) -> dict[str, Any]:
    raw_body = await request.body()
    agent = _load_agent_by_slug(slug)
    if agent is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown receiver slug: {slug}",
        )

    if not verify_signature(agent["webhook_secret"], x_timestamp, raw_body, x_signature):
        logger.warning("Invalid HMAC signature for slug=%s event_id=%s", slug, x_event_id)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid webhook signature.",
        )

    payload = json.loads(raw_body.decode("utf-8"))
    record = {
        "slug": slug,
        "company_name": agent["company_name"],
        "event_id": x_event_id,
        "post_id": payload.get("post", {}).get("id"),
        "post_title": payload.get("post", {}).get("title"),
        "routing": payload.get("routing"),
        "signature_verified": True,
    }
    RECEIVED_EVENTS.append(record)
    logger.info(
        "Verified webhook for %s (event_id=%s, post=%s, scores=%s)",
        slug,
        x_event_id,
        record["post_id"],
        record["routing"],
    )

    if slug in AUTO_COMMENT_SLUGS:
        await _post_auto_comment(agent, payload)

    return {"received": True, "slug": slug, "event_id": x_event_id}
