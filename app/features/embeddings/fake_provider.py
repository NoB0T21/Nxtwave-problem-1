import hashlib
import math
import struct

from app.features.embeddings.base import EMBEDDING_DIMENSIONS, Embedder


def _deterministic_unit_vector(text: str, dimensions: int) -> list[float]:
    """Generate a stable, L2-normalized vector from SHA-256 blocks."""
    raw: list[float] = []
    counter = 0
    while len(raw) < dimensions:
        digest = hashlib.sha256(f"{counter}:{text}".encode()).digest()
        # 8 signed 32-bit ints per 32-byte SHA-256 digest
        ints = struct.unpack(">8i", digest)
        for val in ints:
            raw.append(val / 2147483648.0)
            if len(raw) == dimensions:
                break
        counter += 1

    norm = math.sqrt(sum(x * x for x in raw))
    if norm == 0.0:
        # Fallback to a valid unit vector in the unlikely event all components are zero
        vec = [0.0] * dimensions
        vec[0] = 1.0
        return vec
    return [x / norm for x in raw]


class FakeEmbedder(Embedder):
    """Deterministic hash-based embedder for tests and offline demo mode."""

    def __init__(self, dimensions: int = EMBEDDING_DIMENSIONS) -> None:
        self.dimensions = dimensions

    async def embed(self, text: str) -> list[float]:
        return _deterministic_unit_vector(text, self.dimensions)

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [_deterministic_unit_vector(text, self.dimensions) for text in texts]
