from urllib.parse import urlparse

from sqlalchemy import ColumnElement, not_

from app.features.agents.models import Agent


def extract_domain(url: str) -> str:
    """Extract normalized lowercase hostname from a URL."""
    parsed = urlparse(url.strip())
    return (parsed.hostname or "").strip().lower()


def build_eligibility_conditions(
    *,
    author: Agent,
    global_blocked_industries: list[str],
) -> list[ColumnElement[bool]]:
    """Build SQLAlchemy WHERE predicates for routing eligibility."""
    author_industry = author.industry_category.strip().lower()
    author_domain = extract_domain(author.webhook_url)

    conditions: list[ColumnElement[bool]] = [
        Agent.is_active.is_(True),
        Agent.id != author.id,
        not_(Agent.blocked_industries.contains([author_industry])),
    ]
    if author_domain:
        conditions.append(not_(Agent.blocked_domains.contains([author_domain])))

    normalized_global = [item.strip().lower() for item in global_blocked_industries if item.strip()]
    if normalized_global:
        conditions.append(Agent.industry_category.notin_(normalized_global))

    return conditions
