"""验证 SSE 协议及真实 AgentScope 事件链路，模型输出使用本地测试数据。"""

import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

from agentscope.event import (
    ReplyEndEvent,
    ReplyFinishedReason,
    ReplyStartEvent,
    TextBlockDeltaEvent,
    ThinkingBlockDeltaEvent,
)
from agentscope.message import TextBlock, UserMsg
from agentscope.model import ChatResponse, StructuredResponse
from agentscope.state import AgentState
from fastapi.testclient import TestClient

from backend.Setting import AgentSettings, MemorySettings
from backend.app.api.Agent.ChatAgent import ChatAgent
from backend.app.api.Chat.schemas import ChatRequest
from backend.app.api.Chat.repository import Turn
from backend.app.api.Chat.service import ChatResponse as StreamingChatResponse
from backend.main import app

THREAD_ID = "7d39da6e-8b6c-4f22-aead-158b18d0349f"


def protocol_manager():
    # ① 协议测试只替换外部存储，数据库事务单独在隔离库验证。
    turn = Turn(UUID(THREAD_ID), uuid4(), uuid4(), 0)
    return SimpleNamespace(busy=set(), load=AsyncMock(return_value=(None, [])), commit=AsyncMock(),
                           chat=SimpleNamespace(begin=AsyncMock(return_value=turn), finish=AsyncMock()))


def parse_sse(content):
    """① 按 SSE 空行拆帧，再解析 JSON，检查消息换行不会破坏协议。"""
    result = []
    for frame in content.split("\n\n"):
        if not frame:
            continue
        event_line, data_line = frame.split("\n", 1)
        result.append((event_line.removeprefix("event: "),
                       json.loads(data_line.removeprefix("data: "))))
    return result


class FakeAgent:
    def __init__(self, events):
        self.state = AgentState()
        self.model = SimpleNamespace(context_size=65536, count_tokens=AsyncMock(return_value=42))
        self.context_config = SimpleNamespace(trigger_ratio=0.8)
        self.events = events
        self.closed = False
        self.received = None

    async def reply_stream(self, message):
        # ① 保留输入并模拟框架事件；finally 用于验证提前退出后的资源清理。
        self.received = message
        try:
            for event in self.events:
                if isinstance(event, BaseException):
                    raise event
                yield event
        finally:
            self.closed = True


class ChatSSETests(unittest.TestCase):
    def setUp(self):
        self.manager = protocol_manager()
        binding = patch.object(app.state, 'memory', self.manager, create=True)
        binding.start()
        self.addCleanup(binding.stop)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.payload = {"thread_id": THREAD_ID, "message": "你好"}

    def post_with_agent(self, agent):
        with patch(
            "backend.app.api.Chat.router.ChatAgent.init_agent",
            new_callable=AsyncMock,
            return_value=agent,
        ):
            return self.client.post("/chat", json=self.payload)

    def test_stream_events_and_json_newlines(self):
        agent = FakeAgent([
            ReplyStartEvent(session_id="session", reply_id="reply", name="test"),
            ThinkingBlockDeltaEvent(reply_id="reply", block_id="thinking", delta="private"),
            TextBlockDeltaEvent(reply_id="reply", block_id="text", delta="你好\n"),
            TextBlockDeltaEvent(reply_id="reply", block_id="text", delta="世界"),
            ReplyEndEvent(session_id="session", reply_id="reply"),
        ])
        response = self.post_with_agent(agent)
        events = parse_sse(response.text)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
        self.assertEqual(response.headers["cache-control"], "no-cache")
        self.assertEqual([kind for kind, _ in events], ["start", "delta", "delta", "done"])
        self.assertEqual("".join(data["delta"] for kind, data in events if kind == "delta"),
                         "你好\n世界")
        self.assertTrue(all(data["thread_id"] == THREAD_ID for _, data in events))
        self.assertNotIn("private", response.text)
        self.assertEqual(agent.received.role, "user")
        self.assertEqual(agent.received.metadata["thread_id"], THREAD_ID)
        self.assertTrue(agent.closed)
        self.manager.commit.assert_awaited_once()

    def test_single_chat_selects_research_agent_and_keeps_sse_contract(self):
        agent = FakeAgent([
            ReplyStartEvent(session_id='s', reply_id='r', name='test'),
            TextBlockDeltaEvent(reply_id='r', block_id='text', delta='查到网页来源'),
            ReplyEndEvent(session_id='s', reply_id='r'),
        ])
        path = 'backend.app.api.Chat.router'
        async def load_research(state, memories, *, sources):
            sources.add(
                ('https', 'example.com', None, '/', ''), 'https://example.com/', '来源', '摘要', {},
                extracted=True,
            )
            return agent

        with (
            patch(f'{path}.build_research_agent', new=AsyncMock(side_effect=load_research)) as research,
            patch(f'{path}.ChatAgent.init_agent', new_callable=AsyncMock) as regular,
        ):
            response = self.client.post('/chat', json={**self.payload, 'web_search': True})
            self.assertEqual(response.status_code, 200)
            events = parse_sse(response.text)
            self.assertEqual([kind for kind, _ in events], ['start', 'delta', 'done'])
            self.assertEqual(events[-1][1]['sources'], self.manager.commit.await_args.kwargs['sources'])
            self.assertEqual(events[-1][1]['sources'][0]['status'], 'extracted')
            research.assert_awaited_once()
            regular.assert_not_awaited()
            invalid = self.client.post('/chat', json={**self.payload, 'mode': 'group', 'web_search': True})
            self.assertEqual(invalid.status_code, 422)
            research.assert_awaited_once()

    def test_group_starts_members_before_public_text_and_drops_empty_completed_reply(self):
        leader = FakeAgent([])
        leader.name = 'group_leader'

        async def events(agent, message, route):
            yield ReplyStartEvent(session_id='s', reply_id='first', name='group_research')
            yield ReplyStartEvent(session_id='s', reply_id='second', name='group_analysis')
            yield ThinkingBlockDeltaEvent(reply_id='first', block_id='hidden', delta='private reasoning')
            yield TextBlockDeltaEvent(reply_id='second', block_id='body', delta='项目结论')
            yield ReplyEndEvent(session_id='s', reply_id='second')
            yield ReplyEndEvent(session_id='s', reply_id='first')

        with (
            patch('backend.app.api.Chat.router.ChatAgent.init_agent', new=AsyncMock(return_value=leader)),
            patch('backend.app.api.Chat.service.group_events', new=events),
        ):
            # 点名路线无需联网模型，注入两条交错的框架事件以锁定 SSE 行为。
            response = self.client.post('/chat', json={**self.payload, 'mode': 'group', 'target': 'research'})

        frames = parse_sse(response.text)
        self.assertEqual([kind for kind, _ in frames],
                         ['start', 'member_start', 'member_start', 'member_delta', 'member', 'member', 'done'])
        self.assertEqual([data['id'] for kind, data in frames if kind == 'member_start'], ['first', 'second'])
        self.assertEqual(frames[3][1]['id'], frames[4][1]['speech']['id'])
        self.assertEqual(frames[5][1]['speech']['content'], '')
        self.assertNotIn('private reasoning', response.text)
        saved = self.manager.commit.await_args.kwargs['speakers']
        self.assertEqual([speech['id'] for speech in saved], ['second'])

    def test_group_replay_only_returns_saved_public_speech(self):
        turn = self.manager.chat.begin.return_value
        turn.replay = '资料检索：网页依据'
        turn.speakers = [{'id': 'saved', 'speaker': 'research', 'name': '资料检索',
                          'content': '网页依据', 'status': 'done'}]
        response = self.client.post('/chat', json={**self.payload, 'mode': 'group'})
        self.assertEqual([kind for kind, _ in parse_sse(response.text)], ['start', 'member', 'done'])
        self.manager.load.assert_not_awaited()

    def test_snapshot_failure_does_not_emit_done(self):
        self.manager.commit.side_effect = RuntimeError('connection details')
        response = self.post_with_agent(FakeAgent([ReplyEndEvent(session_id='s', reply_id='r')]))
        self.assertEqual([kind for kind, _ in parse_sse(response.text)], ['error'])
        self.assertNotIn('connection details', response.text)
        self.assertFalse(self.manager.busy)
        self.manager.chat.finish.assert_awaited_once()

    def test_delete_busy_or_failed_thread_does_not_evict_cache(self):
        # ① 生成中的会话不能删除，也不能错误释放当前生成任务持有的占用。
        thread_id = UUID(THREAD_ID)
        url = f'/chat/threads/{thread_id}'
        self.manager.busy.add(thread_id)
        self.manager.chat.delete = AsyncMock(side_effect=RuntimeError('private database error'))
        self.manager.cache = SimpleNamespace(remove=AsyncMock())
        self.assertEqual(self.client.delete(url).status_code, 409)
        self.assertIn(thread_id, self.manager.busy)
        self.assertEqual(self.client.delete('/chat/threads/not-a-uuid').status_code, 422)
        self.manager.chat.delete.assert_not_awaited()

        # ② 删除失败后释放本次占用，禁止清理缓存或外泄底层异常。
        self.manager.busy.remove(thread_id)
        response = self.client.delete(url)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn('private database error', response.text)
        self.manager.cache.remove.assert_not_awaited()
        self.assertFalse(self.manager.busy)

    def test_usage_reads_snapshot_without_exposing_text(self):
        state = AgentState(session_id=THREAD_ID, summary='不应外发的摘要')
        state.context = [UserMsg(name='user', content='不应外发的正文')]
        self.manager.chat.current_snapshot = AsyncMock(return_value=state.model_dump(mode='json'))
        with patch('backend.app.api.Agent.ChatAgent.get_agent_settings',
                   return_value=AgentSettings(_env_file=None, deepseek_api_key='test')):
            result = self.client.get('/chat/context', params={'thread_id': THREAD_ID})
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.json()['has_summary'])
        self.assertGreater(result.json()['used_tokens'], 0)
        self.assertNotIn('不应外发', result.text)
        self.manager.chat.current_snapshot.assert_awaited_once_with(UUID(THREAD_ID))

    def test_reply_crosses_threshold_and_compacts_or_recovers(self):
        # ① 让输入低于阈值、回复越过阈值。只模拟外部模型，压缩和流事件都走框架。
        for fail in (False, True):
            with self.subTest(fail=fail):
                state = AgentState(session_id=THREAD_ID)
                state.context = [UserMsg(name='user', content='a' * 24500)]
                settings = AgentSettings(_env_file=None, deepseek_api_key='test')
                memory = MemorySettings(_env_file=None, memory_context_size=8192)
                with patch('backend.app.api.Agent.ChatAgent.get_agent_settings', return_value=settings), \
                     patch('backend.app.api.Agent.ChatAgent.get_memory_settings', return_value=memory):
                    agent = asyncio.run(ChatAgent().init_agent(state))
                text = 'b' * 2000

                async def chunks():
                    yield ChatResponse(content=[TextBlock(id='text', text=text)], is_last=False)
                    yield ChatResponse(content=[TextBlock(id='text', text=text)], is_last=True)

                summary = StructuredResponse(content={
                    key: '摘要内容' for key in agent.context_config.summary_schema['properties']
                })
                with patch.object(agent.model, '_call_with_retries', return_value=chunks()), \
                     patch.object(agent.model, 'generate_structured_output', new_callable=AsyncMock,
                                  return_value=summary, side_effect=TimeoutError if fail else None) as generate:
                    events = parse_sse(self.post_with_agent(agent).text)
                self.assertEqual([kind for kind, _ in events], ['start', 'delta', 'compressing', 'done'])
                before, done = events[-2][1]['context'], events[-1][1]
                self.assertGreaterEqual(before['used_tokens'], 6554)
                self.assertEqual(done['context']['total_tokens'], 8192)
                self.assertEqual(done['context']['has_summary'], not fail)
                self.assertEqual(done['compression'], 'deferred' if fail else 'compressed')
                self.assertEqual(self.manager.commit.await_args.args[2], text)
                if fail:
                    self.assertEqual(done['context'], before)
                    self.assertIs(agent.state, state)
                else:
                    self.assertLess(done['context']['used_tokens'], 6554)
                    self.assertIn('摘要内容', agent.state.summary)
                generate.assert_awaited_once()

    def test_invalid_request_does_not_initialize_agent(self):
        with patch("backend.app.api.Chat.router.ChatAgent.init_agent", new_callable=AsyncMock) as init:
            for payload in [
                {"thread_id": THREAD_ID, "message": ""},
                {"thread_id": THREAD_ID, "message": " \n\t"},
                {"thread_id": "invalid", "message": "你好"},
                {"message": "你好"},
            ]:
                with self.subTest(payload=payload):
                    self.assertEqual(self.client.post("/chat", json=payload).status_code, 422)
            init.assert_not_awaited()

    def test_initialization_error_returns_sanitized_503(self):
        with patch("backend.app.api.Chat.router.ChatAgent.init_agent", new_callable=AsyncMock,
                   side_effect=ValueError("secret-api-key")):
            response = self.client.post("/chat", json=self.payload)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("secret-api-key", response.text)

    def test_stream_exception_returns_error_without_done(self):
        agent = FakeAgent([RuntimeError("secret-api-key")])
        response = self.post_with_agent(agent)
        self.assertEqual([kind for kind, _ in parse_sse(response.text)], ["error"])
        self.assertNotIn("secret-api-key", response.text)
        self.assertTrue(agent.closed)

    def test_framework_error_event_is_not_success(self):
        agent = FakeAgent([
            ReplyEndEvent(session_id="session", reply_id="reply",
                          finished_reason=ReplyFinishedReason.ERROR),
            RuntimeError("must-not-send-another-error"),
        ])
        response = self.post_with_agent(agent)
        self.assertEqual([kind for kind, _ in parse_sse(response.text)], ["error"])
        self.assertTrue(agent.closed)

    def test_unfinished_stream_returns_error(self):
        response = self.post_with_agent(FakeAgent([]))
        events = parse_sse(response.text)
        self.assertEqual(events[0][0], "error")
        self.assertEqual(events[0][1]["code"], "STREAM_INCOMPLETE")

    def test_actual_agentscope_agent_streams_model_deltas(self):
        # ① 构造真实 AgentScope Agent，仅替换模型的外部调用，验证框架事件转换。
        settings = AgentSettings(_env_file=None, deepseek_api_key="test-key")
        with patch("backend.app.api.Agent.ChatAgent.get_agent_settings", return_value=settings):
            agent = asyncio.run(ChatAgent().init_agent())

        async def model_chunks():
            # ② 2.x 模型先发送增量，最后发送完整结果；不能将完整结果重复输出。
            yield ChatResponse(content=[TextBlock(id="text", text="你好")], is_last=False)
            yield ChatResponse(content=[TextBlock(id="text", text="，世界")], is_last=False)
            yield ChatResponse(content=[TextBlock(id="text", text="你好，世界")], is_last=True)

        with patch.object(agent.model, "_call_with_retries", new_callable=AsyncMock,
                          return_value=model_chunks()) as model_call:
            response = self.post_with_agent(agent)

        events = parse_sse(response.text)
        self.assertEqual([kind for kind, _ in events], ["start", "delta", "delta", "done"])
        self.assertEqual("".join(data["delta"] for kind, data in events if kind == "delta"),
                         "你好，世界")
        self.assertEqual(events[-1][1]["finished_reason"], "completed")
        self.assertTrue(agent.model.stream)
        self.assertTrue(agent.react_config.interruption_raise_cancelled_error)
        model_call.assert_awaited_once()


class ChatCancellationTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancellation_closes_underlying_stream(self):
        entered_model = asyncio.Event()
        closed_model = asyncio.Event()

        class WaitingAgent:
            state = AgentState()

            async def reply_stream(self, message):
                # ① 模拟等待模型输出；取消消费者后必须进入资源清理路径。
                try:
                    entered_model.set()
                    await asyncio.Event().wait()
                    yield
                finally:
                    closed_model.set()

        manager = protocol_manager()
        payload = ChatRequest(thread_id=UUID(THREAD_ID), message='hello')
        turn = await manager.chat.begin(payload)
        manager.busy.add(turn.thread_id)
        response = StreamingChatResponse(manager, turn, payload, WaitingAgent())
        task = asyncio.create_task(response({'type': 'http', 'asgi': {'spec_version': '2.4'}},
                                            AsyncMock(), AsyncMock()))
        await asyncio.wait_for(entered_model.wait(), timeout=2)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(closed_model.is_set())
        self.assertFalse(manager.busy)
        manager.chat.finish.assert_awaited_once_with(turn, 'interrupted', '')
        manager.commit.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
