from agentscope.agent import Agent, ContextConfig, ReActConfig
from agentscope.state import AgentState
from agentscope.credential import DeepSeekCredential
from agentscope.model import DeepSeekChatModel

from backend.Setting import get_agent_settings, get_memory_settings
from backend.app.memory.long_term.retriever import MemoryMiddleware
from backend.app.system_prompt import SystemPrompts


class ChatAgent:
    async def init_agent(self, state: AgentState | None = None, memories=(), *,
                         name=None, system_prompt=None, toolkit=None, group=False) -> Agent:
        # ① 统一从配置包读取，环境变量优先于 backend/.env。
        settings = get_agent_settings()
        memory = get_memory_settings()
        return Agent(
            name=name or settings.agent_name,
            system_prompt=system_prompt or SystemPrompts.chat_agent_prompt,
            toolkit=toolkit,
            # ② 复用官方状态与压缩策略，摘要随会话持久化，长期偏好只在本次注入。
            state=state,
            middlewares=[MemoryMiddleware(memories)] if memories else [],
            context_config=ContextConfig(
                trigger_ratio=memory.memory_compress_ratio,
                reserve_ratio=0.1,
                context_buffer_ratio=0.2,
                # 摘要生成失败时禁止框架直接截断旧消息。
                compression_fallback_to_truncation=False,
            ),
            model=DeepSeekChatModel(
                DeepSeekCredential(
                    # ③ 只在传入模型凭据时取出明文密钥。
                    api_key=settings.deepseek_api_key.get_secret_value(),
                    base_url=str(settings.deepseek_base_url),
                ),
                model=settings.deepseek_model,
                context_size=memory.memory_context_size,
                stream=True,
            ),
            # ④ 客户端断开时继续向外传播取消信号，避免中断后继续生成回复。
            react_config=ReActConfig(
                interruption_raise_cancelled_error=True, **({'max_iters': 6} if group else {}),
            ),
        )
