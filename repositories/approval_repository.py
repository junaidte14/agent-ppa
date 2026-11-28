
from typing import Any
from uuid import UUID

from sqlalchemy import select, update, func
from sqlalchemy.orm import Session

from database.models import ApprovalRequest, AgentTurn


class ApprovalRepository:

    @staticmethod
    def create(
        session: Session,
        agent_turn_id: UUID,
        idempotency_key: str,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> ApprovalRequest:
        approval = ApprovalRequest(
            agent_turn_id=agent_turn_id,
            idempotency_key=idempotency_key,
            tool_name=tool_name,
            arguments=arguments,
            decision="pending",
        )

        session.add(approval)
        session.flush()
        session.refresh(approval)

        return approval

    @staticmethod
    def get_by_id(
        session: Session,
        approval_id: UUID,
    ) -> ApprovalRequest | None:
        return session.scalar(
            select(ApprovalRequest).where(
                ApprovalRequest.id == approval_id
            )
        )

    @staticmethod
    def get_by_id_for_update(
        session: Session,
        approval_id: UUID,
    ) -> ApprovalRequest | None:
        return session.scalar(
            select(ApprovalRequest)
            .where(ApprovalRequest.id == approval_id)
            .with_for_update()
        )

    @staticmethod
    def get_by_idempotency_key(
        session: Session,
        idempotency_key: str,
    ) -> ApprovalRequest | None:
        return session.scalar(
            select(ApprovalRequest).where(
                ApprovalRequest.idempotency_key == idempotency_key
            )
        )

    @staticmethod
    def list_pending(
        session: Session,
        agent_turn_id: UUID | None = None,
    ) -> list[ApprovalRequest]:
        statement = select(ApprovalRequest).where(
            ApprovalRequest.decision == "pending"
        )

        if agent_turn_id is not None:
            statement = statement.where(
                ApprovalRequest.agent_turn_id == agent_turn_id
            )

        return list(
            session.scalars(
                statement.order_by(ApprovalRequest.created_at.asc())
            ).all()
        )

    @staticmethod
    def decide_pending(
        session: Session,
        approval_id: UUID,
        decision: str,
    ) -> ApprovalRequest | None:
        if decision not in ("approved", "rejected"):
            raise ValueError(
                "Decision must be 'approved' or 'rejected'."
            )

        result = session.execute(
            update(ApprovalRequest)
            .where(
                ApprovalRequest.id == approval_id,
                ApprovalRequest.decision == "pending",
            )
            .values(
                decision=decision,
                decided_at=func.now(),
            )
            .returning(ApprovalRequest.agent_turn_id)
        )

        agent_turn_id = result.scalar_one_or_none()

        if agent_turn_id is None:
            return None

        # Both approval and rejection allow the agent turn to resume.
        # The execution layer decides whether to execute or cancel the tool.
        turn_result = session.execute(
            update(AgentTurn)
            .where(
                AgentTurn.id == agent_turn_id,
                AgentTurn.status == "waiting_for_approval",
            )
            .values(
                status="ready",
                updated_at=func.now(),
            )
            .returning(AgentTurn.id)
        )

        if turn_result.scalar_one_or_none() is None:
            raise RuntimeError(
                "Approval was recorded, but its agent turn "
                "could not transition to ready."
            )

        return ApprovalRepository.get_by_id(session, approval_id)
