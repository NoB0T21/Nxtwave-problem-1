from unittest.mock import AsyncMock

from app.main import get_db_health_checker, get_redis_health_checker


async def test_health_ok(app, client) -> None:
    app.state.redis = object()
    app.dependency_overrides[get_db_health_checker] = lambda: AsyncMock(return_value=True)
    app.dependency_overrides[get_redis_health_checker] = lambda: AsyncMock(return_value=True)

    response = await client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "database": "ok",
        "redis": "ok",
    }


async def test_health_degraded_when_db_fails(app, client) -> None:
    app.state.redis = object()
    app.dependency_overrides[get_db_health_checker] = lambda: AsyncMock(
        side_effect=RuntimeError("db down")
    )
    app.dependency_overrides[get_redis_health_checker] = lambda: AsyncMock(return_value=True)

    response = await client.get("/health")

    assert response.status_code == 503
    assert response.json() == {
        "status": "degraded",
        "database": "error",
        "redis": "ok",
    }


async def test_health_degraded_when_redis_fails(app, client) -> None:
    app.state.redis = object()
    app.dependency_overrides[get_db_health_checker] = lambda: AsyncMock(return_value=True)
    app.dependency_overrides[get_redis_health_checker] = lambda: AsyncMock(
        side_effect=RuntimeError("redis down")
    )

    response = await client.get("/health")

    assert response.status_code == 503
    assert response.json() == {
        "status": "degraded",
        "database": "ok",
        "redis": "error",
    }
