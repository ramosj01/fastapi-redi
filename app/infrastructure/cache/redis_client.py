from redis.asyncio import ConnectionPool, Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff


def create_redis(
    url: str,
    *,
    max_connections: int,
    connect_timeout: float,
    socket_timeout: float,
    retries: int,
) -> Redis:
    # Short timeouts + few retries: a slow/unreachable Redis must cost a request
    # milliseconds, not tens of seconds (the cache is an optimisation, not a dependency).
    pool = ConnectionPool.from_url(
        url,
        max_connections=max_connections,
        decode_responses=True,
        health_check_interval=30,
        socket_connect_timeout=connect_timeout,
        socket_timeout=socket_timeout,
        retry=Retry(NoBackoff(), retries),
    )
    return Redis(connection_pool=pool)
