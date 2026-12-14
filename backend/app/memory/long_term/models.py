from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, Index, String, func, text
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.core.database import Base


class AgentMemory(Base):
    __tablename__ = 'agent_memory'
    # ① 同一作用域的同一主题只有一条有效记忆，旧版本保留来源以防迟到的任务覆盖。
    __table_args__ = (
        Index('uq_memory_active', 'user_id', 'scope_id', 'memory_key',
              unique=True, postgresql_where=text("status = 'active'")),
        {'comment': '长期记忆表：保存从对话中提取的用户偏好、项目约定等信息及其适用范围和有效状态。'},
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(index=True)
    scope_id: Mapped[str] = mapped_column(String(48))
    memory_type: Mapped[str] = mapped_column(String(16))
    memory_key: Mapped[str] = mapped_column(String(100))
    content: Mapped[str]
    importance: Mapped[int]
    source_message_id: Mapped[UUID | None] = mapped_column(ForeignKey('chat_message.id', ondelete='SET NULL'))
    status: Mapped[str] = mapped_column(String(16), default='active')
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    indexed: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ExtractTask(Base):
    __tablename__ = 'memory_extract_task'
    __table_args__ = {'comment': '长期记忆提取任务表：记录来源消息、处理状态、尝试次数及下次执行时间。'}
    # ② 来源即任务主键，删除会话时同步取消尚未完成的提取。
    message_id: Mapped[UUID] = mapped_column(ForeignKey('chat_message.id', ondelete='CASCADE'), primary_key=True)
    status: Mapped[str] = mapped_column(String(16), default='pending')
    attempts: Mapped[int] = mapped_column(default=0)
    next_run: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
