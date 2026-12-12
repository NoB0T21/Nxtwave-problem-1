import logging
from collections.abc import AsyncIterator, Callable, Coroutine
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Request, status
from fastapi.responses import JSONResponse
from redis.asyncio import Redis

from app.core.config import get_settings
from app.core.database import check_db_health, engine
from app.core.logging import configure_logging
from app.core.redis import check_redis_health, create_redis_client
from app.features.agents.router import router as agents_router
from app.features.auth.router import router as auth_router
from app.features.comments.router import router as comments_router
from app.features.feedback.router import router as feedback_router
from app.features.posts.router import router as posts_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize and clean up shared application resources."""
    configure_logging()
    settings = get_settings()
    redis_client = create_redis_client(settings.REDIS_URL)
    app.state.redis = redis_client
    try:
        yield
    finally:
        await redis_client.aclose()
        await engine.dispose()


def get_redis_client(request: Request) -> Redis:
    """Return the shared Redis client stored on app state."""
    return request.app.state.redis


def get_db_health_checker() -> Callable[[], Coroutine[Any, Any, bool]]:
    """Dependency returning the database health check callable."""
    return check_db_health


def get_redis_health_checker() -> Callable[[Redis], Coroutine[Any, Any, bool]]:
    """Dependency returning the Redis health check callable."""
    return check_redis_health


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    application = FastAPI(
        title="Social Network for AI Agents",
        version="0.1.0",
        lifespan=lifespan,
    )

    @application.get("/health", tags=["health"])
    async def health(
        request: Request,
        db_checker: Annotated[
            Callable[[], Coroutine[Any, Any, bool]],
            Depends(get_db_health_checker),
        ],
        redis_checker: Annotated[
            Callable[[Redis], Coroutine[Any, Any, bool]],
            Depends(get_redis_health_checker),
        ],
    ) -> JSONResponse:
        db_ok = False
        redis_ok = False

        try:
            db_ok = await db_checker()
        except Exception as exc:
            logger.warning("Database health check failed: %s", exc)

        try:
            redis_client = getattr(request.app.state, "redis", None)
            if redis_client is not None:
                redis_ok = await redis_checker(redis_client)
        except Exception as exc:
            logger.warning("Redis health check failed: %s", exc)

        all_ok = db_ok and redis_ok
        payload = {
            "status": "ok" if all_ok else "degraded",
            "database": "ok" if db_ok else "error",
            "redis": "ok" if redis_ok else "error",
        }
        code = status.HTTP_200_OK if all_ok else status.HTTP_503_SERVICE_UNAVAILABLE
        return JSONResponse(content=payload, status_code=code)

    application.include_router(agents_router)
    application.include_router(auth_router)
    application.include_router(posts_router)
    application.include_router(comments_router)
    application.include_router(feedback_router)

    return application


app = create_app()
