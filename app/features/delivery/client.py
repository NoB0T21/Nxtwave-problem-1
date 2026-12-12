import httpx

from app.core.errors import AppError
from app.core.security import validate_webhook_url


class DeliveryError(AppError):
    """Raised when delivering a webhook fails."""


class WebhookClient:
    """Async HTTP webhook sender with delivery-time SSRF re-validation."""

    def __init__(
        self,
        *,
        timeout_seconds: float = 5.0,
        allow_insecure: bool = True,
        allow_private: bool = True,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.timeout_seconds = timeout_seconds
        self.allow_insecure = allow_insecure
        self.allow_private = allow_private
        self._client = client

    async def send(
        self,
        *,
        url: str,
        body: bytes,
        headers: dict[str, str],
    ) -> int:
        validated_url = validate_webhook_url(
            url,
            allow_insecure=self.allow_insecure,
            allow_private=self.allow_private,
        )

        if self._client is not None:
            return await self._post(self._client, validated_url, body, headers)

        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            return await self._post(client, validated_url, body, headers)

    async def _post(
        self,
        client: httpx.AsyncClient,
        url: str,
        body: bytes,
        headers: dict[str, str],
    ) -> int:
        try:
            response = await client.post(
                url,
                content=body,
                headers=headers,
                timeout=self.timeout_seconds,
            )
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise DeliveryError(f"Webhook request failed: {exc}") from exc

        if response.status_code >= 400:
            raise DeliveryError(
                f"Webhook endpoint returned status {response.status_code}: {response.text[:200]}"
            )

        return response.status_code

