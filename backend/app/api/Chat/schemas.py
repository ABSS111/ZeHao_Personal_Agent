from uuid import UUID, uuid4
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class ChatRequest(BaseModel):
    """会话内用同一个 turn_id 重试，兼容只发送问题和会话 ID 的旧客户端。"""

    thread_id: UUID = Field(description="会话 ID")
    turn_id: UUID = Field(default_factory=uuid4, description="对话轮次 ID")
    message: str = Field(min_length=1, description="用户消息")
    mode: Literal['single', 'group'] = Field(default='single', description="会话类型")
    web_search: bool = Field(default=False, description="本轮单聊启用网页搜索与正文提取")
    target: Literal['leader', 'research', 'analysis', 'writer'] | None = Field(
        default=None, description="群聊中点名的成员")
    workflow: Literal['auto', 'parallel', 'report'] = Field(
        default='auto', description="群聊协作方式")

    @model_validator(mode='after')
    def validate_group_options(self):
        if self.mode == 'single' and (self.target or self.workflow != 'auto'):
            raise ValueError('点名和协作流程仅适用于群聊')
        if self.mode == 'group' and self.web_search:
            raise ValueError('联网开关仅适用于单聊，群聊可使用资料检索成员')
        return self

    @field_validator("message")
    @classmethod
    def validate_message(cls, value: str) -> str:
        # ① 在调用模型前拒绝纯空白消息，保留正常消息原有的换行和缩进。
        if not value.strip():
            raise ValueError("用户消息不能为空或仅包含空白字符")
        return value
