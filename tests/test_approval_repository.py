
from uuid import uuid4

import pytest
from sqlalchemy import delete, select, update

from database.connection import SessionLocal
from database.models import AgentTurn, ApprovalRequest, Conversation
from repositories.agent_turn_repository import AgentTurnRepository
from repositories.approval_repository import ApprovalRepository


def create_approval_fixture():
    execution_state = {
        "messages": [
            {"role": "user", "content": "Delete my note"}
        ],
        "tool_calls": [
            {"id": "call-delete-123", "name": "delete_note"}
        ],
        "current_tool_index": 0,
    }

    with SessionLocal() as session:
        with session.begin():
            conversation = Conversation(title="pytest approval")
            session.add(conversation)
            session.flush()

            turn = AgentTurnRepository.create(
                session,
                conversation.id,
                execution_state,
            )

            assert AgentTurnRepository.transition_status(
                session,
                turn.id,
                expected_status="running",
                new_status="waiting_for_approval",
            )

            approval = ApprovalRepository.create(
                session=session,
                agent_turn_id=turn.id,
                idempotency_key=f"pytest-{uuid4().hex}",
                tool_name="notes:delete",
                arguments={"note_id": str(uuid4())},
            )

            return conversation.id, turn.id, approval.id


def cleanup_approval_fixture(conversation_id):
    with SessionLocal() as session:
        with session.begin():
            turn_ids = session.scalars(
                select(AgentTurn.id).where(
                    AgentTurn.conversation_id == conversation_id
                )
            ).all()

            if turn_ids:
                session.execute(
                    delete(ApprovalRequest).where(
                        ApprovalRequest.agent_turn_id.in_(turn_ids)
                    )
                )

            session.execute(
                delete(AgentTurn).where(
                    AgentTurn.conversation_id == conversation_id
                )
            )

            session.execute(
                delete(Conversation).where(
                    Conversation.id == conversation_id
                )
            )


# ---------------------------------------------------------
# Creation and retrieval
# ---------------------------------------------------------


def test_create_approval_request():
    conversation_id, turn_id, approval_id = (
        create_approval_fixture()
    )

    try:
        with SessionLocal() as session:
            approval = ApprovalRepository.get_by_id(
                session,
                approval_id,
            )

            assert approval is not None
            assert approval.agent_turn_id == turn_id
            assert approval.tool_name == "notes:delete"
            assert approval.decision == "pending"
            assert approval.arguments["note_id"]
            assert approval.idempotency_key.startswith("pytest-")
            assert approval.created_at is not None
            assert approval.decided_at is None

    finally:
        cleanup_approval_fixture(conversation_id)


def test_get_approval_returns_none_for_unknown_id():
    with SessionLocal() as session:
        assert ApprovalRepository.get_by_id(session, uuid4()) is None


def test_get_approval_for_update():
    conversation_id, _, approval_id = create_approval_fixture()

    try:
        with SessionLocal() as session:
            with session.begin():
                approval = ApprovalRepository.get_by_id_for_update(
                    session,
                    approval_id,
                )

                assert approval is not None
                assert approval.id == approval_id

    finally:
        cleanup_approval_fixture(conversation_id)


def test_get_approval_for_update_returns_none_for_unknown_id():
    with SessionLocal() as session:
        with session.begin():
            approval = ApprovalRepository.get_by_id_for_update(
                session,
                uuid4(),
            )

            assert approval is None


def test_get_approval_by_idempotency_key():
    conversation_id, _, approval_id = create_approval_fixture()

    try:
        with SessionLocal() as session:
            approval = ApprovalRepository.get_by_id(
                session,
                approval_id,
            )

            result = ApprovalRepository.get_by_idempotency_key(
                session,
                approval.idempotency_key,
            )

            assert result is not None
            assert result.id == approval_id

    finally:
        cleanup_approval_fixture(conversation_id)


def test_get_approval_by_unknown_idempotency_key():
    with SessionLocal() as session:
        result = ApprovalRepository.get_by_idempotency_key(
            session,
            f"unknown-{uuid4().hex}",
        )

        assert result is None


# ---------------------------------------------------------
# Pending approval listing
# ---------------------------------------------------------


def test_list_pending_approvals_for_turn():
    conversation_id, turn_id, approval_id = (
        create_approval_fixture()
    )

    try:
        with SessionLocal() as session:
            approvals = ApprovalRepository.list_pending(
                session,
                agent_turn_id=turn_id,
            )

            assert len(approvals) == 1
            assert approvals[0].id == approval_id
            assert approvals[0].decision == "pending"

    finally:
        cleanup_approval_fixture(conversation_id)


def test_list_pending_approvals_without_turn_filter():
    conversation_id, _, approval_id = create_approval_fixture()

    try:
        with SessionLocal() as session:
            approvals = ApprovalRepository.list_pending(session)

            approval_ids = {
                approval.id for approval in approvals
            }

            assert approval_id in approval_ids

    finally:
        cleanup_approval_fixture(conversation_id)


def test_list_pending_approvals_excludes_decided_requests():
    conversation_id, turn_id, approval_id = (
        create_approval_fixture()
    )

    try:
        with SessionLocal() as session:
            with session.begin():
                result = ApprovalRepository.decide_pending(
                    session,
                    approval_id,
                    "rejected",
                )

                assert result is not None

        with SessionLocal() as session:
            approvals = ApprovalRepository.list_pending(
                session,
                agent_turn_id=turn_id,
            )

            assert approvals == []

    finally:
        cleanup_approval_fixture(conversation_id)


# ---------------------------------------------------------
# Approval and rejection
# ---------------------------------------------------------


@pytest.mark.parametrize("decision", ["approved", "rejected"])
def test_decide_pending_updates_approval_and_turn(decision):
    conversation_id, turn_id, approval_id = (
        create_approval_fixture()
    )

    try:
        with SessionLocal() as session:
            with session.begin():
                result = ApprovalRepository.decide_pending(
                    session,
                    approval_id,
                    decision,
                )

                assert result is not None
                assert result.id == approval_id
                assert result.decision == decision
                assert result.decided_at is not None

        with SessionLocal() as session:
            approval = ApprovalRepository.get_by_id(
                session,
                approval_id,
            )

            turn = AgentTurnRepository.get_by_id(
                session,
                turn_id,
            )

            assert approval.decision == decision
            assert approval.decided_at is not None
            assert turn.status == "ready"

    finally:
        cleanup_approval_fixture(conversation_id)


def test_second_decision_is_rejected():
    conversation_id, turn_id, approval_id = (
        create_approval_fixture()
    )

    try:
        with SessionLocal() as session:
            with session.begin():
                first_result = ApprovalRepository.decide_pending(
                    session,
                    approval_id,
                    "approved",
                )

                assert first_result is not None

        with SessionLocal() as session:
            with session.begin():
                second_result = ApprovalRepository.decide_pending(
                    session,
                    approval_id,
                    "rejected",
                )

                assert second_result is None

        with SessionLocal() as session:
            approval = ApprovalRepository.get_by_id(
                session,
                approval_id,
            )

            turn = AgentTurnRepository.get_by_id(
                session,
                turn_id,
            )

            assert approval.decision == "approved"
            assert turn.status == "ready"

    finally:
        cleanup_approval_fixture(conversation_id)


def test_decide_pending_returns_none_for_unknown_approval():
    with SessionLocal() as session:
        with session.begin():
            result = ApprovalRepository.decide_pending(
                session,
                uuid4(),
                "approved",
            )

            assert result is None


def test_decide_pending_rejects_invalid_decision():
    with SessionLocal() as session:
        with session.begin():
            with pytest.raises(ValueError):
                ApprovalRepository.decide_pending(
                    session,
                    uuid4(),
                    "cancelled",
                )


# ---------------------------------------------------------
# Transaction atomicity
# ---------------------------------------------------------


def test_decision_rolls_back_if_turn_transition_fails():
    conversation_id, turn_id, approval_id = (
        create_approval_fixture()
    )

    try:
        # Move the turn to a state where the expected transition
        # from waiting_for_approval to ready cannot succeed.
        with SessionLocal() as session:
            with session.begin():
                session.execute(
                    update(AgentTurn)
                    .where(AgentTurn.id == turn_id)
                    .values(status="completed")
                )

        # The approval UPDATE will succeed initially, but the
        # subsequent turn UPDATE must fail. The transaction must
        # roll back both changes.
        with SessionLocal() as session:
            with pytest.raises(RuntimeError):
                with session.begin():
                    ApprovalRepository.decide_pending(
                        session,
                        approval_id,
                        "approved",
                    )

        with SessionLocal() as session:
            approval = ApprovalRepository.get_by_id(
                session,
                approval_id,
            )

            turn = AgentTurnRepository.get_by_id(
                session,
                turn_id,
            )

            assert approval.decision == "pending"
            assert approval.decided_at is None
            assert turn.status == "completed"

    finally:
        cleanup_approval_fixture(conversation_id)
