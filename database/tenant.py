"""Request-scoped tenant identity used by PostgreSQL RLS."""
from contextvars import ContextVar, Token
from uuid import UUID

_current_user_id: ContextVar[UUID | None] = ContextVar("agent_ppa_user_id", default=None)

def set_current_user_id(user_id: UUID) -> Token:
    return _current_user_id.set(user_id)

def reset_current_user_id(token: Token) -> None:
    _current_user_id.reset(token)

def get_current_user_id() -> UUID | None:
    return _current_user_id.get()
