"""Explicit PostgreSQL transaction scoping for tenant-owned records."""
from contextlib import contextmanager
from typing import Callable, Iterator
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session
from database.tenant import get_current_user_id


def require_user_id(user_id: UUID | None = None) -> UUID:
    context_user_id = get_current_user_id()
    if user_id is None:
        resolved = context_user_id
    else:
        resolved = UUID(str(user_id))
        if context_user_id is not None and UUID(str(context_user_id)) != resolved:
            raise PermissionError("The requested tenant does not match the authenticated user.")
    if resolved is None:
        raise PermissionError("Authenticated user is required.")
    return UUID(str(resolved))


@contextmanager
def tenant_session(session_factory: Callable[[], Session], user_id: UUID) -> Iterator[Session]:
    """Open a transaction and set the transaction-local PostgreSQL RLS identity."""
    resolved = require_user_id(user_id)
    with session_factory() as session:
        with session.begin():
            if session.bind.dialect.name == "postgresql":
                session.execute(
                    text("SELECT set_config('app.current_user_id', :user_id, true)"),
                    {"user_id": str(resolved)},
                )
            yield session
