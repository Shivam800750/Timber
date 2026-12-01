from datetime import timezone

from sqlalchemy import DateTime, create_engine
from sqlalchemy.types import TypeDecorator
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings

def _url(url: str) -> str:
    """Hosts hand out postgres:// or postgresql:// URLs; SQLAlchemy needs to be told to use psycopg 3."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix):]
    return url


if settings.database_url.startswith("sqlite"):
    engine = create_engine(settings.database_url, connect_args={"check_same_thread": False})
else:
    # pre_ping: a serverless database (Neon) sleeps when idle and drops connections, so each borrowed connection
    # is checked first and replaced if it went stale, instead of failing the customer's request.
    engine = create_engine(_url(settings.database_url), pool_pre_ping=True, pool_recycle=280, pool_size=5,
                           max_overflow=5)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class UTCDateTime(TypeDecorator):
    """A timestamp that always comes back marked as UTC.

    SQLite stores times without a timezone and returns them "naive". Sent to a browser like that, JavaScript reads
    them as local time, so in India every time shown was 5 hours 30 minutes out. Marking them UTC on the way in
    and out fixes it everywhere at once, and is a no-op on PostgreSQL, which keeps the zone itself."""
    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value

    def process_result_value(self, value, dialect):
        return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value
