"""后端入口，支持 IDE 右键运行和 Uvicorn 模块启动。"""

import sys
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI

# ① 直接运行脚本时，显式加入项目根目录，避免依赖 IDE 的工作目录设置。
if __name__ == '__main__' and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.Setting import get_memory_settings
from backend.app.api.Chat.router import router as chat_router
from backend.app.api.Memory.router import router as memory_router
from backend.app.core.database import dispose_engine, get_async_engine, get_async_session_factory
from backend.app.core.migrations import migrate
from backend.app.memory.manager import MemoryManager


@asynccontextmanager
async def lifespan(app: FastAPI):
    # ② 先升级数据表再接收请求；恢复被中断的轮次和待处理的记忆任务。
    manager = MemoryManager(get_async_session_factory(), get_memory_settings())
    try:
        await migrate(get_async_engine())
        await manager.start()
        app.state.memory = manager
        yield
    finally:
        # ③ 等后台任务退出后再关闭连接池，避免任务继续访问已经释放的资源。
        try:
            await manager.close()
        finally:
            await dispose_engine()


app = FastAPI(lifespan=lifespan)
app.include_router(chat_router)
app.include_router(memory_router)

if __name__ == '__main__':
    uvicorn.run(app, host='127.0.0.1', port=8000, reload=False)
