import time
from collections.abc import Awaitable, Callable
from typing import TypeVar

from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import RedisError
from redis.exceptions import TimeoutError as RedisTimeoutError

T = TypeVar("T")

_TRIPPING_ERRORS = (RedisConnectionError, RedisTimeoutError, OSError)


class CircuitOpenError(RedisError):
    """Raised instead of calling Redis while the breaker is open."""


class CircuitBreaker:
    """Stops calling an unhealthy Redis so requests don't each wait for a timeout.

    closed    -> calls go through; ``failure_threshold`` consecutive failures open it.
    open      -> calls fail immediately for ``reset_timeout`` seconds.
    half-open -> one trial call is let through; success closes, failure re-opens.
    """

    def __init__(
        self,
        failure_threshold: int = 3,
        reset_timeout: float = 10.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._threshold = failure_threshold
        self._reset_timeout = reset_timeout
        self._clock = clock
        self._failures = 0
        self._opened_at: float | None = None
        self._trial_in_flight = False

    @property
    def is_open(self) -> bool:
        return self._opened_at is not None

    def _allow(self) -> bool:
        if self._opened_at is None:
            return True
        if self._clock() - self._opened_at < self._reset_timeout or self._trial_in_flight:
            return False
        self._trial_in_flight = True  # half-open: let exactly one call probe Redis
        return True

    def record_success(self) -> None:
        self._failures = 0
        self._opened_at = None
        self._trial_in_flight = False

    def record_failure(self) -> None:
        self._failures += 1
        self._trial_in_flight = False
        if self._opened_at is not None or self._failures >= self._threshold:
            self._opened_at = self._clock()

    async def call(self, fn: Callable[[], Awaitable[T]]) -> T:
        if not self._allow():
            raise CircuitOpenError("redis circuit open")
        try:
            result = await fn()
        except _TRIPPING_ERRORS:
            self.record_failure()
            raise
        self.record_success()
        return result
