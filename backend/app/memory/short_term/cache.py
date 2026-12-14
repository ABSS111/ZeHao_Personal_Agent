"""Redis 只缓存已提交的 AgentState，任何时候都可从数据库恢复。"""

import json
import logging
import time
from uuid import UUID

from redis.asyncio import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.asyncio.retry import Retry

from backend.Setting import MemorySettings

logger = logging.getLogger(__name__)


class StateCache:
    def __init__(self, settings: MemorySettings):
        self.settings = settings
        self.retry_at = 0.0
        self.client = Redis.from_url(
            settings.redis_url.get_secret_value(), socket_connect_timeout=0.35,
            socket_timeout=0.5, retry=Retry(NoBackoff(), 0), decode_responses=True,
        ) if settings.memory_redis_enabled else None

    def key(self, thread_id: UUID) -> str:
        return f'{self.settings.memory_redis_prefix}:{self.settings.memory_user_id}:{thread_id}'

    async def _call(self, method, *args, **kwargs):
        # ① 短暂熔断离线的 Redis，避免每条消息都等待连接超时。
        if self.client is None or time.monotonic() < self.retry_at:
            return None
        try:
            return await getattr(self.client, method)(*args, **kwargs)
        except (RedisError, OSError, UnicodeError, ValueError) as exc:
            self.retry_at = time.monotonic() + 30
            logger.warning('会话缓存暂不可用，改从 PostgreSQL 读取：%s', type(exc).__name__)
            return None

    async def read(self, thread_id: UUID, version: int) -> dict | None:
        # ② 读取不续期。数据库版本号不一致的旧缓存绝不用于推理。
        raw = await self._call('get', self.key(thread_id))
        try:
            value = json.loads(raw) if raw else None
            if isinstance(value, dict) and value.get('version') == version:
                return value.get('state')
        except ValueError:
            pass
        return None

    async def write(self, thread_id: UUID, version: int, state: dict):
        # ③ 同一次 SET 写入数据并重置过期时间，默认距最后一次写入 24 小时。
        if self.client is not None:
            await self._call('set', self.key(thread_id), json.dumps({'version': version, 'state': state},
                             ensure_ascii=False), ex=self.settings.memory_redis_ttl)

    async def remove(self, thread_id: UUID):
        await self._call('delete', self.key(thread_id))

    async def close(self):
        if self.client is not None:
            await self.client.aclose()
