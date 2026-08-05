import os
import sys

from alembic import context
from sqlalchemy import engine_from_config, pool

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), os.pardir))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from app.core.config import get_settings
from app.core.database import Base
import app.models  # noqa: F401


config = context.config
settings = get_settings()
config.set_main_option("sqlalchemy.url", settings.DATABASE_URL)
target_metadata = Base.metadata


# `langchain_pg_collection` and `langchain_pg_embedding` are created and
# managed by langchain_postgres at runtime, not by SQLAlchemy models. They
# show up in the live database but are absent from `Base.metadata`, so
# `alembic revision --autogenerate` would emit `op.drop_table(...)` for
# them on every run — and the CI drift-check would refuse to merge any PR.
# Excluding them from BOTH autogenerate diffs and migration comparisons
# is the correct fix; the dedicated migration that ALTERs them does its
# own `CREATE TABLE IF NOT EXISTS` bootstrap.
_LANGCHAIN_VECTOR_TABLES = {
    "langchain_pg_collection",
    "langchain_pg_embedding",
}


def _exclude_langchain_vector_tables(object, name, type_, reflected, compare_to):
    if type_ == "table" and name in _LANGCHAIN_VECTOR_TABLES:
        return False
    return True


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        include_object=_exclude_langchain_vector_tables,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            include_object=_exclude_langchain_vector_tables,
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
