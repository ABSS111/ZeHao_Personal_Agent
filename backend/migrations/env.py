from alembic import context

from backend.app.api.Chat import models as chat_models
from backend.app.core.database import Base
from backend.app.memory.long_term import models as memory_models

# ① 使用项目独立版本表，不占用其他应用的 alembic_version。
context.configure(connection=context.config.attributes['connection'],
                  target_metadata=Base.metadata, version_table='agent_alembic_version')
with context.begin_transaction():
    context.run_migrations()
