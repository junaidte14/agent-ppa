from typing import Any
from uuid import UUID
from sqlalchemy import select, update, func
from sqlalchemy.orm import Session
from database.models import ApprovalRequest, AgentTurn
from database.tenant_session import require_user_id


class ApprovalRepository:
    @staticmethod
    def create(session: Session, agent_turn_id: UUID, idempotency_key: str,
               tool_name: str, arguments: dict[str, Any], user_id: UUID | None = None) -> ApprovalRequest:
        user_id = require_user_id(user_id)
        approval = ApprovalRequest(user_id=user_id, agent_turn_id=agent_turn_id,
            idempotency_key=idempotency_key, tool_name=tool_name,
            arguments=arguments, decision="pending")
        session.add(approval); session.flush(); session.refresh(approval)
        return approval

    @staticmethod
    def get_by_id(session: Session, approval_id: UUID, user_id: UUID | None = None) -> ApprovalRequest | None:
        user_id = require_user_id(user_id)
        return session.scalar(select(ApprovalRequest).where(
            ApprovalRequest.id == approval_id, ApprovalRequest.user_id == user_id))

    @staticmethod
    def get_by_id_for_update(session: Session, approval_id: UUID, user_id: UUID | None = None) -> ApprovalRequest | None:
        user_id = require_user_id(user_id)
        return session.scalar(select(ApprovalRequest).where(
            ApprovalRequest.id == approval_id, ApprovalRequest.user_id == user_id).with_for_update())

    @staticmethod
    def get_by_idempotency_key(session: Session, key: str, user_id: UUID | None = None) -> ApprovalRequest | None:
        user_id = require_user_id(user_id)
        return session.scalar(select(ApprovalRequest).where(
            ApprovalRequest.user_id == user_id, ApprovalRequest.idempotency_key == key))

    @staticmethod
    def list_pending(session: Session, agent_turn_id: UUID | None = None,
                     user_id: UUID | None = None) -> list[ApprovalRequest]:
        user_id = require_user_id(user_id)
        stmt = select(ApprovalRequest).where(
            ApprovalRequest.user_id == user_id, ApprovalRequest.decision == "pending")
        if agent_turn_id is not None:
            stmt = stmt.where(ApprovalRequest.agent_turn_id == agent_turn_id)
        return list(session.scalars(stmt.order_by(ApprovalRequest.created_at.asc())).all())

    @staticmethod
    def decide_pending(session: Session, approval_id: UUID, decision: str,
                        user_id: UUID | None = None) -> ApprovalRequest | None:
        user_id = require_user_id(user_id)
        if decision not in ("approved", "rejected"):
            raise ValueError("Decision must be 'approved' or 'rejected'.")
        result = session.execute(update(ApprovalRequest).where(
            ApprovalRequest.id == approval_id, ApprovalRequest.user_id == user_id,
            ApprovalRequest.decision == "pending").values(
            decision=decision, decided_at=func.now()).returning(ApprovalRequest.agent_turn_id))
        turn_id = result.scalar_one_or_none()
        if turn_id is None: return None
        transitioned = session.execute(update(AgentTurn).where(
            AgentTurn.id == turn_id, AgentTurn.user_id == user_id,
            AgentTurn.status == "waiting_for_approval").values(
            status="ready", updated_at=func.now()).returning(AgentTurn.id))
        if transitioned.scalar_one_or_none() is None:
            raise RuntimeError("Approval was recorded, but its agent turn could not transition to ready.")
        return ApprovalRepository.get_by_id(session, approval_id, user_id=user_id)
