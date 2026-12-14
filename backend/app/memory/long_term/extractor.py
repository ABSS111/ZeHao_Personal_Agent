"""由同一 DeepSeek 服务异步提取用户陈述，结果先校验后落库。"""

import json
import logging
import re
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import func, select, update
from sqlalchemy.orm import aliased

from backend.Setting import get_agent_settings
from backend.app.api.Chat.models import ChatMessage
from backend.app.system_prompt.memory_extract import EXTRACT_PROMPT

from .models import ExtractTask
from .schemas import Extraction, SENSITIVE

logger = logging.getLogger(__name__)
FORGET = re.compile(r'^(?:请|帮我|请帮我)?(?:忘记|忘掉|删除记忆|清除记忆|别再记住|forget\b)', re.I)


def eligible(message: str) -> bool:
    # ① 跳过凭据、过长粘贴和明确不留存的临时内容。
    return (2 <= len(message.strip()) <= 4000 and not SENSITIVE.search(message)
            and not re.search(r'不要记住|不要保存|不必记住|别保存|仅本次|仅限本次', message))


async def extract(message, known, recent):
    settings = get_agent_settings()
    # ① 上文仅用于消解指代，不把助手推测或历史原文当成本轮新事实。
    payload = {'model': settings.deepseek_model, 'stream': False,
               'response_format': {'type': 'json_object'}, 'max_tokens': 2048,
               'messages': [{'role': 'system', 'content': EXTRACT_PROMPT},
                            {'role': 'user', 'content': json.dumps({'known': known, 'recent': recent, 'user': message},
                                                                  ensure_ascii=False)}]}
    async with httpx.AsyncClient(timeout=35) as client:
        response = await client.post(str(settings.deepseek_base_url).rstrip('/') + '/chat/completions',
                                     headers={'Authorization': 'Bearer ' + settings.deepseek_api_key.get_secret_value()},
                                     json=payload)
        response.raise_for_status()
        return Extraction.model_validate_json(response.json()['choices'][0]['message']['content']).memories


class Extractor:
    def __init__(self, repo):
        self.repo = repo
        self.source_ids = repo.source_ids

    async def recent_context(self, source):
        # ① 仅参考同一会话已完成轮次的用户原话，避免失败或取消的轮次影响偏好。
        reply = aliased(ChatMessage)
        stmt = select(ChatMessage.content).join(reply, (
            (reply.thread_id == ChatMessage.thread_id) & (reply.turn_id == ChatMessage.turn_id)
        )).where(ChatMessage.thread_id == source.thread_id, ChatMessage.sequence < source.sequence,
                 ChatMessage.role == 'user', reply.role == 'assistant', reply.status == 'completed'
                 ).order_by(ChatMessage.sequence.desc()).limit(3)
        async with self.repo.factory() as session:
            rows = (await session.scalars(stmt)).all()
        return [row['text'][:600] for row in reversed(rows) if eligible(row['text'])]

    async def recover(self):
        async with self.repo.factory.begin() as session:
            await session.execute(update(ExtractTask).where(
                ExtractTask.message_id.in_(self.source_ids), ExtractTask.status == 'running'
            ).values(status='pending'))

    async def process_one(self):
        # ① 锁定并认领一个任务，提交后再等待模型，避免占用数据库连接。
        async with self.repo.factory.begin() as session:
            task = await session.scalar(select(ExtractTask).where(
                ExtractTask.message_id.in_(self.source_ids), ExtractTask.status == 'pending',
                ExtractTask.next_run <= func.now()).order_by(ExtractTask.next_run)
                .limit(1).with_for_update(skip_locked=True))
            if task is None:
                return False
            source = await session.get(ChatMessage, task.message_id)
            message = source.content['text'].strip()
            if not eligible(message):
                task.status = 'cancelled'
                return True
            task.status = 'running'
            task.attempts += 1
            message_id = task.message_id

        try:
            records = (await self.repo.list(limit=40))['items']
            known = [{field: row[field] for field in ('scope', 'memory_key', 'content')} for row in records]
            candidates = await extract(message, known, await self.recent_context(source))
            # ② 写回前再次确认任务仍有效，删除会话后丢弃迟到结果。
            async with self.repo.factory.begin() as session:
                task = await session.get(ExtractTask, message_id, with_for_update=True)
                if not task or task.status != 'running':
                    return True
                for item in candidates:
                    forget = item.operation == 'forget'
                    if forget and not (FORGET.match(message) and any(
                        row['memory_key'] == item.memory_key and row['scope'] == item.scope for row in known
                    )):
                        continue
                    await self.repo.save(session, item, source)
                task.status = 'completed'
        except Exception as exc:
            # ③ 单个异常有界重试，日志不记录用户消息、模型正文或凭据。
            logger.warning('长期记忆提取失败：%s', type(exc).__name__)
            async with self.repo.factory.begin() as session:
                task = await session.get(ExtractTask, message_id, with_for_update=True)
                if task and task.status == 'running':
                    task.status = 'failed' if task.attempts >= 3 else 'pending'
                    task.next_run = datetime.now(timezone.utc) + timedelta(seconds=5 ** task.attempts)
        return True
