from app.core.config import Settings, get_settings
from app.features.embeddings.base import EMBEDDING_DIMENSIONS, Embedder, EmbeddingError
from app.features.embeddings.fake_provider import FakeEmbedder
from app.features.embeddings.openai_provider import OpenAIEmbedder

__all__ = [
    "EMBEDDING_DIMENSIONS",
    "Embedder",
    "EmbeddingError",
    "FakeEmbedder",
    "OpenAIEmbedder",
    "get_embedder",
]


def get_embedder(settings: Settings | None = None) -> Embedder:
    """Instantiate the configured embedding provider."""
    cfg = settings or get_settings()
    if cfg.EMBEDDING_PROVIDER == "fake":
        return FakeEmbedder()
    if cfg.EMBEDDING_PROVIDER == "openai":
        return OpenAIEmbedder(
            api_key=cfg.OPENAI_API_KEY,
            model=cfg.EMBEDDING_MODEL,
        )
    raise ValueError(f"Unsupported embedding provider: {cfg.EMBEDDING_PROVIDER}")
