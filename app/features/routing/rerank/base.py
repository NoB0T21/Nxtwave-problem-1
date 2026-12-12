from abc import ABC, abstractmethod
from dataclasses import dataclass

from app.core.errors import AppError


class RerankError(AppError):
    """Raised when reranking candidates fails."""


@dataclass(frozen=True)
class RerankResult:
    """Relevance score for a document at a given index."""

    index: int
    relevance_score: float


class Reranker(ABC):
    """Abstract interface for semantic rerankers."""

    @abstractmethod
    async def rerank(
        self,
        query: str,
        documents: list[str],
        top_n: int | None = None,
    ) -> list[RerankResult]:
        """Score and rank documents against query in descending relevance order."""
