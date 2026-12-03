from types import TracebackType
from typing import Self

from sqlalchemy import exc as sa_exc
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.application.exceptions import DependencyUnavailableError
from app.infrastructure.db.repositories.sqlalchemy_product_repository import (
    SqlAlchemyProductRepository,
)

# Connectivity failures (not bad queries/constraint violations).
_UNAVAILABLE = (
    sa_exc.OperationalError,
    sa_exc.InterfaceError,
    sa_exc.TimeoutError,  # pool exhausted
    TimeoutError,  # asyncpg connect/command timeout
    ConnectionError,
    OSError,
)


class SqlAlchemyUnitOfWork:
    """Opens a fresh session per ``async with`` block; uncommitted work is rolled back."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory
        self._session: AsyncSession | None = None

    async def __aenter__(self) -> Self:
        self._session = self._session_factory()
        self.products = SqlAlchemyProductRepository(self._session)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        assert self._session is not None
        try:
            await self._session.rollback()
            await self._session.close()
        except _UNAVAILABLE:
            pass  # connection already broken; nothing to roll back
        finally:
            self._session = None
        if isinstance(exc, _UNAVAILABLE):
            raise DependencyUnavailableError("database") from exc

    async def commit(self) -> None:
        assert self._session is not None
        await self._session.commit()

    async def rollback(self) -> None:
        assert self._session is not None
        await self._session.rollback()
