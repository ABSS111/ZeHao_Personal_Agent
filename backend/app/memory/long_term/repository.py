"""数据库是唯一有效记忆来源，检索结果也必须在这里校验。"""

from datetime import datetime, timezone

from sqlalchemy import func, or_, select

from backend.app.api.Chat.models import ChatMessage, ChatThread

from .models import AgentMemory, ExtractTask
from .schemas import Candidate


def as_dict(row):
    return dict(id=row.id, scope=row.scope_id.split(':')[0], memory_type=row.memory_type,
                memory_key=row.memory_key, content=row.content, importance=row.importance,
                expires_at=row.expires_at, updated_at=row.updated_at)


class MemoryRepository:
    def __init__(self, factory, settings):
        self.factory = factory
        self.settings = settings
        self.user_id = settings.memory_user_id
        self.owner = (AgentMemory.user_id == self.user_id,
                      AgentMemory.scope_id.in_(list(settings.scopes.values())))
        self.valid = (*self.owner, AgentMemory.status == 'active',
                      or_(AgentMemory.expires_at.is_(None), AgentMemory.expires_at > func.now()))

        self.source_ids = select(ChatMessage.id).join(ChatThread).where(
            ChatThread.user_id == self.user_id, ChatThread.project_id == settings.memory_project_id,
            ChatThread.agent_id == settings.memory_agent_id)

    async def list(self, query='', offset=0, limit=20):
        stmt = select(AgentMemory).where(*self.valid)
        if query:
            stmt = stmt.where(AgentMemory.content.icontains(query, autoescape=True))
        async with self.factory() as session:
            rows = (await session.scalars(stmt.order_by(AgentMemory.updated_at.desc(), AgentMemory.id)
                                          .offset(offset).limit(limit + 1))).all()
            pending = select(ExtractTask.message_id).where(
                ExtractTask.message_id.in_(self.source_ids), ExtractTask.status.in_(['pending', 'running']))
            return {'items': [as_dict(row) for row in rows[:limit]], 'has_more': len(rows) > limit,
                    'pending': await session.scalar(select(pending.exists()))}

    @staticmethod
    def retire(row, status, when=None):
        row.status, row.indexed = status, False
        row.updated_at = when or datetime.now(timezone.utc)
        if status == 'deleted':
            row.content = ''

    async def save(self, session, item: Candidate, source: ChatMessage):
        # ① 记忆必须来自真实用户消息。按消息时间判断新旧，避免重试覆盖新偏好。
        scope = self.settings.scopes[item.scope]
        key = item.memory_key
        when = source.created_at
        same_scope = (AgentMemory.user_id == self.user_id, AgentMemory.scope_id == scope)
        previous = await session.scalar(select(AgentMemory).where(
            *same_scope, AgentMemory.memory_key == key
        ).order_by(AgentMemory.updated_at.desc(), AgentMemory.created_at.desc()).limit(1).with_for_update())
        # ② 延迟任务不可覆盖用户后来的更正或删除。重复正文不额外生成新版本。
        if previous and previous.updated_at > when:
            return None
        active = previous and previous.status == 'active'
        if item.operation == 'forget':
            if active:
                self.retire(previous, 'deleted', when)
            return None
        duplicate = await session.scalar(select(AgentMemory).where(
            *same_scope, *self.valid, AgentMemory.content == item.content).limit(1))
        if duplicate:
            return duplicate
        if active:
            self.retire(previous, 'superseded', when)
            await session.flush()
        # ③ 每个语义版本使用独立 ID，Milvus 尚未同步时也无法命中失效正文。
        row = AgentMemory(user_id=self.user_id, scope_id=scope, memory_type=item.memory_type,
                          memory_key=key, content=item.content, importance=item.importance,
                          expires_at=item.expires_at, source_message_id=source.id,
                          updated_at=when)
        session.add(row)
        await session.flush()
        return row

    async def get_for_change(self, session, memory_id):
        return await session.scalar(select(AgentMemory).where(
            *self.valid, AgentMemory.id == memory_id).with_for_update())
