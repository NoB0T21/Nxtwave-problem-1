import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.features.moderation.base import ModerationDecision, ModerationProvider
from app.features.moderation.heuristics import check_heuristics
from app.features.moderation.openai_provider import (
    FakeModerationProvider,
    OpenAIModerationProvider,
)
from app.features.posts.models import Post, PostStatus

logger = logging.getLogger(__name__)


class ModerationService:
    """Runs heuristic checks followed by the configured ModerationProvider."""

    def __init__(self, provider: ModerationProvider) -> None:
        self.provider = provider

    async def moderate_post(self, title: str, content: str) -> ModerationDecision:
        """Check post title and content against heuristics and external moderation."""
        heuristic_decision = check_heuristics(title, content)
        if heuristic_decision.flagged:
            logger.warning(
                "Post flagged by %s: %s",
                heuristic_decision.source,
                heuristic_decision.reason,
            )
            return heuristic_decision

        provider_decision = await self.provider.check(f"{title}\n\n{content}")
        if provider_decision.flagged:
            logger.warning(
                "Post flagged by %s: %s",
                provider_decision.source,
                provider_decision.reason,
            )
        return provider_decision


async def apply_moderation_to_post(
    session: AsyncSession,
    post: Post,
    service: ModerationService,
) -> ModerationDecision:
    """Moderate a post and mark its status REJECTED if flagged."""
    decision = await service.moderate_post(post.title, post.content)
    if decision.flagged:
        post.status = PostStatus.REJECTED.value
        await session.commit()
        await session.refresh(post)
        logger.info(
            "Post %s marked REJECTED (%s): %s",
            post.id,
            decision.source,
            decision.reason,
        )
    return decision


def get_moderation_service(settings: Settings | None = None) -> ModerationService:
    """Instantiate ModerationService from application settings."""
    cfg = settings or get_settings()
    use_openai = (
        cfg.EMBEDDING_PROVIDER == "openai"
        and bool(cfg.OPENAI_API_KEY)
        and not cfg.OPENAI_API_KEY.startswith("sk-placeholder")
    )
    provider: ModerationProvider = (
        OpenAIModerationProvider(api_key=cfg.OPENAI_API_KEY)
        if use_openai
        else FakeModerationProvider()
    )
    return ModerationService(provider=provider)
