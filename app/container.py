"""Composition root: the only place that knows about concrete implementations."""

import asyncio

from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.application.services.product_service import ProductService
from app.core.config import Settings
from app.infrastructure.cache.circuit_breaker import CircuitBreaker
from app.infrastructure.cache.rate_limiter import RedisRateLimiter
from app.infrastructure.cache.redis_cache import RedisCache
from app.infrastructure.cache.redis_client import create_redis
from app.infrastructure.cache.redis_lock import RedisLock
from app.infrastructure.db.session import create_engine, create_session_factory
from app.infrastructure.db.unit_of_work import SqlAlchemyUnitOfWork


class Container:
    def __init__(
        self,
        settings: Settings,
        *,
        redis: Redis | None = None,
        engine: AsyncEngine | None = None,
    ) -> None:
        self.settings = settings
        self.redis = redis or create_redis(
            settings.redis_url,
            max_connections=settings.redis_max_connections,
            connect_timeout=settings.redis_connect_timeout_seconds,
            socket_timeout=settings.redis_socket_timeout_seconds,
            retries=settings.redis_retries,
        )
        self.engine = engine or create_engine(
            settings.database_url,
            pool_size=settings.db_pool_size,
            max_overflow=settings.db_max_overflow,
            pool_timeout=settings.db_pool_timeout_seconds,
            connect_timeout=settings.db_connect_timeout_seconds,
            command_timeout=settings.db_command_timeout_seconds,
        )
        # One breaker per replica, shared by every Redis-backed component.
        self.redis_breaker = CircuitBreaker(
            failure_threshold=settings.redis_breaker_failure_threshold,
            reset_timeout=settings.redis_breaker_reset_seconds,
        )
        self.session_factory: async_sessionmaker[AsyncSession] = create_session_factory(self.engine)
        self.cache = RedisCache(
            self.redis,
            prefix=settings.cache_key_prefix,
            default_ttl=settings.cache_default_ttl_seconds,
            lock_timeout=settings.cache_lock_timeout_seconds,
            lock_wait=settings.cache_lock_wait_seconds,
            breaker=self.redis_breaker,
        )
        self.rate_limiter = RedisRateLimiter(
            self.redis,
            prefix=settings.cache_key_prefix,
            limit=settings.rate_limit_requests,
            window_seconds=settings.rate_limit_window_seconds,
            breaker=self.redis_breaker,
        )

    # ----- factories (per request) -----

    def unit_of_work(self) -> SqlAlchemyUnitOfWork:
        return SqlAlchemyUnitOfWork(self.session_factory)

    def product_service(self) -> ProductService:
        return ProductService(
            self.unit_of_work(), self.cache, self.settings.cache_default_ttl_seconds
        )

    def lock(self, name: str, *, timeout: float = 10.0, wait: float = 5.0) -> RedisLock:
        return RedisLock(
            self.redis, f"{self.settings.cache_key_prefix}:lock:{name}", timeout=timeout, wait=wait
        )

    # ----- health -----

    async def _probe(self, coro) -> bool:
        try:
            return bool(await asyncio.wait_for(coro, self.settings.health_check_timeout_seconds))
        except Exception:
            return False

    async def check_redis(self) -> bool:
        return await self._probe(self.redis.ping())

    async def check_database(self) -> bool:
        async def select_one() -> bool:
            async with self.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            return True

        return await self._probe(select_one())

    async def shutdown(self) -> None:
        await self.redis.aclose()
        await self.engine.dispose()
