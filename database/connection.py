import os
from dotenv import load_dotenv
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from database.tenant import get_current_user_id

load_dotenv()
DATABASE_URL = os.getenv("DATABASE_URL")
if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is not configured. Define it in .env.")

engine: Engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

@event.listens_for(Session, "after_begin")
def _set_postgresql_tenant_context(session, transaction, connection):
    """Set transaction-local identity; PostgreSQL RLS reads this value."""
    if connection.dialect.name == "postgresql":
        user_id = get_current_user_id()
        connection.execute(
            text("SELECT set_config('app.current_user_id', :user_id, true)"),
            {"user_id": str(user_id) if user_id else ""},
        )

@event.listens_for(Session, "before_flush")
def _populate_owner_id(session, flush_context, instances):
    """Populate ownership on inserts; never trust a client-supplied owner."""
    user_id = get_current_user_id()
    if user_id is None:
        return
    for obj in session.new:
        if hasattr(obj, "user_id"):
            existing = getattr(obj, "user_id", None)
            if existing is not None and existing != user_id:
                raise PermissionError("Cannot create a resource for another user.")
            obj.user_id = user_id
