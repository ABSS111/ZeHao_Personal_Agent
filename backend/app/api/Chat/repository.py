"""短事务维护消息顺序、幂等重试、会话状态和记忆任务。"""

from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import defer

from backend.app.memory.long_term.models import ExtractTask

from .models import ChatMessage, ChatThread
from .schemas import ChatRequest


class TurnConflict(Exception):
    """当前轮次和服务端记录冲突，客户端应先同步历史。"""


@dataclass
class Turn:
    thread_id: UUID
    question_id: UUID
    reply_id: UUID
    version: int
    replay: str | None = None
    speakers: list[dict] | None = None
    sources: list[dict] | None = None


class ChatRepository:
    def __init__(self, factory, settings):
        self.factory = factory
        self.settings = settings
        self.owner = (
            ChatThread.user_id == settings.memory_user_id,
            ChatThread.project_id == settings.memory_project_id,
            ChatThread.agent_id == settings.memory_agent_id,
        )

    async def recover(self):
        # ① 单进程服务重启后，上次意外中断的回复可以原轮次重试。
        async with self.factory.begin() as session:
            await session.execute(update(ChatMessage).where(
                ChatMessage.thread_id.in_(select(ChatThread.id).where(*self.owner)),
                ChatMessage.status == 'generating').values(status='interrupted'))

    async def begin(self, payload: ChatRequest) -> Turn:
        thread_id = payload.thread_id
        async with self.factory.begin() as session:
            # ① 只取元数据，命中 Redis 时无需读出整份 JSONB 快照。
            thread = await session.scalar(select(ChatThread).options(defer(ChatThread.agent_state))
                                          .where(ChatThread.id == thread_id).with_for_update())
            if thread is None:
                thread = ChatThread(id=thread_id, user_id=self.settings.memory_user_id,
                                    project_id=self.settings.memory_project_id,
                                    agent_id=self.settings.memory_agent_id,
                                    title=payload.message.strip()[:22], mode=payload.mode)
                session.add(thread)
                await session.flush()
            elif (thread.user_id, thread.project_id, thread.agent_id) != (
                self.settings.memory_user_id, self.settings.memory_project_id, self.settings.memory_agent_id
            ):
                raise TurnConflict('该会话不可用，请新建对话')
            if thread.state_schema_version != 1:
                raise TurnConflict('会话格式需要升级，请先保留历史记录')
            if thread.mode != payload.mode:
                raise TurnConflict('当前会话类型已确定，请刷新页面或新建会话')

            # ② 网络重传时直接返回已提交的回答。旧轮次禁止用新的上下文改写。
            question_content = {'text': payload.message}
            if payload.mode == 'group':
                question_content.update(target=payload.target, workflow=payload.workflow)
            elif payload.web_search:
                # 普通单聊保留原有消息格式，重试联网轮次时核对同一联网设置。
                question_content['web_search'] = True
            pair = (await session.scalars(select(ChatMessage).where(
                ChatMessage.thread_id == thread_id, ChatMessage.turn_id == payload.turn_id
            ).order_by(ChatMessage.sequence))).all()
            last = await session.scalar(select(ChatMessage).where(ChatMessage.thread_id == thread_id)
                                        .order_by(ChatMessage.sequence.desc()).limit(1))
            if pair:
                question, reply = pair
                if question.content != question_content:
                    raise TurnConflict('同一轮次不能更换问题或执行方式')
                if reply.status == 'completed':
                    return Turn(thread_id, question.id, reply.id, thread.version, reply.content['text'],
                                speakers=reply.content.get('speakers'), sources=reply.content.get('sources'))
                if reply.id != last.id:
                    raise TurnConflict('只能重试最后一轮，请重新发送该问题')
            if last and last.status == 'generating':
                raise TurnConflict('当前会话正在生成回复，请稍后重试')
            if pair:
                reply.status, reply.content = 'generating', {'text': ''}
            else:
                # ③ 在生成开始前提交一对消息，退出事务后再调用外部模型。
                sequence = last.sequence + 1 if last else 1
                question = ChatMessage(id=uuid4(), thread_id=thread_id, turn_id=payload.turn_id,
                                       sequence=sequence, role='user', status='completed',
                                       content=question_content)
                reply = ChatMessage(id=uuid4(), thread_id=thread_id, turn_id=payload.turn_id,
                                    sequence=sequence + 1, role='assistant', status='generating',
                                    content={'text': ''})
                session.add_all([question, reply])
            thread.updated_at = func.now()
            return Turn(thread_id, question.id, reply.id, thread.version)

    async def snapshot(self, turn):
        async with self.factory() as session:
            return await session.scalar(select(ChatThread.agent_state).where(
                *self.owner, ChatThread.id == turn.thread_id, ChatThread.version == turn.version))

    async def current_snapshot(self, thread_id: UUID):
        # ① 只读当前身份最近提交的工作记忆，不创建空会话或读取全部历史消息。
        async with self.factory() as session:
            return await session.scalar(select(ChatThread.agent_state).where(
                *self.owner, ChatThread.id == thread_id))

    async def finish(self, turn, status, text, state=None, extract=False, speakers=None, sources=None):
        async with self.factory.begin() as session:
            # ① 只有仍在生成的回复可以更新；客户端断开后的清理不可覆盖成功记录。
            content = {'text': text}
            if speakers is not None:
                content['speakers'] = speakers
            if status == 'completed' and sources:
                content['sources'] = sources
            result = await session.execute(update(ChatMessage).where(
                ChatMessage.id == turn.reply_id, ChatMessage.status == 'generating'
            ).values(status=status, content=content))
            if status != 'completed':
                return
            if not result.rowcount or state is None:
                raise TurnConflict('该回复已结束')
            # ② 回复、快照和任务原子提交，版本冲突时整轮回滚。
            changed = await session.execute(update(ChatThread).where(
                *self.owner, ChatThread.id == turn.thread_id, ChatThread.version == turn.version
            ).values(agent_state=state, version=turn.version + 1, updated_at=func.now()))
            if not changed.rowcount:
                raise TurnConflict('会话已更新，请刷新页面')
            # ③ 正常聊天自动创建提取任务，不依赖页面操作或特定口令。
            if extract:
                session.add(ExtractTask(message_id=turn.question_id))

    async def threads(self):
        async with self.factory() as session:
            rows = await session.execute(select(ChatThread.id, ChatThread.title, ChatThread.updated_at, ChatThread.mode)
                                         .where(*self.owner).order_by(ChatThread.updated_at.desc()))
            return [dict(row) for row in rows.mappings()]

    async def messages(self, thread_id):
        # ① 展示只返回聊天正文，内部快照和模型推理信息不离开后端。
        async with self.factory() as session:
            records = await session.scalars(select(ChatMessage).join(ChatThread).where(
                *self.owner, ChatThread.id == thread_id).order_by(ChatMessage.sequence))
            return [dict(id=row.id, turn_id=row.turn_id, role=row.role, status=row.status,
                         content=row.content['text'], **{
                             key: row.content[key] for key in ('target', 'workflow', 'speakers', 'web_search', 'sources')
                             if key in row.content
                         }) for row in records]

    async def delete(self, thread_id: UUID) -> bool:
        """删除当前用户、项目和智能体名下的一条会话，返回是否实际删除。"""
        async with self.factory.begin() as session:
            # ① 归属校验和删除在同一条 SQL 内完成，避免先查后删的并发间隙。
            deleted_id = await session.scalar(
                delete(ChatThread)
                .where(*self.owner, ChatThread.id == thread_id)
                .returning(ChatThread.id)
            )
        # ② 事务提交后才报告结果。外键级联删除消息和提取任务，长期记忆仅解除来源关联。
        return deleted_id is not None
