"""按 thread_id 恢复单个 Agent 的工作记忆。"""

from agentscope.state import AgentState


async def restore_state(repo, cache, turn) -> AgentState:
    # ① 新会话从独立状态开始，保持前端 thread_id 与框架 session_id 一致。
    session_id = str(turn.thread_id)
    if not turn.version:
        return AgentState(session_id=session_id)

    # ② 校验缓存的版本和会话归属，损坏的缓存只会触发回源。
    cached = await cache.read(turn.thread_id, turn.version)
    if cached is not None:
        try:
            state = AgentState.model_validate(cached)
            if state.session_id == session_id:
                return state
        except ValueError:
            pass

    # ③ 已有会话缺少有效快照时明确失败，不能用空上下文覆盖已保存的历史。
    data = await repo.snapshot(turn)
    state = AgentState.model_validate(data)
    if state.session_id != session_id:
        raise ValueError('会话状态不匹配')
    await cache.write(turn.thread_id, turn.version, data)
    return state
