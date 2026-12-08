from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select, update, func
from sqlalchemy.orm import Session

from database.models import AgentTurn
from database.tenant_session import require_user_id


class AgentTurnRepository:
    """Data access for turns. Every query is explicitly tenant-scoped."""

    @staticmethod
    def create(session: Session, conversation_id: UUID,
               execution_state: dict[str, Any], user_id: UUID | None = None) -> AgentTurn:
        user_id = require_user_id(user_id)
        turn = AgentTurn(user_id=user_id, conversation_id=conversation_id,
                         status="running", execution_state=execution_state)
        session.add(turn)
        session.flush()
        session.refresh(turn)
        return turn

    @staticmethod
    def get_by_id(session: Session, turn_id: UUID, user_id: UUID | None = None) -> AgentTurn | None:
        user_id = require_user_id(user_id)
        return session.scalar(select(AgentTurn).where(
            AgentTurn.id == turn_id, AgentTurn.user_id == user_id))

    @staticmethod
    def get_by_id_for_update(session: Session, turn_id: UUID,
                             user_id: UUID | None = None) -> AgentTurn | None:
        user_id = require_user_id(user_id)
        return session.scalar(select(AgentTurn).where(
            AgentTurn.id == turn_id, AgentTurn.user_id == user_id
        ).with_for_update())

    @staticmethod
    def get_active_by_conversation(session: Session, conversation_id: UUID,
                                   user_id: UUID | None = None) -> AgentTurn | None:
        user_id = require_user_id(user_id)
        active_statuses = ("running", "waiting_for_approval", "ready", "waiting_for_retry")
        return session.scalar(select(AgentTurn).where(
            AgentTurn.user_id == user_id,
            AgentTurn.conversation_id == conversation_id,
            AgentTurn.status.in_(active_statuses)
        ).order_by(AgentTurn.created_at.desc()).limit(1))

    @staticmethod
    def update_execution_state(session: Session, turn_id: UUID,
                               execution_state: dict[str, Any], user_id: UUID | None = None) -> bool:
        user_id = require_user_id(user_id)
        result = session.execute(update(AgentTurn).where(
            AgentTurn.id == turn_id, AgentTurn.user_id == user_id
        ).values(execution_state=execution_state, updated_at=func.now()).returning(AgentTurn.id))
        return result.scalar_one_or_none() is not None

    @staticmethod
    def transition_status(session: Session, turn_id: UUID,
                          expected_status: str, new_status: str,
                          retry_after_at: datetime | None = None, user_id: UUID | None = None) -> bool:
        user_id = require_user_id(user_id)
        values: dict[str, Any] = {
            "status": new_status, "updated_at": func.now(),
            "retry_after_at": retry_after_at if new_status == "waiting_for_retry" else None,
        }
        result = session.execute(update(AgentTurn).where(
            AgentTurn.id == turn_id, AgentTurn.user_id == user_id,
            AgentTurn.status == expected_status
        ).values(**values).returning(AgentTurn.id))
        return result.scalar_one_or_none() is not None
