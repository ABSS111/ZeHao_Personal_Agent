"""估算可恢复的上下文，用 AgentScope 主动压缩本轮新增的长回复。"""

import asyncio
import logging
from math import ceil

from agentscope.agent import Agent
from agentscope.message import SystemMsg, UserMsg
from pydantic import BaseModel

from backend.app.system_prompt import SystemPrompts

logger = logging.getLogger(__name__)


class ContextUsage(BaseModel):
    used_tokens: int
    total_tokens: int
    trigger_tokens: int
    has_summary: bool
    estimated: bool = True


async def measure_context(agent: Agent) -> ContextUsage:
    # ① 只统计下轮可复用的内容。临时召回的偏好不写入快照，历史原文也不重复计入。
    messages = [SystemMsg(name='system', content=SystemPrompts.chat_agent_prompt)]
    if agent.state.summary:
        messages.append(UserMsg(name='user', content=agent.state.summary))
    messages.extend(agent.state.context)
    total = agent.model.context_size
    return ContextUsage(
        used_tokens=await agent.model.count_tokens(messages, tools=[]),
        total_tokens=total,
        trigger_tokens=ceil(total * agent.context_config.trigger_ratio),
        has_summary=bool(agent.state.summary),
    )


async def compact_context(agent: Agent, before: ContextUsage) -> ContextUsage:
    # ② 框架在推理前检查输入，这里补上回复结束后刚越过阈值的情况。
    if before.used_tokens < before.trigger_tokens or not agent.state.context:
        return before
    original = agent.state
    try:
        # ③ 在副本上生成摘要，限定等待时间。只有确实缩短上下文才提交新快照。
        agent.state = original.model_copy(deep=True)
        async with asyncio.timeout(45):
            await agent.compress_context()
        after = await measure_context(agent)
        if after.has_summary and after.used_tokens < before.used_tokens:
            return after
    except asyncio.CancelledError:
        agent.state = original
        raise
    except Exception as error:
        logger.warning('本轮压缩失败，保留完整会话，异常类型=%s', type(error).__name__)
    # ④ 摘要失败或未缩短时仍允许保存已生成的完整回复。
    agent.state = original
    return before
