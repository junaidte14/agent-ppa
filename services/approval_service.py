import json
from typing import Any
from uuid import UUID
from sqlalchemy.orm import sessionmaker
from database.connection import SessionLocal
from database.models import ApprovalRequest
from database.tenant_session import tenant_session, require_user_id
from repositories.agent_turn_repository import AgentTurnRepository
from repositories.approval_repository import ApprovalRepository


class ApprovalNotFoundError(Exception): pass
class ApprovalAlreadyDecidedError(Exception): pass
class InvalidApprovalStateError(Exception): pass
class ApprovalConflictError(Exception): pass


class ApprovalService:
    def __init__(self, session_factory: sessionmaker = SessionLocal):
        self.session_factory = session_factory

    @staticmethod
    def _normalize_arguments(arguments: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(arguments, dict):
            raise ValueError("Approval arguments must be a dictionary.")
        try: return json.loads(json.dumps(arguments, allow_nan=False))
        except (TypeError, ValueError) as exc:
            raise ValueError("Approval arguments must contain JSON-serializable values.") from exc

    @staticmethod
    def _validate_request(key: str, tool: str, arguments: dict[str, Any]) -> None:
        if not isinstance(key, str) or not key.strip() or len(key) > 255:
            raise ValueError("Idempotency key must be a nonempty string of at most 255 characters.")
        if not isinstance(tool, str) or not tool.strip() or len(tool) > 255:
            raise ValueError("Tool name must be a nonempty string of at most 255 characters.")
        ApprovalService._normalize_arguments(arguments)

    @staticmethod
    def _serialize(approval: ApprovalRequest) -> dict[str, Any]:
        return {"id": str(approval.id), "agent_turn_id": str(approval.agent_turn_id),
            "idempotency_key": approval.idempotency_key, "tool_name": approval.tool_name,
            "arguments": approval.arguments, "decision": approval.decision,
            "created_at": approval.created_at.isoformat(),
            "decided_at": approval.decided_at.isoformat() if approval.decided_at else None}

    def create_approval(self, agent_turn_id: UUID, idempotency_key: str,
                        tool_name: str, arguments: dict[str, Any],
                        user_id: UUID | None = None) -> dict[str, Any]:
        user_id = require_user_id(user_id)
        self._validate_request(idempotency_key, tool_name, arguments)
        key, tool = idempotency_key.strip(), tool_name.strip()
        normalized = self._normalize_arguments(arguments)
        with tenant_session(self.session_factory, user_id) as session:
            turn = AgentTurnRepository.get_by_id_for_update(session, agent_turn_id, user_id=user_id)
            if turn is None:
                raise InvalidApprovalStateError("The associated agent turn does not exist.")
            existing = ApprovalRepository.get_by_idempotency_key(session, key, user_id=user_id)
            if existing is not None:
                if (existing.agent_turn_id != agent_turn_id or existing.tool_name != tool
                    or existing.arguments != normalized):
                    raise ApprovalConflictError("The idempotency key is already associated with a different approval request.")
                return self._serialize(existing)
            if turn.status != "running":
                raise InvalidApprovalStateError("New approval requests can only be created for running agent turns.")
            if ApprovalRepository.list_pending(session, agent_turn_id, user_id=user_id):
                raise InvalidApprovalStateError("This agent turn already has a pending approval request.")
            approval = ApprovalRepository.create(session, agent_turn_id, key, tool, normalized, user_id=user_id)
            if not AgentTurnRepository.transition_status(session, agent_turn_id,
                                                          "running", "waiting_for_approval", user_id=user_id):
                raise InvalidApprovalStateError("The agent turn could not transition to waiting_for_approval.")
            return self._serialize(approval)

    def get_approval(self, approval_id: UUID, user_id: UUID | None = None) -> dict[str, Any] | None:
        user_id = require_user_id(user_id)
        with tenant_session(self.session_factory, user_id) as session:
            item = ApprovalRepository.get_by_id(session, approval_id, user_id=user_id)
            return self._serialize(item) if item else None

    def get_by_idempotency_key(self, idempotency_key: str, user_id: UUID | None = None) -> dict[str, Any] | None:
        user_id = require_user_id(user_id)
        with tenant_session(self.session_factory, user_id) as session:
            item = ApprovalRepository.get_by_idempotency_key(session, idempotency_key, user_id=user_id)
            return self._serialize(item) if item else None

    def list_pending(self, agent_turn_id: UUID | None = None, user_id: UUID | None = None) -> list[dict[str, Any]]:
        user_id = require_user_id(user_id)
        with tenant_session(self.session_factory, user_id) as session:
            return [self._serialize(x) for x in ApprovalRepository.list_pending(session, agent_turn_id, user_id=user_id)]

    def decide_approval(self, approval_id: UUID, decision: str, user_id: UUID | None = None) -> dict[str, Any]:
        user_id = require_user_id(user_id)
        if decision not in ("approved", "rejected"):
            raise ValueError("Decision must be 'approved' or 'rejected'.")
        with tenant_session(self.session_factory, user_id) as session:
            item = ApprovalRepository.get_by_id_for_update(session, approval_id, user_id=user_id)
            if item is None: raise ApprovalNotFoundError("Approval request does not exist.")
            if item.decision != "pending":
                raise ApprovalAlreadyDecidedError("This approval request has already been decided.")
            try: decided = ApprovalRepository.decide_pending(session, approval_id, decision, user_id=user_id)
            except RuntimeError as exc:
                raise InvalidApprovalStateError("The associated agent turn could not be transitioned to ready.") from exc
            if decided is None:
                raise ApprovalAlreadyDecidedError("This approval request has already been decided.")
            return self._serialize(decided)


approval_service = ApprovalService()
