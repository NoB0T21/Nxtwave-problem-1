import asyncio
import logging

import httpx

from app.features.embeddings.base import EMBEDDING_DIMENSIONS, Embedder, EmbeddingError

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class OpenAIEmbedder(Embedder):
    """OpenAI embeddings provider with batching, timeout, and exponential-backoff retries."""

    def __init__(
        self,
        api_key: str,
        model: str = "text-embedding-3-small",
        dimensions: int = EMBEDDING_DIMENSIONS,
        batch_size: int = 100,
        timeout_seconds: float = 15.0,
        max_retries: int = 3,
        retry_backoff_base: float = 0.5,
        base_url: str = "https://api.openai.com/v1",
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not api_key:
            raise EmbeddingError("OPENAI_API_KEY must be set when using the openai provider.")
        self.api_key = api_key
        self.model = model
        self.dimensions = dimensions
        self.batch_size = batch_size
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.retry_backoff_base = retry_backoff_base
        self.base_url = base_url.rstrip("/")
        self._client = client

    async def embed(self, text: str) -> list[float]:
        vectors = await self.embed_batch([text])
        return vectors[0]

    async def embed_batch(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []

        results: list[list[float]] = []
        if self._client is not None:
            for start in range(0, len(texts), self.batch_size):
                chunk = texts[start : start + self.batch_size]
                results.extend(await self._embed_chunk(self._client, chunk))
            return results

        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            for start in range(0, len(texts), self.batch_size):
                chunk = texts[start : start + self.batch_size]
                results.extend(await self._embed_chunk(client, chunk))
        return results

    async def _embed_chunk(
        self,
        client: httpx.AsyncClient,
        chunk: list[str],
    ) -> list[list[float]]:
        url = f"{self.base_url}/embeddings"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "input": chunk,
        }

        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                response = await client.post(
                    url,
                    headers=headers,
                    json=payload,
                    timeout=self.timeout_seconds,
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = exc
                if attempt < self.max_retries:
                    delay = self.retry_backoff_base * (2**attempt)
                    logger.warning(
                        "OpenAI embedding request error (attempt %d/%d): %s",
                        attempt + 1,
                        self.max_retries + 1,
                        exc,
                    )
                    if delay > 0:
                        await asyncio.sleep(delay)
                    continue
                raise EmbeddingError(
                    f"OpenAI embedding request failed after {self.max_retries + 1} attempts: {exc}"
                ) from exc

            if response.status_code in _RETRYABLE_STATUS_CODES:
                last_error = EmbeddingError(
                    f"OpenAI returned retryable status {response.status_code}"
                )
                if attempt < self.max_retries:
                    delay = self.retry_backoff_base * (2**attempt)
                    logger.warning(
                        "OpenAI embedding status %d (attempt %d/%d), retrying",
                        response.status_code,
                        attempt + 1,
                        self.max_retries + 1,
                    )
                    if delay > 0:
                        await asyncio.sleep(delay)
                    continue
                raise EmbeddingError(
                    f"OpenAI embedding failed with status {response.status_code} "
                    f"after {self.max_retries + 1} attempts"
                )

            if response.status_code >= 400:
                raise EmbeddingError(
                    f"OpenAI embedding failed with status {response.status_code}: {response.text}"
                )

            body = response.json()
            items = sorted(body["data"], key=lambda item: item["index"])
            return [item["embedding"] for item in items]

        raise EmbeddingError(f"OpenAI embedding failed: {last_error}")
