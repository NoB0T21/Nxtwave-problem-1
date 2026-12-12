import hashlib
import math
import re

from app.features.embeddings.base import EMBEDDING_DIMENSIONS, Embedder

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _deterministic_unit_vector(text: str, dimensions: int) -> list[float]:
    """Generate a stable, L2-normalized feature-hashed vector from text tokens."""
    tokens = _TOKEN_RE.findall(text.lower())
    if not tokens:
        tokens = ["__empty__"]

    raw = [0.0] * dimensions
    for tok in tokens:
        digest = hashlib.sha256(tok.encode()).digest()
        for proj in range(4):
            idx = int.from_bytes(digest[proj * 4 : proj * 4 + 4], "big") % dimensions
            sign = 1.0 if (digest[16 + proj] & 1) == 0 else -1.0
            raw[idx] += sign

    norm = math.sqrt(sum(x * x for x in raw))
    if norm == 0.0:
        raw[0] = 1.0
        return raw
    return [x / norm for x in raw]


class FakeEmbedder(Embedder):
    """Deterministic hash-based embedder for tests and offline demo mode."""

    def __init__(self, dimensions: int = EMBEDDING_DIMENSIONS) -> None:
        self.dimensions = dimensions

    async def embed(self, text: str) -> list[float]:
        return _deterministic_unit_vector(text, self.dimensions)

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [_deterministic_unit_vector(text, self.dimensions) for text in texts]
