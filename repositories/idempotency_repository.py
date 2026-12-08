from typing import Any
from uuid import UUID, uuid4
from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session
from database.models import Operation, OperationReconciliation
from database.tenant_session import require_user_id


class IdempotencyRepository:
    """PostgreSQL data-access layer; every operation is tenant-scoped."""

    @staticmethod
    def get_by_idempotency_key(session: Session, key: str, user_id: UUID | None = None) -> Operation | None:
        user_id = require_user_id(user_id)
        return session.scalar(select(Operation).where(
            Operation.user_id == user_id, Operation.idempotency_key == key))

    @staticmethod
    def lookup(session: Session, idempotency_key: str,
               tool_name: str | None = None, arguments_hash: str | None = None,
               user_id: UUID | None = None):
        user_id = require_user_id(user_id)
        op = IdempotencyRepository.get_by_idempotency_key(session, idempotency_key, user_id=user_id)
        if op is None: return None
        if tool_name is not None and arguments_hash is not None and (
            op.tool_name != tool_name or op.arguments_hash != arguments_hash):
            return {"status": "conflict", "result": None}
        return {"status": op.status, "result": op.result}

    @staticmethod
    def claim(session: Session, idempotency_key: str, tool_name: str,
              arguments_hash: str, lease_duration_seconds: int, user_id: UUID | None = None):
        user_id = require_user_id(user_id)
        token = uuid4()
        expiry = func.now() + text("(:lease_duration_seconds * INTERVAL '1 second')").bindparams(
            lease_duration_seconds=lease_duration_seconds)
        stmt = pg_insert(Operation).values(
            user_id=user_id, idempotency_key=idempotency_key, tool_name=tool_name,
            arguments_hash=arguments_hash, status="in_progress", lease_token=token,
            lease_expires_at=expiry, attempt_count=1
        ).on_conflict_do_nothing(
            index_elements=[Operation.user_id, Operation.idempotency_key]
        ).returning(Operation.id)
        if session.scalar(stmt) is not None:
            return {"status": "new", "result": None, "lease_token": str(token)}
        existing = IdempotencyRepository.get_by_idempotency_key(session, idempotency_key, user_id=user_id)
        if existing is None: raise RuntimeError("Operation could not be claimed or retrieved.")
        if existing.tool_name != tool_name or existing.arguments_hash != arguments_hash:
            return {"status": "conflict", "result": None, "lease_token": None}
        return {"status": existing.status, "result": existing.result, "lease_token": None}

    @staticmethod
    def finish(session: Session, key: str, lease_token: str | UUID,
               result: Any, status: str = "completed", user_id: UUID | None = None) -> bool:
        user_id = require_user_id(user_id)
        stmt = update(Operation).where(
            Operation.user_id == user_id, Operation.idempotency_key == key,
            Operation.lease_token == UUID(str(lease_token)), Operation.status == "in_progress",
            Operation.lease_expires_at > func.now()
        ).values(status=status, result=result, lease_token=None, lease_expires_at=None,
                 updated_at=func.now()).returning(Operation.id)
        return session.scalar(stmt) is not None

    @staticmethod
    def renew_lease(session: Session, key: str, lease_token: str | UUID,
                    lease_duration_seconds: int, user_id: UUID | None = None) -> bool:
        user_id = require_user_id(user_id)
        expiry = func.now() + text("(:lease_duration_seconds * INTERVAL '1 second')").bindparams(
            lease_duration_seconds=lease_duration_seconds)
        stmt = update(Operation).where(
            Operation.user_id == user_id, Operation.idempotency_key == key,
            Operation.lease_token == UUID(str(lease_token)), Operation.status == "in_progress",
            Operation.lease_expires_at > func.now()
        ).values(lease_expires_at=expiry, updated_at=func.now()).returning(Operation.id)
        return session.scalar(stmt) is not None

    @staticmethod
    def recover_expired_operations(session: Session, user_id: UUID | None = None) -> int:
        user_id = require_user_id(user_id)
        stmt = update(Operation).where(
            Operation.user_id == user_id, Operation.status == "in_progress",
            Operation.lease_expires_at <= func.now()
        ).values(status="recovery_required", lease_token=None, lease_expires_at=None,
                 updated_at=func.now()).returning(Operation.id)
        return len(session.scalars(stmt).all())

    @staticmethod
    def get_recovery_required_operations(session: Session, user_id: UUID | None = None):
        user_id = require_user_id(user_id)
        stmt = select(Operation.id, Operation.idempotency_key, Operation.tool_name,
            Operation.arguments_hash, Operation.status, Operation.result,
            Operation.created_at, Operation.updated_at, Operation.attempt_count
        ).where(Operation.user_id == user_id, Operation.status == "recovery_required"
        ).order_by(Operation.updated_at.asc())
        return [dict(row) for row in session.execute(stmt).mappings().all()]

    @staticmethod
    def _insert_reconciliation(session: Session, user_id: UUID, operation: Operation,
            decision: str, evidence: str, reconciled_by: str, previous_result: Any,
            reconciled_result: Any) -> None:
        session.add(OperationReconciliation(
            user_id=user_id, operation_id=operation.id, decision=decision,
            evidence=evidence, reconciled_by=reconciled_by,
            previous_result=previous_result, reconciled_result=reconciled_result))
        session.flush()

    @staticmethod
    def reconcile_operation(session: Session, idempotency_key: str,
            decision: str, evidence: str, reconciled_by: str,
            reconciled_result: Any = None, user_id: UUID | None = None) -> bool:
        user_id = require_user_id(user_id)
        op = session.scalar(select(Operation).where(
            Operation.user_id == user_id, Operation.idempotency_key == idempotency_key,
            Operation.status == "recovery_required").with_for_update())
        if op is None: return False
        previous = op.result
        final = reconciled_result if decision == "completed" else (
            "Operation reconciled as failed based on external evidence.")
        op.status, op.result = decision, final
        op.lease_token = None; op.lease_expires_at = None; op.updated_at = func.now()
        session.flush()
        IdempotencyRepository._insert_reconciliation(
            session, user_id, op, decision, evidence, reconciled_by, previous,
            reconciled_result if decision == "completed" else None)
        return True

    @staticmethod
    def get_reconciliation_history(session: Session, key: str, user_id: UUID | None = None):
        user_id = require_user_id(user_id)
        stmt = select(
            OperationReconciliation.id.label("reconciliation_id"),
            Operation.idempotency_key, OperationReconciliation.decision,
            OperationReconciliation.evidence, OperationReconciliation.reconciled_at,
            OperationReconciliation.reconciled_by, OperationReconciliation.previous_result,
            OperationReconciliation.reconciled_result
        ).join(Operation, Operation.id == OperationReconciliation.operation_id).where(
            Operation.user_id == user_id, OperationReconciliation.user_id == user_id,
            Operation.idempotency_key == key
        ).order_by(OperationReconciliation.reconciled_at.asc(), OperationReconciliation.id.asc())
        return [dict(row) for row in session.execute(stmt).mappings().all()]

    @staticmethod
    def cancel(session: Session, key: str, lease_token: str | UUID,
               result: Any = "Tool execution cancelled by user.", user_id: UUID | None = None) -> bool:
        user_id = require_user_id(user_id)
        stmt = update(Operation).where(
            Operation.user_id == user_id, Operation.idempotency_key == key,
            Operation.lease_token == UUID(str(lease_token)), Operation.status == "in_progress",
            Operation.lease_expires_at > func.now()
        ).values(status="cancelled", result=result, lease_token=None,
                 lease_expires_at=None, updated_at=func.now()).returning(Operation.id)
        return session.scalar(stmt) is not None
