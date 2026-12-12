from redis.asyncio import Redis

from app.core.config import get_settings


def create_redis_client(redis_url: str | None = None) -> Redis:
    """Create an async Redis client."""
    url = redis_url or get_settings().REDIS_URL
    return Redis.from_url(url, decode_responses=True)


async def check_redis_health(client: Redis) -> bool:
    """Verify Redis connectivity with PING."""
    return bool(await client.ping())
