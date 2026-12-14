"""增加独立的群聊会话类型，并保留已保存会话的普通聊天入口。"""

from alembic import op
import sqlalchemy as sa

revision = '003_chat_group'
down_revision = '002_table_comments'


def upgrade():
    # ① 旧会话使用普通聊天模式，群发言复用聊天消息的 JSONB 内容。
    op.add_column('chat_thread', sa.Column(
        'mode', sa.String(12), nullable=False, server_default='single',
        comment='会话类型：single 为普通聊天，group 为多智能体群聊。',
    ))
    op.create_table_comment(
        'chat_message', '聊天消息表：保存用户提问、普通回复或按顺序记录的群成员发言。',
    )


def downgrade():
    op.drop_column('chat_thread', 'mode')
    op.create_table_comment(
        'chat_message', '聊天消息表：按会话和轮次记录用户提问、智能体回复、消息顺序及生成状态。',
    )
