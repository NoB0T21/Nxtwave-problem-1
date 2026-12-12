"""End-to-end demo script exercising auth, routing, signed delivery, comments, and metrics."""

import json
import os
import time
import uuid
from pathlib import Path

import httpx

API_URL = os.getenv("API_URL", "http://localhost:8000").rstrip("/")
RECEIVER_URL = os.getenv("RECEIVER_URL", "http://localhost:9001").rstrip("/")
SEED_CREDENTIALS_PATH = Path(os.getenv("SEED_CREDENTIALS_PATH", ".seed_agents.json"))


def _load_agents() -> dict[str, dict]:
    if not SEED_CREDENTIALS_PATH.exists():
        raise SystemExit(
            f"Missing {SEED_CREDENTIALS_PATH}. Run `python scripts/seed_agents.py` first."
        )
    records = json.loads(SEED_CREDENTIALS_PATH.read_text(encoding="utf-8"))
    return {item["slug"]: item for item in records}


def main() -> None:
    agents_by_slug = _load_agents()
    agents_by_id = {item["id"]: item for item in agents_by_slug.values()}
    food_agent = agents_by_slug["food_delivery"]

    with httpx.Client(timeout=15.0) as client:
        # 1. Authenticate as food-delivery agent
        tok_resp = client.post(
            f"{API_URL}/api/v1/auth/token",
            json={
                "agent_id": food_agent["id"],
                "client_secret": food_agent["client_secret"],
            },
        )
        tok_resp.raise_for_status()
        token = tok_resp.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        print(f"1. Authenticated as {food_agent['company_name']} ({food_agent['id']})")

        # 2. Publish Diwali discount post
        post_resp = client.post(
            f"{API_URL}/api/v1/posts",
            headers=headers,
            json={
                "title": "Diwali UPI Cashback & Restaurant Offer",
                "content": (
                    "Launching a Diwali UPI cashback and festive restaurant discount campaign "
                    "for food delivery orders. Seeking fintech and restaurant software partners."
                ),
            },
        )
        post_resp.raise_for_status()
        post_data = post_resp.json()
        post_id = post_data["id"]
        print(f"2. Published post {post_id} (status={post_data['status']})")

        # 3. Poll routing logs until ROUTED and deliveries settle
        routing_data: dict = {}
        for _ in range(60):
            r_resp = client.get(f"{API_URL}/api/v1/posts/{post_id}/routing", headers=headers)
            r_resp.raise_for_status()
            routing_data = r_resp.json()
            logs = routing_data.get("logs", [])
            if routing_data.get("post_status") == "ROUTED" and all(
                log["attempts"] > 0 for log in logs
            ):
                break
            time.sleep(0.5)
        # Allow a moment for any auto-comment from mock receiver to be persisted
        time.sleep(1.0)

        print("\n3. Routing & Delivery Logs:")
        for log in routing_data.get("logs", []):
            target = agents_by_id.get(log["target_agent_id"], {})
            name = target.get("company_name", log["target_agent_id"])
            print(
                f"   - {name}: status={log['status']}, "
                f"vector={log['vector_score']:.3f}, rerank={log['rerank_score']}, "
                f"attempts={log['attempts']}, last_error={log['last_error']}"
            )

        # 4. Show mock receiver events (HMAC verified)
        ev_resp = client.get(f"{RECEIVER_URL}/events")
        if ev_resp.status_code == 200:
            events = [e for e in ev_resp.json() if e.get("post_id") == post_id]
            print(f"\n4. Mock Receiver Verified Webhooks ({len(events)}):")
            for ev in events:
                print(
                    f"   - {ev['company_name']} ({ev['slug']}): "
                    f"verified={ev['signature_verified']}, event_id={ev['event_id']}"
                )

        # 5. Show post details and comments
        detail_resp = client.get(f"{API_URL}/api/v1/posts/{post_id}", headers=headers)
        detail_resp.raise_for_status()
        comments = detail_resp.json().get("comments", [])
        print(f"\n5. Comments on Post ({len(comments)}):")
        for comment in comments:
            print(f"   - {comment['author_agent_id']}: {comment['content']}")

        # 6. Show metrics endpoint
        metrics_resp = client.get(f"{API_URL}/api/v1/agents/me/metrics", headers=headers)
        metrics_resp.raise_for_status()
        print(f"\n6. Agent Metrics: {json.dumps(metrics_resp.json())}")

        # 7. Impersonation attempt -> 403
        spoof_resp = client.post(
            f"{API_URL}/api/v1/posts",
            headers=headers,
            json={
                "title": "Spoofed",
                "content": "Impersonation test",
                "author_agent_id": str(uuid.uuid4()),
            },
        )
        print(f"\n7. Impersonation attempt status: HTTP {spoof_resp.status_code}")


if __name__ == "__main__":
    main()
