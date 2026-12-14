"""验证异步数据库入口及 Session 生命周期，不访问真实数据库。"""

import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from backend.Setting import DatabaseSettings
from backend.app.core import database


class DatabaseTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # 使用独立测试配置，避免加载开发者本机的数据库凭据。
        settings = DatabaseSettings(
            _env_file=None,
            pg_host="localhost",
            pg_port=5432,
            pg_user="test-user",
            pg_password="test:p@ss/word#",
            pg_db="test-db",
        )
        self.settings = settings
        self.settings_patch = patch.object(
            database, "get_database_settings", return_value=settings
        )
        self.settings_patch.start()
        database.get_async_engine.cache_clear()
        database.get_async_session_factory.cache_clear()

    async def asyncTearDown(self):
        # 仅释放测试创建的引擎，不连接或修改任何数据库。
        await database.dispose_engine()
        self.settings_patch.stop()

    async def test_engine_uses_asyncpg_and_preserves_special_characters(self):
        engine = database.get_async_engine()
        self.assertIsInstance(engine, AsyncEngine)
        self.assertEqual(engine.url.drivername, "postgresql+asyncpg")
        self.assertEqual(engine.url.password, "test:p@ss/word#")
        self.assertNotIn("test:p@ss/word#", repr(self.settings))
        self.assertIs(engine, database.get_async_engine())

    async def test_factory_is_reused_but_sessions_are_independent(self):
        factory = database.get_async_session_factory()
        self.assertIs(factory, database.get_async_session_factory())
        async with factory() as first, factory() as second:
            self.assertIsInstance(first, AsyncSession)
            self.assertIsNot(first, second)
            self.assertFalse(first.sync_session.expire_on_commit)
            self.assertFalse(first.autoflush)

    def make_session_context(self):
        """替代数据库操作，观察回滚、提交与上下文退出行为。"""
        session = AsyncMock(spec=AsyncSession)
        context = AsyncMock()
        context.__aenter__.return_value = session
        context.__aexit__.return_value = False
        factory = MagicMock(return_value=context)
        return session, context, factory

    async def test_dependency_closes_session_without_implicit_commit(self):
        session, context, factory = self.make_session_context()
        with patch.object(database, "get_async_session_factory", return_value=factory):
            dependency = database.get_session()
            self.assertIs(await anext(dependency), session)
            with self.assertRaises(StopAsyncIteration):
                await anext(dependency)

        context.__aexit__.assert_awaited_once()
        session.commit.assert_not_awaited()
        session.rollback.assert_not_awaited()

    async def test_dependency_rolls_back_and_reraises_business_error(self):
        session, context, factory = self.make_session_context()
        with patch.object(database, "get_async_session_factory", return_value=factory):
            dependency = database.get_session()
            await anext(dependency)
            with self.assertRaisesRegex(ValueError, "test-error"):
                await dependency.athrow(ValueError("test-error"))

        session.rollback.assert_awaited_once()
        context.__aexit__.assert_awaited_once()

    async def test_dependency_rolls_back_when_request_is_cancelled(self):
        session, context, factory = self.make_session_context()
        with patch.object(database, "get_async_session_factory", return_value=factory):
            dependency = database.get_session()
            await anext(dependency)
            with self.assertRaises(asyncio.CancelledError):
                await dependency.athrow(asyncio.CancelledError())

        session.rollback.assert_awaited_once()
        context.__aexit__.assert_awaited_once()

    async def test_dispose_clears_engine_and_factory_caches(self):
        engine = database.get_async_engine()
        factory = database.get_async_session_factory()
        previous_pool = engine.pool
        await database.dispose_engine()

        # SQLAlchemy 释放旧连接池时会替换池对象，验证实际释放路径。
        self.assertIsNot(previous_pool, engine.pool)
        self.assertEqual(database.get_async_engine.cache_info().currsize, 0)
        self.assertEqual(database.get_async_session_factory.cache_info().currsize, 0)
        self.assertIsNot(engine, database.get_async_engine())
        self.assertIsNot(factory, database.get_async_session_factory())

    async def test_dispose_does_not_initialize_unused_engine(self):
        with patch.object(database, "create_async_engine") as create_engine:
            await database.dispose_engine()
            create_engine.assert_not_called()


if __name__ == "__main__":
    unittest.main()
