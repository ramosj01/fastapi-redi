import pytest
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import ResponseError

from app.infrastructure.cache.circuit_breaker import CircuitBreaker, CircuitOpenError


class Clock:
    def __init__(self) -> None:
        self.t = 0.0

    def __call__(self) -> float:
        return self.t


async def _fail():
    raise RedisConnectionError("down")


async def _ok():
    return "ok"


async def test_opens_after_threshold_and_fails_fast():
    clock = Clock()
    b = CircuitBreaker(failure_threshold=2, reset_timeout=10, clock=clock)
    for _ in range(2):
        with pytest.raises(RedisConnectionError):
            await b.call(_fail)
    assert b.is_open

    called = False

    async def spy():
        nonlocal called
        called = True

    with pytest.raises(CircuitOpenError):
        await b.call(spy)
    assert not called


async def test_half_open_trial_closes_or_reopens():
    clock = Clock()
    b = CircuitBreaker(failure_threshold=1, reset_timeout=10, clock=clock)
    with pytest.raises(RedisConnectionError):
        await b.call(_fail)

    clock.t = 11  # trial fails -> open again for another reset period
    with pytest.raises(RedisConnectionError):
        await b.call(_fail)
    with pytest.raises(CircuitOpenError):
        await b.call(_ok)

    clock.t = 22  # trial succeeds -> closed
    assert await b.call(_ok) == "ok"
    assert not b.is_open


async def test_command_errors_do_not_trip():
    b = CircuitBreaker(failure_threshold=1)

    async def bad_cmd():
        raise ResponseError("WRONGTYPE")

    with pytest.raises(ResponseError):
        await b.call(bad_cmd)
    assert not b.is_open
