from abc import ABC, abstractmethod

from app.core.errors import AppError

EMBEDDING_DIMENSIONS = 1536


class EmbeddingError(AppError):
    """Raised when generating embeddings fails."""


class Embedder(ABC):
    """Abstract interface for text embedding providers."""

    dimensions: int = EMBEDDING_DIMENSIONS

    @abstractmethod
    async def embed(self, text: str) -> list[float]:
        """Return an embedding vector for a single text string."""

    @abstractmethod
    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        """Return embedding vectors for a list of text strings in order."""
