import httpx

from app.features.routing.rerank.base import Reranker, RerankError, RerankResult


class CohereReranker(Reranker):
    """Cohere Rerank API implementation."""

    def __init__(
        self,
        api_key: str,
        model: str = "rerank-v3.5",
        timeout_seconds: float = 10.0,
        base_url: str = "https://api.cohere.com/v2",
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not api_key:
            raise RerankError("COHERE_API_KEY must be set when using the cohere provider.")
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.base_url = base_url.rstrip("/")
        self._client = client

    async def rerank(
        self,
        query: str,
        documents: list[str],
        top_n: int | None = None,
    ) -> list[RerankResult]:
        if not documents:
            return []

        if self._client is not None:
            return await self._call_api(self._client, query, documents, top_n)

        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            return await self._call_api(client, query, documents, top_n)

    async def _call_api(
        self,
        client: httpx.AsyncClient,
        query: str,
        documents: list[str],
        top_n: int | None,
    ) -> list[RerankResult]:
        url = f"{self.base_url}/rerank"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload: dict[str, object] = {
            "model": self.model,
            "query": query,
            "documents": documents,
        }
        if top_n is not None:
            payload["top_n"] = top_n

        try:
            response = await client.post(
                url,
                headers=headers,
                json=payload,
                timeout=self.timeout_seconds,
            )
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise RerankError(f"Cohere rerank request failed: {exc}") from exc

        if response.status_code >= 400:
            raise RerankError(
                f"Cohere rerank failed with status {response.status_code}: {response.text}"
            )

        body = response.json()
        results = [
            RerankResult(
                index=int(item["index"]),
                relevance_score=float(item["relevance_score"]),
            )
            for item in body.get("results", [])
        ]
        results.sort(key=lambda r: r.relevance_score, reverse=True)
        return results
