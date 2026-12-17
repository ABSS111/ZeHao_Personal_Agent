"""将 AgentScope 事件转换为 SSE，成功提交后才发出 done。"""

import asyncio
import json
import logging
from contextlib import aclosing

import anyio
from agentscope.event import ReplyEndEvent, ReplyFinishedReason, ReplyStartEvent, TextBlockDeltaEvent
from agentscope.message import AssistantMsg, UserMsg
from fastapi.responses import StreamingResponse

from backend.app.api.Agent.GroupAgent import MEMBERS, group_events, member_key, select_route
from backend.app.memory.short_term.context import compact_context, measure_context

logger = logging.getLogger(__name__)


def encode_sse(event, data):
    return f'event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n'


class ChatResponse(StreamingResponse):
    """即使客户端在收到第一个分片前断开，也释放会话占用。"""

    def __init__(self, manager, turn, payload, agent, *, sources=None):
        self.manager = manager
        self.turn = turn
        self.parts = []
        self.speakers = [] if payload.mode == 'group' else None
        self.sources = sources
        self.finished = turn.replay is not None
        streamer = stream_group if self.speakers is not None else stream_chat
        super().__init__(streamer(payload, agent, self), media_type='text/event-stream',
                         headers={'Cache-Control': 'no-cache'})

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            # ① 断开可能发生在 ASGI 发送期间。显式关闭生成器并保护短暂的清理事务。
            try:
                with anyio.CancelScope(shield=True):
                    try:
                        await self.body_iterator.aclose()
                    finally:
                        if not self.finished:
                            await self.abort('interrupted')
            finally:
                self.manager.busy.discard(self.turn.thread_id)

    async def abort(self, status):
        if self.speakers is None:
            await self.manager.chat.finish(self.turn, status, ''.join(self.parts))
        else:
            for speech in self.speakers:
                if speech['status'] == 'streaming':
                    speech['status'] = 'stopped' if status == 'interrupted' else 'error'
            await self.manager.chat.finish(self.turn, status, group_text(self.speakers), speakers=self.speakers)
        self.finished = True


async def finish_reply(agent, response, common, question, answer, previous_summary):
    # ① 普通聊天和群聊共用压缩及提交路径，成功落库后才发送完成事件。
    usage = None
    status = 'compressed' if agent.state.summary != previous_summary else None
    try:
        usage = await measure_context(agent)
        if usage.used_tokens >= usage.trigger_tokens and agent.state.context:
            yield encode_sse('compressing', {**common, 'context': usage.model_dump()})
            before = usage
            usage = await compact_context(agent, before)
            status = 'compressed' if usage.used_tokens < before.used_tokens else 'deferred'
    except Exception as error:
        logger.warning('本轮上下文统计不可用，异常类型=%s', type(error).__name__)
    # ② 回复与来源使用同一个快照，提交成功后再在 done 帧里公开。
    sources = response.sources.snapshot() if response.sources is not None else []
    await response.manager.commit(response.turn, question, answer, agent, speakers=response.speakers, sources=sources)
    response.finished = True
    yield encode_sse('done', {**common, 'finished_reason': 'completed', 'compression': status,
                              'context': usage.model_dump() if usage else None,
                              **({'sources': sources} if sources else {})})


def group_text(speakers):
    return '\n\n'.join(f"{speech['name']}：{speech['content']}" for speech in speakers if speech['content'])


async def stream_group(payload, agent, response: ChatResponse):
    turn = response.turn
    common = {'thread_id': str(payload.thread_id), 'turn_id': str(payload.turn_id), 'reply_id': str(turn.reply_id)}
    yield encode_sse('start', common)
    if turn.replay is not None:
        # ① 续传只重放数据库里已保存的成员消息，保持原发言顺序和标识。
        for speech in turn.speakers or []:
            yield encode_sse('member', {**common, 'speech': speech})
        yield encode_sse('done', {**common, 'finished_reason': 'completed'})
        return

    names = {}
    speeches = {}
    leader_finished = False

    def register(reply_id, key):
        if reply_id not in speeches:
            speeches[reply_id] = {
                'id': reply_id, 'speaker': key, 'name': MEMBERS[key][0],
                'content': '', 'status': 'streaming',
            }
            response.speakers.append(speeches[reply_id])
        return speeches[reply_id]

    try:
        previous_summary = agent.state.summary
        message = UserMsg(name='user', content=payload.message, metadata=common.copy())
        route = await select_route(payload)
        # ② 以 AgentScope 的 ReplyStart 为准，同一个发言 ID 随后接收正文和结束状态。
        async with aclosing(group_events(agent, message, route)) as events:
            async for event in events:
                if isinstance(event, ReplyStartEvent):
                    if event.reply_id not in names:
                        key = names[event.reply_id] = member_key(event.name, agent.name)
                        speech = register(event.reply_id, key)
                        yield encode_sse('member_start', {
                            **common, 'id': speech['id'], 'speaker': speech['speaker'], 'name': speech['name'],
                        })
                elif isinstance(event, TextBlockDeltaEvent) and event.delta:
                    speech = register(event.reply_id, names[event.reply_id])
                    speech['content'] += event.delta
                    yield encode_sse('member_delta', {
                        **common, 'id': speech['id'], 'speaker': speech['speaker'],
                        'name': speech['name'], 'delta': event.delta,
                    })
                elif isinstance(event, ReplyEndEvent):
                    key = names.get(event.reply_id, 'leader')
                    complete = event.finished_reason == ReplyFinishedReason.COMPLETED
                    if key == 'leader':
                        leader_finished = complete
                    if event.reply_id in speeches or not complete:
                        speech = register(event.reply_id, key)
                        speech['status'] = 'done' if complete else 'error'
                        # ③ 完成却未公开发言的成员只撤掉前端提示，不留一条空历史。
                        if complete and not speech['content'].strip():
                            speech['content'] = ''
                            response.speakers.remove(speech)
                            speeches.pop(event.reply_id)
                        yield encode_sse('member', {**common, 'speech': speech})
                elif isinstance(event, str):
                    # ④ 若框架已发出该成员的失败状态，跳过并行任务重复上报的异常。
                    speech = next((item for item in reversed(response.speakers)
                                   if item['speaker'] == event), None)
                    if speech and speech['status'] == 'error':
                        continue
                    speech = speech or register(f'{turn.reply_id}-{event}', event)
                    speech['status'] = 'error'
                    yield encode_sse('member', {**common, 'speech': speech})

        # ⑤ 处理停在外部执行或异常退出的成员，结束后不残留思考提示。
        for speech in response.speakers:
            if speech['status'] == 'streaming':
                speech['status'] = 'error'
                yield encode_sse('member', {**common, 'speech': speech})

        answer = group_text(response.speakers)
        if not any(speech['content'] and speech['status'] == 'done' for speech in response.speakers):
            raise ValueError('群聊没有完成的回复')
        if route in ('auto', 'leader') and not leader_finished:
            raise ValueError('主 Agent 未完成回复')
        if route in ('report', 'parallel') and (
            not all(any(speech['speaker'] == key and speech['status'] == 'done'
                        for speech in response.speakers) for key in ('research', 'analysis'))
            or (route == 'report' and not any(speech['speaker'] == 'writer' and speech['status'] == 'done'
                                               for speech in response.speakers))
        ):
            yield encode_sse('group_notice', {**common, 'message': '有成员未完成，已保留可用结果。'})
        if not leader_finished:
            # ⑥ 点名与固定流程保留可见发言，下一轮能继续追问，同时保持主 Agent 的状态归属。
            agent.state.context.extend([message, AssistantMsg(name=agent.name, content=answer)])
        async with aclosing(finish_reply(agent, response, common, payload.message, answer, previous_summary)) as events:
            async for event in events:
                yield event
    except asyncio.CancelledError:
        raise
    except Exception as error:
        logger.warning('群聊未完成，异常类型=%s', type(error).__name__)
        try:
            await response.abort('failed')
        except Exception as save_error:
            logger.error('记录群聊失败状态时发生异常，异常类型=%s', type(save_error).__name__)
        yield encode_sse('error', {**common, 'code': 'GROUP_ERROR', 'message': '群聊本轮未完成，可重新尝试。'})


async def stream_chat(payload, agent, response: ChatResponse):
    common = {'thread_id': str(payload.thread_id), 'turn_id': str(payload.turn_id)}
    turn = response.turn
    if turn.replay is not None:
        # ① 上次已提交但浏览器没收到 done 时，重放原答案，不再调用模型。
        common['reply_id'] = str(turn.reply_id)
        yield encode_sse('start', common)
        yield encode_sse('delta', {**common, 'delta': turn.replay, 'block_id': str(turn.reply_id)})
        yield encode_sse('done', {**common, 'finished_reason': 'completed',
                                  **({'sources': turn.sources} if turn.sources else {})})
        return

    reason = None
    try:
        previous_summary = agent.state.summary
        message = UserMsg(name='user', content=payload.message, metadata=common.copy())
        # ② 只转发公开的文本增量。收到结束事件后继续消费，等待框架完成状态更新。
        async with aclosing(agent.reply_stream(message)) as events:
            async for event in events:
                if isinstance(event, ReplyStartEvent):
                    common['reply_id'] = event.reply_id
                    yield encode_sse('start', common)
                elif isinstance(event, TextBlockDeltaEvent) and event.delta:
                    response.parts.append(event.delta)
                    yield encode_sse('delta', {**common, 'block_id': event.block_id, 'delta': event.delta})
                elif isinstance(event, ReplyEndEvent):
                    reason = event.finished_reason
                    common['reply_id'] = event.reply_id

        if reason == ReplyFinishedReason.COMPLETED:
            async with aclosing(finish_reply(
                agent, response, common, payload.message, ''.join(response.parts), previous_summary,
            )) as events:
                async for event in events:
                    yield event
            return
        await response.abort('interrupted' if reason == ReplyFinishedReason.INTERRUPTED else 'failed')
        explanations = {'length': '回复达到长度上限，请缩短问题后重试',
                        'interrupted': '回复已中断', 'exceed_max_iters': '达到最大执行轮数'}
        yield encode_sse('error', {**common, 'code': 'AGENT_ERROR' if reason else 'STREAM_INCOMPLETE',
                                   'message': explanations.get(reason, '智能体回复未正常结束，请重试')})
    except asyncio.CancelledError:
        # ⑤ 传播取消，让 AgentScope 停止生成。ChatResponse 负责记录中断状态。
        raise
    except Exception as exc:
        logger.warning('对话未完成，异常类型=%s', type(exc).__name__)
        try:
            await response.abort('failed')
        except Exception as save_error:
            logger.error('记录失败状态时发生异常：%s', type(save_error).__name__)
        yield encode_sse('error', {**common, 'code': 'AGENT_ERROR', 'message': '生成或保存回复失败，请重试'})
