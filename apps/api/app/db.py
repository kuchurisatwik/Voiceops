"""Database engine and session management.

Tenant Row-Level Security (RLS) backstop: the current tenant is held in a
context variable and pushed into the PostgreSQL session GUC ``app.current_org``
on every transaction. RLS policies on tenant tables filter on this GUC, so a
query that forgets its ``organization_id`` filter fails **closed** (returns no
rows) instead of leaking across tenants. On non-Postgres backends (SQLite in
tests) this is a no-op and the application-layer filter remains the control.
"""
from collections.abc import Generator

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings

# Key under which the active tenant is stored on Session.info. Using Session.info
# (attached to the shared Session object) rather than a contextvar is deliberate:
# FastAPI runs sync dependencies and endpoints in separate threadpool threads, so
# a contextvar set in a dependency would NOT be visible to the endpoint's later
# transactions (e.g. a post-commit refresh). Session.info travels with the session.
_ORG_KEY = "current_org"


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


@event.listens_for(Session, "after_begin")
def _apply_tenant_guc(session, transaction, connection) -> None:
    """Set the tenant GUC at the start of EVERY transaction (Postgres only), so
    even post-commit reads within a request remain correctly tenant-scoped."""
    if connection.dialect.name != "postgresql":
        return
    org = session.info.get(_ORG_KEY) or ""
    connection.execute(
        text("SELECT set_config('app.current_org', :org, true)"),
        {"org": org},
    )


def set_tenant_context(db: Session, organization_id: str) -> None:
    """Bind the tenant for this session and the already-open transaction."""
    db.info[_ORG_KEY] = organization_id
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        db.execute(
            text("SELECT set_config('app.current_org', :org, true)"),
            {"org": organization_id},
        )


def _make_engine():
    settings = get_settings()
    url = settings.database_url
    # SQLite (used in tests) needs a special connect arg for multithreaded access.
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, pool_pre_ping=True, connect_args=connect_args)


engine = _make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency that yields a database session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()  # session.info is discarded with the session
