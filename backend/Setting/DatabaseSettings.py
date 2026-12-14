"""PostgreSQL 配置，读取环境变量和 backend/.env 中的 PG_* 字段。"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL


class DatabaseSettings(BaseSettings):
    """数据库连接参数，与 Agent 配置独立加载。"""

    model_config = SettingsConfigDict(
        # 固定 .env 路径，环境变量按 Pydantic Settings 默认规则优先覆盖。
        env_file=Path(__file__).resolve().parents[1] / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        hide_input_in_errors=True,
    )

    pg_host: str = Field(default="localhost", min_length=1)
    pg_port: int = Field(default=5432, ge=1, le=65535)
    pg_user: str = Field(default="postgres", min_length=1)
    pg_password: SecretStr = SecretStr("postgres")
    pg_db: str = Field(default="personal_agent", min_length=1)

    @property
    def async_database_url(self) -> URL:
        """构建 asyncpg 连接地址，避免手动拼接导致密码中的特殊字符被误解析。"""
        return URL.create(
            drivername="postgresql+asyncpg",
            username=self.pg_user,
            password=self.pg_password.get_secret_value(),
            host=self.pg_host,
            port=self.pg_port,
            database=self.pg_db,
        )


@lru_cache(maxsize=1)
def get_database_settings() -> DatabaseSettings:
    """缓存数据库配置，避免每次创建 Session 都重新读取 .env。"""
    return DatabaseSettings()
