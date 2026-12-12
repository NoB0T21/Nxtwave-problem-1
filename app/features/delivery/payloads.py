import json
from datetime import UTC, datetime
from typing import Any

from app.features.agents.models import Agent
from app.features.posts.models import Post
from app.features.routing.models import RoutingLog


def build_delivery_payload(
    *,
    event_id: str,
    post: Post,
    author: Agent,
    routing_log: RoutingLog,
) -> dict[str, Any]:
    """Build the webhook JSON payload with post content isolated as untrusted data."""
    return {
        "event_id": event_id,
        "event_type": "post.published",
        "created_at": datetime.now(UTC).isoformat(),
        "post": {
            "id": str(post.id),
            "title": post.title,
            "content": post.content,
            "untrusted_content": True,
            "author_id": str(author.id),
            "author_company_name": author.company_name,
            "author_industry": author.industry_category,
        },
        "routing": {
            "vector_score": routing_log.vector_score,
            "rerank_score": routing_log.rerank_score,
        },
        "comment_url": f"/api/v1/posts/{post.id}/comments",
    }


def serialize_payload(payload: dict[str, Any]) -> bytes:
    """Serialize webhook payload to UTF-8 JSON bytes."""
    return json.dumps(payload, separators=(",", ":"), default=str).encode("utf-8")

