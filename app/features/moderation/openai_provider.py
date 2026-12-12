import httpx

from app.features.moderation.base import (
    ModerationDecision,
    ModerationError,
    ModerationProvider,
)


class FakeModerationProvider(ModerationProvider):
    """Offline moderation provider used in tests and fake-provider mode."""

    async def check(self, text: str) -> ModerationDecision:
        return ModerationDecision(flagged=False, source="fake")


class OpenAIModerationProvider(ModerationProvider):
    """OpenAI Moderation API provider."""

    def __init__(
        self,
        api_key: str,
        model: str = "omni-moderation-latest",
        timeout_seconds: float = 10.0,
        base_url: str = "https://api.openai.com/v1",
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if not api_key:
            raise ModerationError("OPENAI_API_KEY must be set for OpenAIModerationProvider.")
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.base_url = base_url.rstrip("/")
        self._client = client

    async def check(self, text: str) -> ModerationDecision:
        if self._client is not None:
            return await self._call_api(self._client, text)

        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            return await self._call_api(client, text)

    async def _call_api(self, client: httpx.AsyncClient, text: str) -> ModerationDecision:
        url = f"{self.base_url}/moderations"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {"model": self.model, "input": text}

        try:
            response = await client.post(
                url,
                headers=headers,
                json=payload,
                timeout=self.timeout_seconds,
            )
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise ModerationError(f"OpenAI moderation request failed: {exc}") from exc

        if response.status_code >= 400:
            raise ModerationError(
                f"OpenAI moderation failed with status {response.status_code}: {response.text}"
            )

        body = response.json()
        result = body["results"][0]
        if result.get("flagged"):
            categories = result.get("categories") or {}
            flagged_cats = sorted(cat for cat, is_flagged in categories.items() if is_flagged)
            detail = ", ".join(flagged_cats) if flagged_cats else "policy violation"
            return ModerationDecision(
                flagged=True,
                reason=f"OpenAI moderation flagged: {detail}",
                source="openai",
            )

        return ModerationDecision(flagged=False, source="openai")
