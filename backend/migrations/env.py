from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.config import settings
from app.db import Base
from app import models  # noqa: F401  (imported so Base.metadata knows every table)

config = context.config
config.set_main_option("sqlalchemy.url", settings.database_url)
# Skipped when the app runs migrations at startup, so uvicorn's own log setup is left alone.
if config.config_file_name and not config.attributes.get("skip_logging_config"):
    fileConfig(config.config_file_name)
target_metadata = Base.metadata


def render_item(type_, obj, autogen_context):
    """Write app.db.UTCDateTime into migration files as a plain timezone-aware DateTime. The decorator only changes
    how Python reads values back; the column in the database is identical, and migrations must not import app code."""
    from app.db import UTCDateTime
    if type_ == "type" and isinstance(obj, UTCDateTime):
        return "sa.DateTime(timezone=True)"
    return False


def run_migrations_offline():
    context.configure(url=settings.database_url, target_metadata=target_metadata, literal_binds=True,
                      render_as_batch=True, render_item=render_item)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    engine = engine_from_config(config.get_section(config.config_ini_section), prefix="sqlalchemy.",
                                poolclass=pool.NullPool)
    with engine.connect() as connection:
        # render_as_batch rebuilds the table for ALTERs that SQLite cannot do in place, so the same
        # migration script works on both SQLite and PostgreSQL.
        context.configure(connection=connection, target_metadata=target_metadata, render_as_batch=True,
                          render_item=render_item)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
