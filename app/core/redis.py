from fastapi import Request
from redis.asyncio import Redis

from app.core.config import get_settings


def create_redis_client(redis_url: str | None = None) -> Redis:
    """Create an async Redis client."""
    url = redis_url or get_settings().REDIS_URL
    return Redis.from_url(url, decode_responses=True)


def get_redis_client(request: Request) -> Redis:
    """FastAPI dependency returning the shared Redis client from app state."""
    return request.app.state.redis


async def check_redis_health(client: Redis) -> bool:
    """Verify Redis connectivity with PING."""
    return bool(await client.ping())


async def publish_stream_event(
    client: Redis,
    stream: str,
    fields: dict[str, str],
) -> str:
    """Publish an event to a Redis Stream and return the entry ID."""
    return str(await client.xadd(stream, fields))
