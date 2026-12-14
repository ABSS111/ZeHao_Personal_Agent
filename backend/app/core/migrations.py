"""在同一个异步连接上执行 Alembic，兼容 IDE 直接启动。"""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import AsyncEngine


async def migrate(engine: AsyncEngine, target: str = 'head') -> None:
    # ① 迁移使用当前项目连接，不在 alembic.ini 中保存密码。
    def run(connection):
        config = Config()
        config.set_main_option('script_location', str(Path(__file__).resolve().parents[2] / 'migrations'))
        config.attributes['connection'] = connection
        command.upgrade(config, target)

    async with engine.begin() as connection:
        await connection.run_sync(run)
