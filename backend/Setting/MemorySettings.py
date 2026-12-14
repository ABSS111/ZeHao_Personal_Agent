"""单用户工作台的会话、记忆、缓存与检索配置。"""

from functools import lru_cache
from pathlib import Path
from uuid import UUID

from pydantic import AnyHttpUrl, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class MemorySettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[1] / '.env',
        env_file_encoding='utf-8', extra='ignore', hide_input_in_errors=True,
    )

    # ① 身份和项目由后端决定，禁止通过聊天请求指定其他人的记忆范围。
    memory_user_id: UUID = UUID(int=1)
    memory_project_id: UUID = UUID(int=2)
    memory_agent_id: UUID = UUID(int=3)
    memory_context_size: int = Field(65536, ge=4096)
    # ② 为摘要和回复预留空间，阈值必须高于 AgentScope 的 20% 提醒缓冲区。
    memory_compress_ratio: float = Field(0.8, gt=0.2, le=0.9)
    memory_top_k: int = Field(5, ge=1, le=15)
    memory_redis_enabled: bool = True
    memory_redis_prefix: str = Field('agent:memory:short', min_length=1)
    memory_redis_ttl: int = Field(86400, gt=0)
    redis_url: SecretStr = SecretStr('redis://localhost:6379/0')

    # ③ 长期记忆独占一个集合，不写入原项目的文档索引。
    memory_vector_enabled: bool = False
    memory_collection: str = Field('agent_memory_vector', pattern=r'^[A-Za-z_]\w*$')
    milvus_host: str = 'localhost'
    milvus_port: int = Field(19530, ge=1, le=65535)
    milvus_token: SecretStr = SecretStr('')
    embedding_base_url: AnyHttpUrl | None = None
    embedding_model: str = ''
    embedding_api_key: SecretStr = SecretStr('')
    embedding_dim: int = Field(1536, ge=2)

    @model_validator(mode='after')
    def validate_embedding(self):
        if self.memory_vector_enabled and not (self.embedding_base_url and self.embedding_model):
            raise ValueError('开启向量检索需要 EMBEDDING_BASE_URL 和 EMBEDDING_MODEL')
        return self

    @property
    def scopes(self) -> dict[str, str]:
        return {'global': 'global', 'project': f'project:{self.memory_project_id}',
                'agent': f'agent:{self.memory_agent_id}'}


@lru_cache(maxsize=1)
def get_memory_settings() -> MemorySettings:
    return MemorySettings()
