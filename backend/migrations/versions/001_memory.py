"""首版聊天和记忆数据结构，固定字段定义以支持后续增量升级。"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = '001_memory'
down_revision = None


def timestamp(name):
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def upgrade():
    # ① 先建会话与消息，再建立记忆来源和异步提取任务的外键。
    op.create_table('chat_thread',
        sa.Column('id', sa.Uuid, primary_key=True),
        sa.Column('user_id', sa.Uuid, nullable=False, index=True),
        sa.Column('project_id', sa.Uuid, nullable=False),
        sa.Column('agent_id', sa.Uuid, nullable=False),
        sa.Column('title', sa.String(200), nullable=False),
        sa.Column('agent_state', JSONB),
        sa.Column('state_schema_version', sa.Integer, nullable=False),
        sa.Column('version', sa.Integer, nullable=False),
        timestamp('created_at'), timestamp('updated_at'))
    op.create_table('chat_message',
        sa.Column('id', sa.Uuid, primary_key=True),
        sa.Column('thread_id', sa.Uuid, sa.ForeignKey('chat_thread.id', ondelete='CASCADE'), nullable=False),
        sa.Column('turn_id', sa.Uuid, nullable=False),
        sa.Column('sequence', sa.Integer, nullable=False),
        sa.Column('role', sa.String(16), nullable=False),
        sa.Column('content', JSONB, nullable=False),
        sa.Column('status', sa.String(20), nullable=False), timestamp('created_at'),
        sa.UniqueConstraint('thread_id', 'turn_id', 'role'), sa.UniqueConstraint('thread_id', 'sequence'))
    op.create_table('agent_memory',
        sa.Column('id', sa.Uuid, primary_key=True),
        sa.Column('user_id', sa.Uuid, nullable=False, index=True),
        sa.Column('scope_id', sa.String(48), nullable=False),
        sa.Column('memory_type', sa.String(16), nullable=False),
        sa.Column('memory_key', sa.String(100), nullable=False),
        sa.Column('content', sa.String, nullable=False),
        sa.Column('importance', sa.Integer, nullable=False),
        sa.Column('source_message_id', sa.Uuid, sa.ForeignKey('chat_message.id', ondelete='SET NULL')),
        sa.Column('status', sa.String(16), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True)),
        sa.Column('indexed', sa.Boolean, nullable=False), timestamp('created_at'), timestamp('updated_at'))
    op.create_index('uq_memory_active', 'agent_memory', ['user_id', 'scope_id', 'memory_key'],
                    unique=True, postgresql_where=sa.text("status = 'active'"))
    op.create_table('memory_extract_task',
        sa.Column('message_id', sa.Uuid, sa.ForeignKey('chat_message.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('status', sa.String(16), nullable=False),
        sa.Column('attempts', sa.Integer, nullable=False), timestamp('next_run'))
    op.create_table('memory_preference',
        sa.Column('user_id', sa.Uuid, primary_key=True), sa.Column('auto_extract', sa.Boolean, nullable=False))


def downgrade():
    # ② 按依赖逆序回滚，先解除消息的引用。
    for name in ('memory_preference', 'memory_extract_task', 'agent_memory', 'chat_message', 'chat_thread'):
        op.drop_table(name)
