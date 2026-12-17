"""Agent 配置：统一读取系统环境变量和 backend/.env。"""

from functools import lru_cache
from pathlib import Path

from pydantic import AnyHttpUrl, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class AgentSettings(BaseSettings):
    """聊天模型、群聊路由与资料检索的配置。"""

    model_config = SettingsConfigDict(
        # 使用绝对路径，避免从不同目录启动时找不到 .env。
        env_file=Path(__file__).resolve().parents[1] / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        # 同一个 .env 可以保留数据库等配置，本类只处理 Agent 字段。
        extra="ignore",
        hide_input_in_errors=True,
    )

    agent_name: str = Field(default="一号Agent", min_length=1)
    # 无默认密钥，首次使用 Agent 时校验；SecretStr 避免直接打印明文。
    deepseek_api_key: SecretStr = Field(min_length=1)
    deepseek_base_url: AnyHttpUrl = "https://api.deepseek.com"
    deepseek_model: str = Field(default="deepseek-flash", min_length=1)
    typesafe_api_key: SecretStr | None = None
    jev_model: str = "jev-latest"
    tavily_api_key: SecretStr | None = None


@lru_cache(maxsize=1)
def get_agent_settings() -> AgentSettings:
    """首次调用时加载并缓存；配置更新后需重启或调用 cache_clear()。"""
    return AgentSettings()
