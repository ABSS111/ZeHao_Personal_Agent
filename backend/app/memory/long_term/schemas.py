"""校验自动提取的候选记忆。"""

import re
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

Scope = Literal['global', 'project', 'agent']
Kind = Literal['profile', 'preference', 'project', 'decision', 'experience']
SENSITIVE = re.compile(
    r'密码|密钥|验证码|口令|令牌|api[ _-]?key|passw(?:or)?d|access[ _-]?token|'
    r'\bBearer\s+|\bsk-[\w-]{10,}|-----BEGIN .*PRIVATE KEY|://[^/\s]+:[^/\s]+@', re.I)


class Candidate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra='forbid')
    scope: Scope = 'project'
    memory_type: Kind = 'preference'
    memory_key: str = Field(pattern=r'^[a-z0-9][a-z0-9_.-]{0,99}$')
    operation: Literal['save', 'forget'] = 'save'
    content: str = Field(min_length=1, max_length=600)
    importance: int = Field(3, ge=1, le=5)
    expires_at: AwareDatetime | None = None

    @field_validator('content')
    @classmethod
    def reject_credentials(cls, value):
        # ① 明显的凭据不进入长期画像、检索索引或后续跨会话提示。
        if SENSITIVE.search(value):
            raise ValueError('请勿保存密码或密钥')
        return value


class Extraction(BaseModel):
    memories: list[Candidate] = Field(max_length=5)
