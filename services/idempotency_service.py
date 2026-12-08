import hashlib
import json
from typing import Any, Callable
from uuid import UUID
from sqlalchemy.orm import Session
from database.connection import SessionLocal
from database.tenant_session import tenant_session, require_user_id
from repositories.idempotency_repository import IdempotencyRepository


class IdempotencyService:
    """Tenant-scoped service for idempotency, leases and reconciliation."""
    def __init__(self, session_factory: Callable[[], Session] = SessionLocal):
        self.session_factory = session_factory

    @staticmethod
    def _hash_arguments(arguments: Any) -> str:
        canonical = json.dumps(arguments, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @staticmethod
    def _validate_positive_duration(value: int) -> None:
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError("lease_duration_seconds must be a positive integer.")

    @staticmethod
    def _validate_nonempty_string(value: str, field_name: str) -> None:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field_name} must be a non-empty string.")

    def lookup(self, idempotency_key: str, tool_name: str | None = None,
               arguments: Any = None, user_id: UUID | None = None):
        user_id = require_user_id(user_id)
        self._validate_nonempty_string(idempotency_key, "idempotency_key")
        digest = self._hash_arguments(arguments) if tool_name is not None and arguments is not None else None
        with tenant_session(self.session_factory, user_id) as session:
            return IdempotencyRepository.lookup(session, idempotency_key, tool_name, digest, user_id=user_id)

    def claim(self, idempotency_key: str, tool_name: str, arguments: Any,
              lease_duration_seconds: int = 60, user_id: UUID | None = None):
        user_id = require_user_id(user_id)
        self._validate_nonempty_string(idempotency_key, "idempotency_key")
        self._validate_nonempty_string(tool_name, "tool_name")
        self._validate_positive_duration(lease_duration_seconds)
        with tenant_session(self.session_factory, user_id) as session:
            return IdempotencyRepository.claim(session, idempotency_key,
                tool_name, self._hash_arguments(arguments), lease_duration_seconds, user_id=user_id)

    def finish(self, idempotency_key: str, lease_token: str | UUID, result: Any,
               status: str = "completed", user_id: UUID | None = None) -> bool:
        user_id = require_user_id(user_id)
        if status not in {"completed", "failed"}: raise ValueError("status must be either 'completed' or 'failed'.")
        with tenant_session(self.session_factory, user_id) as session:
            return IdempotencyRepository.finish(session, idempotency_key, lease_token, result, status, user_id=user_id)

    def renew_lease(self, idempotency_key: str, lease_token: str | UUID,
                    lease_duration_seconds: int = 60, user_id: UUID | None = None) -> bool:
        user_id = require_user_id(user_id); self._validate_positive_duration(lease_duration_seconds)
        with tenant_session(self.session_factory, user_id) as session:
            return IdempotencyRepository.renew_lease(session, idempotency_key, lease_token, lease_duration_seconds, user_id=user_id)

    def recover_expired_operations(self, user_id: UUID | None = None) -> int:
        user_id = require_user_id(user_id)
        with tenant_session(self.session_factory, user_id) as session:
            return IdempotencyRepository.recover_expired_operations(session, user_id)

    def get_recovery_required_operations(self, user_id: UUID | None = None):
        user_id = require_user_id(user_id)
        with tenant_session(self.session_factory, user_id) as session:
            return IdempotencyRepository.get_recovery_required_operations(session, user_id)

    def reconcile_operation(self, idempotency_key: str, decision: str, evidence: str,
            reconciled_by: str, reconciled_result: Any = None, user_id: UUID | None = None) -> bool:
        user_id = require_user_id(user_id)
        if decision not in {"completed", "failed"}: raise ValueError("decision must be either 'completed' or 'failed'.")
        self._validate_nonempty_string(evidence, "evidence")
        self._validate_nonempty_string(reconciled_by, "reconciled_by")
        if decision == "completed" and (not isinstance(reconciled_result, str) or not reconciled_result.strip()):
            raise ValueError("A non-empty reconciled_result is required when decision is 'completed'.")
        with tenant_session(self.session_factory, user_id) as session:
            return IdempotencyRepository.reconcile_operation(session, idempotency_key,
                decision, evidence, reconciled_by, reconciled_result, user_id=user_id)

    def get_reconciliation_history(self, idempotency_key: str, user_id: UUID | None = None):
        user_id = require_user_id(user_id)
        with tenant_session(self.session_factory, user_id) as session:
            return IdempotencyRepository.get_reconciliation_history(session, idempotency_key, user_id=user_id)

    def cancel(self, idempotency_key: str, lease_token: str | UUID,
               result: Any = "Tool execution cancelled by user.", user_id: UUID | None = None) -> bool:
        user_id = require_user_id(user_id)
        with tenant_session(self.session_factory, user_id) as session:
            return IdempotencyRepository.cancel(session, idempotency_key, lease_token, result, user_id=user_id)


idempotency_service = IdempotencyService()
