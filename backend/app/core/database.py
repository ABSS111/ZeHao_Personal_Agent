"""SQLAlchemy 异步数据库入口：引擎、Session 工厂和请求级 Session。"""

from collections.abc import AsyncIterator
from functools import lru_cache

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from backend.Setting import get_database_settings


class Base(DeclarativeBase):
    """① 所有持久化模型共享一份元数据，供 Alembic 比对表结构。"""


@lru_cache(maxsize=1)
def get_async_engine() -> AsyncEngine:
    """延迟创建并复用异步引擎，首次执行 SQL 时才实际连接数据库。"""
    settings = get_database_settings()
    return create_async_engine(
        settings.async_database_url,
        # 取出连接前检查有效性，减少数据库重启后使用失效连接的问题。
        pool_pre_ping=True,
    )


@lru_cache(maxsize=1)
def get_async_session_factory() -> async_sessionmaker[AsyncSession]:
    """复用 Session 工厂；每次调用工厂都会创建一个独立的异步 Session。"""
    return async_sessionmaker(
        bind=get_async_engine(),
        class_=AsyncSession,
        # 提交后保留已加载的字段，避免访问字段时触发隐式异步查询。
        expire_on_commit=False,
        # 由业务显式 flush/commit，防止查询操作意外触发待提交数据的写入。
        autoflush=False,
    )


async def get_session() -> AsyncIterator[AsyncSession]:
    """供 FastAPI Depends 注入 Session，写入操作由业务显式 await session.commit()。"""
    session_factory = get_async_session_factory()
    # 请求之间不共享 Session；退出上下文时自动关闭并归还数据库连接。
    async with session_factory() as session:
        try:
            yield session
        except BaseException:
            # 包括请求取消在内的异常都回滚，并继续向上抛出原异常。
            await session.rollback()
            raise


async def dispose_engine() -> None:
    """在应用关闭时调用，释放连接池；调用前应先结束正在使用的 Session。"""
    # 尚未创建引擎时不做任何操作，避免关闭应用时反而初始化连接池。
    if get_async_engine.cache_info().currsize:
        await get_async_engine().dispose()
        get_async_session_factory.cache_clear()
        get_async_engine.cache_clear()
