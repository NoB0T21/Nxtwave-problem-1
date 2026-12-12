import json
import math

import httpx
import pytest

from app.core.config import Settings
from app.features.embeddings import (
    EMBEDDING_DIMENSIONS,
    EmbeddingError,
    FakeEmbedder,
    OpenAIEmbedder,
    get_embedder,
)


async def test_fake_embedder_deterministic_and_normalized() -> None:
    embedder_a = FakeEmbedder()
    embedder_b = FakeEmbedder()

    v1 = await embedder_a.embed("Diwali cashback offer on UPI payments")
    v2 = await embedder_b.embed("Diwali cashback offer on UPI payments")
    v3 = await embedder_a.embed("Electric vehicle charging network")

    assert len(v1) == EMBEDDING_DIMENSIONS
    assert v1 == v2
    assert v1 != v3
    norm = math.sqrt(sum(x * x for x in v1))
    assert math.isclose(norm, 1.0, rel_tol=1e-6)


async def test_fake_embedder_batch_and_empty_string() -> None:
    embedder = FakeEmbedder()
    batch = await embedder.embed_batch(["alpha", "", "beta"])
    single_empty = await embedder.embed("")

    assert len(batch) == 3
    assert all(len(vec) == EMBEDDING_DIMENSIONS for vec in batch)
    assert batch[1] == single_empty


async def test_openai_embedder_batching_and_index_ordering() -> None:
    requests_seen: list[list[str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        chunk = body["input"]
        requests_seen.append(chunk)
        # Return items in reverse order to verify sorting by index
        data = [
            {"index": i, "embedding": [float(len(requests_seen) * 10 + i)] * 4}
            for i in reversed(range(len(chunk)))
        ]
        return httpx.Response(200, json={"data": data})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        embedder = OpenAIEmbedder(
            api_key="test-key",
            dimensions=4,
            batch_size=2,
            retry_backoff_base=0.0,
            client=client,
        )
        result = await embedder.embed_batch(["a", "b", "c", "d", "e"])

    assert requests_seen == [["a", "b"], ["c", "d"], ["e"]]
    assert result == [
        [10.0] * 4,
        [11.0] * 4,
        [20.0] * 4,
        [21.0] * 4,
        [30.0] * 4,
    ]


async def test_openai_embedder_retries_on_transient_error_and_timeout() -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx.ReadTimeout("timed out", request=request)
        if attempts == 2:
            return httpx.Response(429, json={"error": "rate limited"})
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.5, 0.5]}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        embedder = OpenAIEmbedder(
            api_key="test-key",
            dimensions=2,
            max_retries=2,
            retry_backoff_base=0.0,
            client=client,
        )
        vec = await embedder.embed("hello")

    assert attempts == 3
    assert vec == [0.5, 0.5]


async def test_openai_embedder_fails_on_non_retryable_or_exhausted_retries() -> None:
    def auth_error_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="invalid api key")

    async with httpx.AsyncClient(transport=httpx.MockTransport(auth_error_handler)) as client:
        embedder = OpenAIEmbedder(
            api_key="bad-key",
            max_retries=2,
            retry_backoff_base=0.0,
            client=client,
        )
        with pytest.raises(EmbeddingError, match="401"):
            await embedder.embed("hello")

    def always_503_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="unavailable")

    async with httpx.AsyncClient(transport=httpx.MockTransport(always_503_handler)) as client:
        embedder = OpenAIEmbedder(
            api_key="test-key",
            max_retries=1,
            retry_backoff_base=0.0,
            client=client,
        )
        with pytest.raises(EmbeddingError, match="503"):
            await embedder.embed("hello")


def test_openai_embedder_requires_api_key() -> None:
    with pytest.raises(EmbeddingError, match="OPENAI_API_KEY"):
        OpenAIEmbedder(api_key="")


def test_get_embedder_factory() -> None:
    fake_cfg = Settings(EMBEDDING_PROVIDER="fake")
    assert isinstance(get_embedder(fake_cfg), FakeEmbedder)

    openai_cfg = Settings(EMBEDDING_PROVIDER="openai", OPENAI_API_KEY="sk-test")
    assert isinstance(get_embedder(openai_cfg), OpenAIEmbedder)
