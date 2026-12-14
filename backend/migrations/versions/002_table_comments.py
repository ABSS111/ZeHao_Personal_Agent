"""为会话、记忆及迁移管理表补充中文表注释。"""

from alembic import op

revision = '002_table_comments'
down_revision = '001_memory'

# ① 固定本次迁移的注释内容，避免后续模型变动影响历史版本的重建。
TABLE_COMMENTS = {
    'chat_thread': '会话表：保存会话归属、标题及最近一次成功回复后的 AgentScope 上下文快照。',
    'chat_message': '聊天消息表：按会话和轮次记录用户提问、智能体回复、消息顺序及生成状态。',
    'agent_memory': '长期记忆表：保存从对话中提取的用户偏好、项目约定等信息及其适用范围和有效状态。',
    'memory_extract_task': '长期记忆提取任务表：记录来源消息、处理状态、尝试次数及下次执行时间。',
    'memory_preference': '旧版记忆偏好表：曾用于保存用户的自动提取开关，当前自动记忆流程不再读取此表。',
    'agent_alembic_version': '数据库迁移版本表：由 Alembic 维护，记录当前已应用的数据库结构版本。',
}


def upgrade():
    # ② 在当前数据库模式下写入表注释，无需重建表或改动业务数据。
    for table_name, comment in TABLE_COMMENTS.items():
        op.create_table_comment(table_name, comment)


def downgrade():
    # ③ 回退到首版时仅移除本次添加的表注释。
    for table_name, comment in TABLE_COMMENTS.items():
        op.drop_table_comment(table_name, existing_comment=comment)
