"""自动记忆回归测试。仅在显式指定独立测试库时运行数据库用例。"""

import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from agentscope.message import UserMsg, AssistantMsg
from agentscope.model import StructuredResponse
from agentscope.state import AgentState
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from backend.Setting import AgentSettings, MemorySettings
from backend.app.api.Agent.ChatAgent import ChatAgent
from backend.app.api.Chat.models import ChatMessage, ChatThread
from backend.app.api.Chat.repository import TurnConflict
from backend.app.api.Chat.router import router
from backend.app.api.Chat.schemas import ChatRequest
from backend.app.core.migrations import migrate
from backend.app.memory.long_term.extractor import eligible
from backend.app.memory.long_term.models import AgentMemory, ExtractTask
from backend.app.memory.long_term.schemas import Candidate
from backend.app.memory.manager import MemoryManager
from backend.app.memory.short_term.context import compact_context, measure_context


class ExtractionTests(unittest.TestCase):
    def test_regular_chat_requires_no_command(self):
        self.assertTrue(eligible('我通常用 Python 处理表格。'))
        self.assertFalse(eligible('仅本次用 Go'))
        self.assertFalse(eligible('这是我的 API_KEY: dummy'))
        with self.assertRaises(ValidationError):
            Candidate(memory_key='secret', content='用户的密码是 dummy')


@unittest.skipUnless(os.getenv('MEMORY_TEST_DATABASE_URL'), '需要独立 PostgreSQL 测试库')
class AutoMemoryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        # ① 使用独立随机 schema，不读写工作台数据，也不调用线上模型。
        self.schema = 'test_memory_' + uuid4().hex
        self.engine = create_async_engine(
            os.environ['MEMORY_TEST_DATABASE_URL'],
            connect_args={'server_settings': {'search_path': self.schema}},
        )
        self.addAsyncCleanup(self.engine.dispose)
        async with self.engine.begin() as conn:
            await conn.execute(text(f'CREATE SCHEMA {self.schema}'))
        self.addAsyncCleanup(self.drop_schema)
        await migrate(self.engine)
        self.factory = async_sessionmaker(self.engine, expire_on_commit=False, autoflush=False)
        self.settings = MemorySettings(_env_file=None, memory_user_id=uuid4(),
                                       memory_redis_enabled=False, memory_vector_enabled=False)
        self.manager = MemoryManager(self.factory, self.settings)
        self.addAsyncCleanup(self.manager.close)
        self.thread = uuid4()

    async def drop_schema(self):
        async with self.engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA {self.schema} CASCADE'))

    async def submit(self, message):
        payload = ChatRequest(thread_id=self.thread, message=message)
        turn = await self.manager.chat.begin(payload)
        agent = SimpleNamespace(state=AgentState(session_id=str(self.thread)))
        await self.manager.commit(turn, message, '收到', agent)
        return payload

    async def test_group_speakers_keep_order_on_retry_and_history(self):
        # ① 在真实数据库中验证同一轮多位成员发言、重传及群聊删除。
        chat = self.manager.chat
        payload = ChatRequest(thread_id=self.thread, message='整理技术方案', mode='group', workflow='report')
        turn = await chat.begin(payload)
        speeches = [
            {'id': 'research-1', 'speaker': 'research', 'name': '资料检索', 'content': '依据', 'status': 'done'},
            {'id': 'writer-1', 'speaker': 'writer', 'name': '文档整理', 'content': '草稿', 'status': 'done'},
        ]
        agent = SimpleNamespace(state=AgentState(session_id=str(self.thread)))
        await self.manager.commit(turn, payload.message, '依据与草稿', agent, speakers=speeches)
        self.assertEqual((await chat.begin(payload)).speakers, speeches)
        rows = await chat.messages(self.thread)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['workflow'], 'report')
        self.assertEqual(rows[1]['speakers'], speeches)
        self.assertEqual((await chat.threads())[0]['mode'], 'group')
        with self.assertRaises(TurnConflict):
            await chat.begin(payload.model_copy(update={'target': 'analysis'}))
        self.assertTrue(await chat.delete(self.thread))
        self.assertEqual(await chat.messages(self.thread), [])

    async def test_web_sources_are_published_only_on_success_and_replayed_in_order(self):
        chat = self.manager.chat
        payload = ChatRequest(thread_id=self.thread, message='总结公开网页', web_search=True)
        sources = [
            {'url': 'https://example.com/1', 'domain': 'example.com', 'title': '一',
             'snippet': '摘要', 'status': 'search_result'},
            {'url': 'https://example.org/2', 'domain': 'example.org', 'title': '二',
             'snippet': '正文摘录', 'status': 'extracted'},
        ]
        turn = await chat.begin(payload)
        await chat.finish(turn, 'interrupted', '部分回复', sources=sources)
        self.assertNotIn('sources', (await chat.messages(self.thread))[-1])

        retry = await chat.begin(payload)
        agent = SimpleNamespace(state=AgentState(session_id=str(self.thread)))
        await self.manager.commit(retry, payload.message, '完成', agent, sources=sources)
        self.assertEqual((await chat.begin(payload)).sources, sources)
        rows = await chat.messages(self.thread)
        self.assertNotIn('sources', rows[0])
        self.assertEqual(rows[1]['sources'], sources)

    async def test_auto_extract_correct_replay_and_isolation(self):
        # ② 仅通过成功会话触发提取，重传不能重复落库，失败轮次不可改写上下文。
        manager = self.manager
        first = await self.submit('我的配色偏好是绿色')
        replay = await manager.chat.begin(first)
        self.assertEqual(replay.replay, '收到')
        self.assertEqual(len(await manager.chat.messages(self.thread)), 2)
        failed = await manager.chat.begin(ChatRequest(thread_id=self.thread, message='红色'))
        await manager.chat.finish(failed, 'failed', '')
        await self.submit('以后改成蓝色')
        extract = AsyncMock(side_effect=[
            [Candidate(memory_key='design.color', content='偏好绿色')],
            [Candidate(memory_key='design.color', content='偏好蓝色')],
        ])
        with patch('backend.app.memory.long_term.extractor.extract', extract):
            self.assertTrue(await manager.extractor.process_one())
            self.assertTrue(await manager.extractor.process_one())
            self.assertFalse(await manager.extractor.process_one())
        self.assertEqual(extract.await_args.args[2], [first.message])
        self.assertEqual([m['content'] for m in (await manager.memories.list())['items']], ['偏好蓝色'])
        # ③ 新会话只召回最新偏好，不复用旧状态；其他用户不能读到该偏好。
        other = await manager.chat.begin(ChatRequest(thread_id=uuid4(), message='平时用什么颜色'))
        state, facts = await manager.load(other, '颜色')
        self.assertEqual(state.session_id, str(other.thread_id))
        self.assertEqual([row.content for row in facts], ['偏好蓝色'])
        stranger = MemoryManager(self.factory, self.settings.model_copy(update={'memory_user_id': uuid4()}))
        self.addAsyncCleanup(stranger.close)
        self.assertEqual((await stranger.memories.list())['items'], [])
        self.assertEqual(await stranger.chat.threads(), [])

    async def test_interrupted_job_recovered_and_deleted_thread_not_extracted(self):
        await self.submit('我平时用绿茶做奶茶')
        with patch('backend.app.memory.long_term.extractor.extract', side_effect=TimeoutError):
            await self.manager.extractor.process_one()
        self.assertTrue((await self.manager.memories.list())['pending'])
        await self.manager.chat.delete(self.thread)
        self.assertFalse((await self.manager.memories.list())['pending'])
        self.assertEqual(await self.manager.chat.messages(self.thread), [])

    async def test_delete_history_scoped_cascade_and_memory_retention(self):
        # ① 在隔离库创建已提取和待提取两轮，再创建同一用户另一个项目的会话。
        await self.submit('我的配色偏好是蓝色')
        with patch('backend.app.memory.long_term.extractor.extract',
                   return_value=[Candidate(memory_key='design.color', content='偏好蓝色')]):
            self.assertTrue(await self.manager.extractor.process_one())
        await self.submit('我更偏好浅色背景')
        messages = await self.manager.chat.messages(self.thread)
        ids = [message['id'] for message in messages]
        self.assertEqual(len(ids), 4)
        self.assertTrue((await self.manager.memories.list())['pending'])
        other = MemoryManager(self.factory, self.settings.model_copy(update={'memory_project_id': uuid4()}))
        self.addAsyncCleanup(other.close)
        other_turn = await other.chat.begin(ChatRequest(thread_id=uuid4(), message='其他项目的会话'))

        # ② 通过实际路由验证归属和重复删除，只有提交成功的请求可以清理缓存。
        app = FastAPI()
        app.include_router(router)
        app.state.memory = self.manager
        url = f'/chat/threads/{self.thread}'
        async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
            with patch.object(self.manager.cache, 'remove', new_callable=AsyncMock) as remove:
                self.assertEqual((await client.delete(f'/chat/threads/{other_turn.thread_id}')).status_code, 404)
                remove.assert_not_awaited()
                response = await client.delete(url)
                self.assertEqual((response.status_code, response.content), (204, b''))
                self.assertEqual((await client.delete(url)).status_code, 404)
                remove.assert_awaited_once_with(self.thread)
            self.assertEqual((await client.get('/chat/threads')).json(), [])
            self.assertEqual((await client.get(url + '/messages')).json(), [])

        # ③ 直接检查表，避免关联查询因主表被删除而掩盖孤立记录。
        async with self.factory() as session:
            self.assertIsNone(await session.get(ChatThread, self.thread))
            self.assertIsNone(await session.scalar(select(ChatMessage.id).where(ChatMessage.id.in_(ids))))
            self.assertIsNone(await session.scalar(select(ExtractTask.message_id).where(ExtractTask.message_id.in_(ids))))
            memory = await session.scalar(select(AgentMemory))
            self.assertEqual((memory.content, memory.status, memory.source_message_id), ('偏好蓝色', 'active', None))
        self.assertEqual(len(await other.chat.messages(other_turn.thread_id)), 2)
        self.assertFalse(self.manager.busy)

    async def test_compacted_state_restores_without_changing_history(self):
        # ① 在隔离库中使用真实工作记忆与摘要流程，只替换模型的网络请求。
        payload = ChatRequest(thread_id=self.thread, message='a' * 26500)
        turn = await self.manager.chat.begin(payload)
        state, _ = await self.manager.load(turn, payload.message)
        state.context = [UserMsg(name='user', content=payload.message),
                         AssistantMsg(name='agent', content='最近的回复')]
        settings = AgentSettings(_env_file=None, deepseek_api_key='test')
        memory = self.settings.model_copy(update={'memory_context_size': 8192})
        with patch('backend.app.api.Agent.ChatAgent.get_agent_settings', return_value=settings), \
             patch('backend.app.api.Agent.ChatAgent.get_memory_settings', return_value=memory):
            agent = await ChatAgent().init_agent(state)
        before = await measure_context(agent)
        summary = StructuredResponse(content={
            key: '保存设计约束' for key in agent.context_config.summary_schema['properties']
        })
        with patch.object(agent.model, 'generate_structured_output', return_value=summary):
            after = await compact_context(agent, before)
        self.assertLess(after.used_tokens, before.used_tokens)
        await self.manager.commit(turn, payload.message, '最近的回复', agent)

        # ② 下一轮恢复摘要和近期消息，历史接口仍可读取全部原文。
        following = ChatRequest(thread_id=self.thread, message='继续')
        next_turn = await self.manager.chat.begin(following)
        restored, _ = await self.manager.load(next_turn, following.message)
        self.assertIn('保存设计约束', restored.summary)
        self.assertEqual(restored.context[-1].get_text_content(), '最近的回复')
        self.assertEqual((await self.manager.chat.messages(self.thread))[0]['content'], payload.message)
        self.assertEqual((await self.manager.chat.current_snapshot(self.thread))['summary'], restored.summary)
