"""记忆由聊天流程自动生成。工作台仅提供查看与遗忘。"""

from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request

from backend.app.memory.long_term.repository import as_dict
from backend.app.memory.long_term.retriever import recall

router = APIRouter(prefix='/memory', tags=['Memory'])


@router.get('', summary='分页查看长期记忆')
async def memories(request: Request, q: str = '', offset: int = Query(0, ge=0),
                   limit: int = Query(20, ge=1, le=100)):
    """按更新时间倒序列出有效记忆，可用 q 筛选正文。结果包含是否还有下一页和是否仍有提取任务。"""
    # ① 忽略关键词两端的空白，未输入关键词时分页列出全部有效记忆。
    return await request.app.state.memory.memories.list(q.strip(), offset, limit)


@router.get('/search', summary='按问题召回相关长期记忆')
async def search(request: Request, q: str = Query(min_length=1, max_length=4000)):
    """用问题 q 预览智能体可能参考的记忆，综合考虑固定偏好、关键词、向量相似度和重要性。"""
    # ① 复用对话时的召回逻辑，向量检索未启用时仍可按本地规则排序。
    manager = request.app.state.memory
    return [as_dict(row) for row in await recall(manager.memories, manager.vectors, q)]


@router.delete('/{memory_id}', summary='遗忘指定的长期记忆', status_code=204)
async def remove(memory_id: UUID, request: Request):
    """清空记忆正文并标记为已删除，使其退出后续召回。原始聊天记录仍保留。"""
    repo = request.app.state.memory.memories
    async with repo.factory.begin() as session:
        # ① 只允许遗忘当前身份下的有效记忆，避免修改其他用户或已过期的记录。
        row = await repo.get_for_change(session, memory_id)
        if not row:
            raise HTTPException(404, '记忆不存在或已过期')
        # ② 保留删除时间，防止迟到的提取任务恢复已遗忘的内容。
        repo.retire(row, 'deleted')
