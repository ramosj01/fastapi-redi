"""Regression tests: an unresponsive Redis or Postgres must not hang requests."""

import asyncio
import time

import pytest

from app.core.config import Settings
from app.infrastructure.cache.circuit_breaker import CircuitBreaker
from app.infrastructure.cache.redis_cache import RedisCache
from app.infrastructure.cache.redis_client import create_redis
from app.infrastructure.db.session import create_engine


@pytest.fixture
async def silent_server():
    """TCP server that accepts connections and never replies (like a firewall drop)."""
    held: list[asyncio.StreamWriter] = []

    async def handle(_r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        held.append(w)

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    yield port
    for w in held:
        w.close()
    server.close()


async def test_hung_redis_degrades_fast_and_breaker_short_circuits(silent_server):
    redis = create_redis(
        f"redis://127.0.0.1:{silent_server}/0",
        max_connections=10,
        connect_timeout=0.2,
        socket_timeout=0.2,
        retries=1,
    )
    cache = RedisCache(
        redis, prefix="t", default_ttl=60, breaker=CircuitBreaker(failure_threshold=1)
    )

    async def loader():
        return {"from": "db"}

    start = time.perf_counter()
    assert await cache.get_or_set("k", loader) == {"from": "db"}
    first = time.perf_counter() - start
    assert first < 2.0

    start = time.perf_counter()
    for _ in range(20):
        assert await cache.get_or_set("k", loader) == {"from": "db"}
    assert time.perf_counter() - start < 0.2  # breaker open: no Redis round-trips
    await redis.aclose()


async def test_hung_postgres_times_out_quickly(silent_server):
    engine = create_engine(
        f"postgresql+asyncpg://u:p@127.0.0.1:{silent_server}/db", connect_timeout=0.5
    )
    start = time.perf_counter()
    with pytest.raises((TimeoutError, OSError)):
        async with engine.connect():
            pass
    assert time.perf_counter() - start < 3.0
    await engine.dispose()


def test_defaults_are_below_typical_proxy_timeouts():
    s = Settings(_env_file=None)
    assert s.db_connect_timeout_seconds <= 5
    assert s.redis_connect_timeout_seconds + s.redis_socket_timeout_seconds < 2


async def test_hung_postgres_returns_503_fast(silent_server, redis_server):
    import fakeredis
    from httpx import ASGITransport, AsyncClient

    from app.container import Container
    from app.main import create_app

    settings = Settings(
        _env_file=None,
        database_url=f"postgresql+asyncpg://u:p@127.0.0.1:{silent_server}/db",
        db_connect_timeout_seconds=0.5,
        health_check_timeout_seconds=0.5,
    )
    container = Container(
        settings, redis=fakeredis.FakeAsyncRedis(server=redis_server, decode_responses=True)
    )
    app = create_app(settings, container)
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            start = time.perf_counter()
            r = await c.get("/api/v1/products")
            assert r.status_code == 503 and r.headers["retry-after"] == "5"
            r = await c.get("/health/ready")
            assert r.status_code == 503 and r.json()["checks"]["database"] is False
            assert time.perf_counter() - start < 3.0
