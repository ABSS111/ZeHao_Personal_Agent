"""会话快照和可展示的消息记录分开保存。"""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.core.database import Base


class ChatThread(Base):
    __tablename__ = 'chat_thread'
    __table_args__ = {'comment': '会话表：保存会话归属、标题及最近一次成功回复后的 AgentScope 上下文快照。'}
    id: Mapped[UUID] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(index=True)
    project_id: Mapped[UUID]
    agent_id: Mapped[UUID]
    title: Mapped[str] = mapped_column(String(200))
    mode: Mapped[str] = mapped_column(String(12), default='single', server_default='single')
    agent_state: Mapped[dict | None] = mapped_column(JSONB)
    state_schema_version: Mapped[int] = mapped_column(default=1)
    version: Mapped[int] = mapped_column(default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChatMessage(Base):
    __tablename__ = 'chat_message'
    # ① 每轮维护一对记录，群聊回复在回答记录内按发言顺序保存，重试复用原轮次。
    __table_args__ = (
        UniqueConstraint('thread_id', 'turn_id', 'role'),
        UniqueConstraint('thread_id', 'sequence'),
        {'comment': '聊天消息表：按会话和轮次记录用户提问、智能体回复、消息顺序及生成状态。'},
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    thread_id: Mapped[UUID] = mapped_column(ForeignKey('chat_thread.id', ondelete='CASCADE'))
    turn_id: Mapped[UUID]
    sequence: Mapped[int]
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[dict] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
