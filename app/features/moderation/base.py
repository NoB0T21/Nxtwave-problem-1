from abc import ABC, abstractmethod
from dataclasses import dataclass

from app.core.errors import AppError


class ModerationError(AppError):
    """Raised when an external moderation provider fails."""


@dataclass(frozen=True)
class ModerationDecision:
    """Result of running content moderation checks."""

    flagged: bool
    reason: str | None = None
    source: str = "none"


class ModerationProvider(ABC):
    """Abstract interface for external moderation providers (e.g., OpenAI, Llama Guard)."""

    @abstractmethod
    async def check(self, text: str) -> ModerationDecision:
        """Evaluate text and return a ModerationDecision."""
