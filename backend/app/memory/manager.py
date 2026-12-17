"""记忆资源的生命周期与聊天读写入口，单进程内每个会话只生成一轮。"""

import asyncio
import logging

from backend.app.api.Chat.repository import ChatRepository

from .long_term.embedding import VectorIndex
from .long_term.extractor import Extractor, eligible
from .long_term.repository import MemoryRepository
from .long_term.retriever import recall
from .short_term.cache import StateCache
from .short_term.service import restore_state

logger = logging.getLogger(__name__)


class MemoryManager:
    def __init__(self, factory, settings):
        self.chat = ChatRepository(factory, settings)
        self.memories = MemoryRepository(factory, settings)
        self.cache = StateCache(settings)
        self.extractor = Extractor(self.memories)
        self.vectors = VectorIndex(self.memories) if settings.memory_vector_enabled else None
        self.busy = set()
        self.wakeup = asyncio.Event()
        self.workers = []

    async def start(self):
        # ① 先恢复上次非正常退出的记录，再启动各自独立的后台任务。
        await self.chat.recover()
        await self.extractor.recover()
        self.workers.append(asyncio.create_task(self._work(self.extractor.process_one, 10, self.wakeup)))
        if self.vectors:
            self.workers.append(asyncio.create_task(self._work(self.vectors.sync, 5)))

    @staticmethod
    async def _work(job, interval, event=None):
        while True:
            try:
                if await job():
                    continue
            except Exception as exc:
                logger.warning('后台记忆任务将在稍后重试：%s', type(exc).__name__)
            if event is None:
                await asyncio.sleep(interval)
            else:
                try:
                    await asyncio.wait_for(event.wait(), interval)
                except TimeoutError:
                    pass
                event.clear()

    async def load(self, turn, message):
        # ② 会话历史与跨会话偏好分别加载，避免把长期记忆重复写进历史。
        state = await restore_state(self.chat, self.cache, turn)
        memories = await recall(self.memories, self.vectors, message)
        return state, memories

    async def commit(self, turn, message, answer, agent, speakers=None, sources=None):
        # ③ 只提交框架结束后的完整状态。持久化成功后再通知提取器并刷新缓存。
        state = agent.state.model_dump(mode='json')
        await self.chat.finish(
            turn, 'completed', answer, state, extract=eligible(message), speakers=speakers, sources=sources,
        )
        self.wakeup.set()
        await self.cache.write(turn.thread_id, turn.version + 1, state)

    async def close(self):
        # ④ 先停止使用数据库的任务，最后归还外部资源。
        for worker in self.workers:
            worker.cancel()
        await asyncio.gather(*self.workers, return_exceptions=True)
        await self.cache.close()
        if self.vectors:
            await self.vectors.close()
