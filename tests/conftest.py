from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis

from app.core.database import engine
from app.core.redis import create_redis_client
from app.main import create_app


@pytest.fixture(autouse=True)
async def _dispose_db_pool() -> AsyncIterator[None]:
    """Dispose SQLAlchemy connection pool after each test to avoid cross-loop asyncpg errors."""
    yield
    await engine.dispose()


@pytest.fixture
async def app():
    """Create a fresh FastAPI app instance with a live Redis client for each test."""
    application = create_app()
    redis_client = create_redis_client()
    application.state.redis = redis_client
    try:
        yield application
    finally:
        if isinstance(redis_client, Redis):
            await redis_client.aclose()


@pytest.fixture
async def client(app) -> AsyncIterator[AsyncClient]:
    """Provide an async HTTP test client."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
