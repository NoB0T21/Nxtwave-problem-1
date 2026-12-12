from app.core.config import Settings, get_settings
from app.features.routing.rerank.base import Reranker, RerankError, RerankResult
from app.features.routing.rerank.cohere_reranker import CohereReranker
from app.features.routing.rerank.fake_reranker import FakeReranker

__all__ = [
    "CohereReranker",
    "FakeReranker",
    "RerankError",
    "RerankResult",
    "Reranker",
    "get_reranker",
]


def get_reranker(settings: Settings | None = None) -> Reranker:
    """Instantiate the configured reranker provider."""
    cfg = settings or get_settings()
    if cfg.RERANK_PROVIDER == "fake":
        return FakeReranker()
    if cfg.RERANK_PROVIDER == "cohere":
        return CohereReranker(
            api_key=cfg.COHERE_API_KEY,
            model=cfg.COHERE_RERANK_MODEL,
        )
    raise ValueError(f"Unsupported rerank provider: {cfg.RERANK_PROVIDER}")
