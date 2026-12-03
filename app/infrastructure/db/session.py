from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


def create_engine(
    url: str,
    *,
    pool_size: int = 10,
    max_overflow: int = 20,
    pool_timeout: float = 5.0,
    connect_timeout: float = 5.0,
    command_timeout: float = 10.0,
) -> AsyncEngine:
    kwargs: dict = {"pool_pre_ping": True}
    if not url.startswith("sqlite"):
        kwargs |= {
            "pool_size": pool_size,
            "max_overflow": max_overflow,
            # Max wait for a free pooled connection.
            "pool_timeout": pool_timeout,
            # asyncpg defaults to a 60s connect timeout and no query timeout,
            # which outlasts most proxies/clients and surfaces as "timed out".
            "connect_args": {"timeout": connect_timeout, "command_timeout": command_timeout},
        }
    return create_async_engine(url, **kwargs)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)
