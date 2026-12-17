"""工作台会话管理与 SSE 接口。"""

import logging
from uuid import UUID

import anyio
from agentscope.state import AgentState
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse

from backend.app.api.Agent.ChatAgent import ChatAgent
from backend.app.api.Agent.GroupAgent import list_members
from backend.app.api.Agent.ResearchAgent import ResearchUnavailable, build_research_agent
from backend.app.api.Agent.ResearchTools import ResearchSources
from backend.app.memory.short_term.context import ContextUsage, measure_context
from backend.app.system_prompt import SystemPrompts

from .repository import TurnConflict
from .schemas import ChatRequest
from .service import ChatResponse

logger = logging.getLogger(__name__)
router = APIRouter(tags=['Chat'])


@router.post('/chat', summary='发送消息并流式接收智能体回复', response_class=StreamingResponse, responses={
    200: {
        'description': 'SSE 流式回复。群聊成员通过 member_start、member_delta、member 返回状态与正文。',
        'content': {'text/event-stream': {}},
    },
    409: {'description': '会话忙或轮次冲突'}, 503: {'description': '智能体或记忆服务初始化失败'},
})
async def chat(payload: ChatRequest, request: Request):
    """按会话加载上下文和相关长期记忆，通过 SSE 分段返回回复。

    收到 done 表示本轮回复和上下文已保存，有公开网页来源时通过 sources 返回。
    使用相同的 turn_id 重试已完成的轮次时，重放原回复及其来源。
    """
    manager = request.app.state.memory
    # ① 单进程内检查和占用之间没有 await，其他会话可以并行生成。
    if payload.thread_id in manager.busy:
        raise HTTPException(409, '这段对话正在生成回复，请稍后重试')
    manager.busy.add(payload.thread_id)
    turn = None
    handed_off = False
    try:
        # ② 在发送响应头之前完成加载与初始化，故障可以正常返回 HTTP 状态码。
        turn = await manager.chat.begin(payload)
        agent = None
        sources = None
        if turn.replay is None:
            state, memories = await manager.load(turn, payload.message)
            if payload.mode == 'group':
                agent = await ChatAgent().init_agent(
                    state, memories, name='group_leader', group=True,
                    system_prompt=SystemPrompts.chat_agent_prompt + (
                        '\n你是群聊主 Agent。一般问题可直接回答。'
                        '需要搜索公开资料、核实最新信息或读取指定网页时，委派给资料检索成员。'
                        '委派阅读网页时，保留用户给出的完整链接和任务范围。'
                        '需要多个成员时先使用工具委派，再根据他们的结果发言。'
                        '同一轮中独立任务尽量在同一批发出。'
                    ),
                )
            elif payload.web_search:
                # ③ 本轮工具与 SSE 共用来源收集器，采集记录不会串到其他会话。
                sources = ResearchSources()
                agent = await build_research_agent(state, memories, sources=sources)
            else:
                agent = await ChatAgent().init_agent(state, memories)
        response = ChatResponse(manager, turn, payload, agent, sources=sources)
        handed_off = True
        return response
    except TurnConflict as error:
        raise HTTPException(409, str(error)) from None
    except ResearchUnavailable as error:
        raise HTTPException(503, str(error)) from None
    except Exception as error:
        logger.error('初始化会话失败，异常类型=%s', type(error).__name__)
        raise HTTPException(503, '智能体或记忆服务初始化失败，请检查服务端配置') from None
    finally:
        # ④ 成功时由流式响应收尾，初始化失败或取消时在此释放占用。
        if not handed_off:
            try:
                if turn and turn.replay is None:
                    with anyio.CancelScope(shield=True):
                        await manager.chat.finish(turn, 'failed', '')
            finally:
                manager.busy.discard(payload.thread_id)


@router.get('/chat/agents', summary='查看群聊可用的智能体成员')
async def agents():
    """返回成员标识、显示名和职责，供输入框点名及群成员列表使用。"""
    return list_members()


@router.get('/chat/context', summary='查看会话上下文用量和自动压缩阈值')
async def context_usage(thread_id: UUID, request: Request) -> ContextUsage:
    """按最近成功保存的快照估算 Token 数。新会话仅统计系统提示，不调用模型生成回复。"""
    snapshot = await request.app.state.memory.chat.current_snapshot(thread_id)
    try:
        # ① 校验会话归属，响应仅包含用量指标，禁止返回摘要、消息正文和推理信息。
        state = (AgentState.model_validate(snapshot) if snapshot is not None
                 else AgentState(session_id=str(thread_id)))
        if state.session_id != str(thread_id):
            raise ValueError('会话状态不匹配')
        return await measure_context(await ChatAgent().init_agent(state))
    except Exception as error:
        logger.warning('上下文统计失败，异常类型=%s', type(error).__name__)
        raise HTTPException(503, '暂时无法获取上下文用量') from None


@router.get('/chat/threads', summary='获取历史会话列表')
async def threads(request: Request):
    """按最近更新时间倒序返回会话 ID、标题和更新时间，供侧边栏展示。"""
    # ① 只获取会话目录，选中会话后再加载消息正文。
    return await request.app.state.memory.chat.threads()


@router.get('/chat/threads/{thread_id}/messages', summary='查看指定会话的历史消息')
async def messages(thread_id: UUID, request: Request):
    """按对话顺序返回每条消息的角色、正文、轮次和状态，供页面恢复聊天记录。"""
    # ① 只返回当前用户可见的消息，避免把智能体内部状态传给前端。
    return await request.app.state.memory.chat.messages(thread_id)


@router.delete(
    '/chat/threads/{thread_id}', summary='删除会话及其聊天记录', status_code=204,
    responses={
        204: {'description': '会话、消息、快照和关联提取任务已删除，无响应体'},
        404: {'description': '会话不存在或不属于当前工作空间'},
        409: {'description': '会话正在生成回复、压缩上下文或执行删除'},
        503: {'description': '数据库暂时不可用，请稍后重试'},
    },
)
async def delete_thread(thread_id: UUID, request: Request):
    """按会话 ID 删除整段对话和上下文摘要，保留已提取的长期记忆及其他会话。"""
    manager = request.app.state.memory
    # ① 删除期间独占该会话，避免生成中的回复重新写入已删除的会话。
    if thread_id in manager.busy:
        raise HTTPException(409, '会话正在处理中，请稍后重试')
    manager.busy.add(thread_id)
    try:
        # ② 数据库未提交时保留缓存，错误响应不包含数据库连接或 SQL 细节。
        try:
            deleted = await manager.chat.delete(thread_id)
        except Exception as error:
            logger.error('会话删除失败，异常类型=%s', type(error).__name__)
            raise HTTPException(503, '暂时无法删除会话，请稍后重试') from None
        if not deleted:
            raise HTTPException(404, '会话不存在或已删除')

        # ③ 仅清理已删除会话的缓存，避免客户端断开时跳过清理。
        with anyio.CancelScope(shield=True):
            await manager.cache.remove(thread_id)
    finally:
        # ④ 即使删除失败也释放占用，允许后续重试。
        manager.busy.discard(thread_id)
