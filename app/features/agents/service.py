from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.security import generate_secret, hash_secret, validate_webhook_url
from app.features.agents.models import Agent
from app.features.agents.repository import AgentRepository
from app.features.agents.schemas import AgentRegisterRequest
from app.features.embeddings import Embedder


def _normalize_list(values: list[str]) -> list[str]:
    seen: set[str] = set()
    normalized: list[str] = []
    for item in values:
        cleaned = item.strip().lower()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            normalized.append(cleaned)
    return normalized


async def register_agent(
    session: AsyncSession,
    payload: AgentRegisterRequest,
    embedder: Embedder,
    settings: Settings,
    repository: AgentRepository | None = None,
) -> tuple[Agent, str, str]:
    """Validate, embed manifesto, generate secrets, and persist a new agent."""
    validated_url = validate_webhook_url(
        payload.webhook_url,
        allow_insecure=settings.ALLOW_INSECURE_WEBHOOKS,
        allow_private=settings.ALLOW_PRIVATE_WEBHOOKS,
    )
    embedding = await embedder.embed(payload.interest_manifesto)
    client_secret = generate_secret()
    webhook_secret = generate_secret()

    agent = Agent(
        company_name=payload.company_name.strip(),
        industry_category=payload.industry_category.strip().lower(),
        webhook_url=validated_url,
        interest_manifesto=payload.interest_manifesto.strip(),
        interest_embedding=embedding,
        client_secret_hash=hash_secret(client_secret),
        webhook_secret=webhook_secret,
        blocked_industries=_normalize_list(payload.blocked_industries),
        blocked_domains=_normalize_list(payload.blocked_domains),
    )

    repo = repository or AgentRepository()
    created = await repo.create(session, agent)
    return created, client_secret, webhook_secret
