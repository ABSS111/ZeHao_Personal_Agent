"""可选的 OpenAI 兼容向量服务与 Milvus 索引，正文始终从 PostgreSQL 获取。"""

import asyncio
import json
import logging
import math
import time
from uuid import UUID

import httpx
from sqlalchemy import select, update

from .models import AgentMemory

logger = logging.getLogger(__name__)


class VectorIndex:
    def __init__(self, repo):
        self.repo = repo
        self.settings = repo.settings
        self.collection = self.settings.memory_collection
        self.client = None
        self.lock = asyncio.Lock()
        self.retry_at = 0

    def _connect(self):
        from pymilvus import MilvusClient

        # ① 同步 SDK 仅在线程池中运行，关闭语义检索时不导入 Milvus。
        cfg = self.settings
        client = MilvusClient(uri=f'http://{cfg.milvus_host}:{cfg.milvus_port}',
                              token=cfg.milvus_token.get_secret_value(), timeout=3)
        try:
            if not client.has_collection(self.collection, timeout=3):
                client.create_collection(self.collection, dimension=cfg.embedding_dim,
                                         id_type='string', max_length=36, metric_type='COSINE',
                                         enable_dynamic_field=True, timeout=10)
            return client
        except Exception:
            client.close()
            raise

    async def get_client(self):
        async with self.lock:
            if self.client is None:
                self.client = await asyncio.to_thread(self._connect)
        return self.client

    async def embed(self, text):
        cfg = self.settings
        token = cfg.embedding_api_key.get_secret_value()
        headers = {'Authorization': 'Bearer ' + token} if token else {}
        async with httpx.AsyncClient(timeout=5) as http:
            response = await http.post(str(cfg.embedding_base_url).rstrip('/') + '/embeddings',
                                       headers=headers, json={'model': cfg.embedding_model, 'input': text})
            response.raise_for_status()
            vector = response.json()['data'][0]['embedding']
            if len(vector) != cfg.embedding_dim or not all(map(math.isfinite, vector)):
                raise ValueError('向量维度或数值异常')
            return vector

    async def search(self, query):
        if time.monotonic() < self.retry_at:
            return {}
        try:
            # ② 过滤条件只由服务端的 UUID 构造，快照失效与删除另由 PG 复核。
            async with asyncio.timeout(3):
                client = await self.get_client()
                scopes = json.dumps(list(self.settings.scopes.values()))
                rows = await asyncio.to_thread(client.search, self.collection,
                    data=[await self.embed(query[:4000])], limit=max(10, self.settings.memory_top_k),
                    filter=f'user_id == "{self.repo.user_id}" and scope_id in {scopes}', timeout=2)
                return {UUID(hit['id']): float(hit['distance']) for hit in rows[0] if hit['distance'] >= .4}
        except Exception as exc:
            self._offline(exc)
            return {}

    async def sync(self):
        if time.monotonic() < self.retry_at:
            return
        async with self.repo.factory() as session:
            rows = (await session.scalars(select(AgentMemory).where(
                *self.repo.owner, AgentMemory.indexed.is_(False)
            ).order_by(AgentMemory.updated_at).limit(10))).all()
        # ③ 异步补齐待同步记录。外部写入完成后按版本确认，避免并发删除被标为已同步。
        for row in rows:
            try:
                client = await self.get_client()
                if row.status == 'active':
                    data = {'id': str(row.id), 'vector': await self.embed(row.content),
                            'user_id': str(row.user_id), 'scope_id': row.scope_id,
                            'memory_type': row.memory_type}
                    await asyncio.to_thread(client.upsert, self.collection, data=[data], timeout=4)
                else:
                    await asyncio.to_thread(client.delete, self.collection, ids=[str(row.id)], timeout=4)
                async with self.repo.factory.begin() as session:
                    await session.execute(update(AgentMemory).where(
                        AgentMemory.id == row.id, AgentMemory.updated_at == row.updated_at,
                        AgentMemory.status == row.status).values(indexed=True))
            except Exception as exc:
                self._offline(exc)
                return

    def _offline(self, exc):
        self.retry_at = time.monotonic() + 30
        logger.warning('语义索引暂不可用，保留待同步记录：%s', type(exc).__name__)

    async def close(self):
        if self.client is not None:
            await asyncio.to_thread(self.client.close)
