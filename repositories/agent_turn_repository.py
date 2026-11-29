from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select, update, func
from sqlalchemy.orm import Session

from database.models import AgentTurn


class AgentTurnRepository:

    @staticmethod
    def create(
        session: Session,
        conversation_id: UUID,
        execution_state: dict[str, Any],
    ) -> AgentTurn:
        turn = AgentTurn(
            conversation_id=conversation_id,
            status="running",
            execution_state=execution_state,
        )

        session.add(turn)
        session.flush()
        session.refresh(turn)

        return turn

    @staticmethod
    def get_by_id(
        session: Session,
        turn_id: UUID,
    ) -> AgentTurn | None:
        return session.scalar(
            select(AgentTurn).where(AgentTurn.id == turn_id)
        )

    @staticmethod
    def get_by_id_for_update(
        session: Session,
        turn_id: UUID,
    ) -> AgentTurn | None:
        return session.scalar(
            select(AgentTurn)
            .where(AgentTurn.id == turn_id)
            .with_for_update()
        )

    @staticmethod
    def get_active_by_conversation(
        session: Session,
        conversation_id: UUID,
    ) -> AgentTurn | None:
        active_statuses = (
            "running",
            "waiting_for_approval",
            "ready",
            "waiting_for_retry",
        )

        return session.scalar(
            select(AgentTurn)
            .where(
                AgentTurn.conversation_id == conversation_id,
                AgentTurn.status.in_(active_statuses),
            )
            .order_by(AgentTurn.created_at.desc())
            .limit(1)
        )

    @staticmethod
    def update_execution_state(
        session: Session,
        turn_id: UUID,
        execution_state: dict[str, Any],
    ) -> bool:
        result = session.execute(
            update(AgentTurn)
            .where(AgentTurn.id == turn_id)
            .values(
                execution_state=execution_state,
                updated_at=func.now(),
            )
            .returning(AgentTurn.id)
        )

        return result.scalar_one_or_none() is not None

    @staticmethod
    def transition_status(
        session: Session,
        turn_id: UUID,
        expected_status: str,
        new_status: str,
        retry_after_at: datetime | None = None,
    ) -> bool:
        values: dict[str, Any] = {
            "status": new_status,
            "updated_at": func.now(),
            "retry_after_at": (
                retry_after_at
                if new_status == "waiting_for_retry"
                else None
            ),
        }

        result = session.execute(
            update(AgentTurn)
            .where(
                AgentTurn.id == turn_id,
                AgentTurn.status == expected_status,
            )
            .values(**values)
            .returning(AgentTurn.id)
        )

        return result.scalar_one_or_none() is not None