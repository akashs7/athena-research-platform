from alembic import context
from data_platform.storage.db import engine
from data_platform.storage.models import Base

with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
