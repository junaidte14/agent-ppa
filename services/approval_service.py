
import json
from typing import Any
from uuid import UUID

from sqlalchemy.orm import sessionmaker

from database.connection import SessionLocal
from database.models import ApprovalRequest
from repositories.agent_turn_repository import AgentTurnRepository
from repositories.approval_repository import ApprovalRepository


class ApprovalNotFoundError(Exception):
    pass


class ApprovalAlreadyDecidedError(Exception):
    pass


class InvalidApprovalStateError(Exception):
    pass


class ApprovalConflictError(Exception):
    pass


class ApprovalService:

    def __init__(
        self,
        session_factory: sessionmaker = SessionLocal,
    ):
        self.session_factory = session_factory

    @staticmethod
    def _normalize_arguments(
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        if not isinstance(arguments, dict):
            raise ValueError(
                "Approval arguments must be a dictionary."
            )

        try:
            return json.loads(
                json.dumps(
                    arguments,
                    allow_nan=False,
                )
            )
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "Approval arguments must contain JSON-serializable values."
            ) from exc

    @staticmethod
    def _validate_request(
        idempotency_key: str,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> None:
        if (
            not isinstance(idempotency_key, str)
            or not idempotency_key.strip()
        ):
            raise ValueError(
                "Idempotency key must be a nonempty string."
            )

        if len(idempotency_key) > 255:
            raise ValueError(
                "Idempotency key cannot exceed 255 characters."
            )

        if not isinstance(tool_name, str) or not tool_name.strip():
            raise ValueError(
                "Tool name must be a nonempty string."
            )

        if len(tool_name) > 255:
            raise ValueError(
                "Tool name cannot exceed 255 characters."
            )

        ApprovalService._normalize_arguments(arguments)

    @staticmethod
    def _serialize_approval(
        approval: ApprovalRequest,
    ) -> dict[str, Any]:
        return {
            "id": str(approval.id),
            "agent_turn_id": str(approval.agent_turn_id),
            "idempotency_key": approval.idempotency_key,
            "tool_name": approval.tool_name,
            "arguments": approval.arguments,
            "decision": approval.decision,
            "created_at": approval.created_at.isoformat(),
            "decided_at": (
                approval.decided_at.isoformat()
                if approval.decided_at is not None
                else None
            ),
        }

    def create_approval(
        self,
        agent_turn_id: UUID,
        idempotency_key: str,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:

        self._validate_request(
            idempotency_key,
            tool_name,
            arguments,
        )

        idempotency_key = idempotency_key.strip()
        tool_name = tool_name.strip()

        normalized_arguments = self._normalize_arguments(arguments)

        with self.session_factory() as session:
            with session.begin():

                # 1. Lock the agent turn.
                #
                # This serializes approval creation for the same
                # agent turn and protects its state transition.
                turn = AgentTurnRepository.get_by_id_for_update(
                    session,
                    agent_turn_id,
                )

                if turn is None:
                    raise InvalidApprovalStateError(
                        "The associated agent turn does not exist."
                    )

                # 2. Check for an existing request BEFORE checking
                # the turn status.
                #
                # This is important because a repeated request may
                # arrive after the original request has already
                # changed the turn to waiting_for_approval.
                existing = (
                    ApprovalRepository.get_by_idempotency_key(
                        session,
                        idempotency_key,
                    )
                )

                if existing is not None:
                    same_request = (
                        existing.agent_turn_id == agent_turn_id
                        and existing.tool_name == tool_name
                        and existing.arguments == normalized_arguments
                    )

                    if not same_request:
                        raise ApprovalConflictError(
                            "The idempotency key is already associated "
                            "with a different approval request."
                        )

                    return self._serialize_approval(existing)

                # 3. A new approval can only be created while
                # the agent turn is running.
                if turn.status != "running":
                    raise InvalidApprovalStateError(
                        "New approval requests can only be created "
                        "for running agent turns."
                    )

                # 4. Enforce one pending approval per agent turn.
                pending_approvals = ApprovalRepository.list_pending(
                    session,
                    agent_turn_id=agent_turn_id,
                )

                if pending_approvals:
                    raise InvalidApprovalStateError(
                        "This agent turn already has a pending "
                        "approval request."
                    )

                # 5. Insert the approval request.
                approval = ApprovalRepository.create(
                    session=session,
                    agent_turn_id=agent_turn_id,
                    idempotency_key=idempotency_key,
                    tool_name=tool_name,
                    arguments=normalized_arguments,
                )

                # 6. Atomically transition the agent turn.
                #
                # Both operations are part of the same transaction.
                # If this transition fails, the approval insertion
                # will also be rolled back.
                transitioned = AgentTurnRepository.transition_status(
                    session=session,
                    turn_id=agent_turn_id,
                    expected_status="running",
                    new_status="waiting_for_approval",
                )

                if not transitioned:
                    raise InvalidApprovalStateError(
                        "The agent turn could not transition "
                        "to waiting_for_approval."
                    )

                return self._serialize_approval(approval)

    def get_approval(
        self,
        approval_id: UUID,
    ) -> dict[str, Any] | None:

        with self.session_factory() as session:
            approval = ApprovalRepository.get_by_id(
                session,
                approval_id,
            )

            if approval is None:
                return None

            return self._serialize_approval(approval)

    def get_by_idempotency_key(
        self,
        idempotency_key: str,
    ) -> dict[str, Any] | None:

        with self.session_factory() as session:
            approval = ApprovalRepository.get_by_idempotency_key(
                session,
                idempotency_key,
            )

            if approval is None:
                return None

            return self._serialize_approval(approval)

    def list_pending(
        self,
        agent_turn_id: UUID | None = None,
    ) -> list[dict[str, Any]]:

        with self.session_factory() as session:
            approvals = ApprovalRepository.list_pending(
                session,
                agent_turn_id=agent_turn_id,
            )

            return [
                self._serialize_approval(approval)
                for approval in approvals
            ]

    def decide_approval(
        self,
        approval_id: UUID,
        decision: str,
    ) -> dict[str, Any]:

        if decision not in ("approved", "rejected"):
            raise ValueError(
                "Decision must be 'approved' or 'rejected'."
            )

        with self.session_factory() as session:
            with session.begin():

                approval = ApprovalRepository.get_by_id_for_update(
                    session,
                    approval_id,
                )

                if approval is None:
                    raise ApprovalNotFoundError(
                        "Approval request does not exist."
                    )

                if approval.decision != "pending":
                    raise ApprovalAlreadyDecidedError(
                        "This approval request has already been decided."
                    )

                try:
                    decided = ApprovalRepository.decide_pending(
                        session,
                        approval_id,
                        decision,
                    )
                except RuntimeError as exc:
                    raise InvalidApprovalStateError(
                        "The associated agent turn could not be "
                        "transitioned to ready."
                    ) from exc

                if decided is None:
                    raise ApprovalAlreadyDecidedError(
                        "This approval request has already been decided."
                    )

                return self._serialize_approval(decided)


approval_service = ApprovalService()
