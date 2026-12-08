
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, select, update

from database.connection import SessionLocal
from database.models import AgentTurn, ApprovalRequest, Conversation
from repositories.agent_turn_repository import AgentTurnRepository
from services.agent_turn_service import AgentTurnService
from services.approval_service import (
    ApprovalAlreadyDecidedError,
    ApprovalConflictError,
    ApprovalNotFoundError,
    ApprovalService,
    InvalidApprovalStateError,
)


turn_service = AgentTurnService()
service = ApprovalService()


def create_approval_fixture():
    with SessionLocal() as session:
        with session.begin():
            conversation = Conversation(
                title="pytest approval service"
            )
            session.add(conversation)
            session.flush()
            conversation_id = conversation.id

    turn = turn_service.create_turn(
        conversation_id,
        {
            "messages": [
                {"role": "user", "content": "Delete my note"}
            ],
            "tool_calls": [
                {"id": "call-delete-123", "name": "delete_note"}
            ],
            "current_tool_index": 0,
        },
    )

    turn_id = UUID(turn["id"])

    return conversation_id, turn_id


def create_approval(conversation_id, turn_id):
    return service.create_approval(
        agent_turn_id=turn_id,
        idempotency_key=f"pytest-{uuid4().hex}",
        tool_name="notes:delete",
        arguments={"note_id": str(uuid4())},
    )


def cleanup_conversation(conversation_id):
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
# Creation and validation
# ---------------------------------------------------------


def test_create_approval():
    conversation_id, turn_id = create_approval_fixture()

    try:
        result = create_approval(conversation_id, turn_id)

        assert result["agent_turn_id"] == str(turn_id)
        assert result["tool_name"] == "notes:delete"
        assert result["decision"] == "pending"
        assert result["arguments"]["note_id"]
        assert result["idempotency_key"].startswith("pytest-")
        assert result["id"]
        assert result["created_at"]
        assert result["decided_at"] is None

        # Approval creation must transition the turn.
        turn = turn_service.get_turn(turn_id)

        assert turn["status"] == "waiting_for_approval"

    finally:
        cleanup_conversation(conversation_id)


def test_create_approval_transitions_running_turn_to_waiting():
    conversation_id, turn_id = create_approval_fixture()

    try:
        turn_before = turn_service.get_turn(turn_id)

        assert turn_before["status"] == "running"

        create_approval(conversation_id, turn_id)

        turn_after = turn_service.get_turn(turn_id)

        assert turn_after["status"] == "waiting_for_approval"

    finally:
        cleanup_conversation(conversation_id)


def test_create_approval_rejects_unknown_turn():
    with pytest.raises(InvalidApprovalStateError):
        service.create_approval(
            uuid4(),
            "pytest-unknown",
            "notes:delete",
            {"note_id": str(uuid4())},
        )


def test_create_approval_rejects_turn_not_running():
    conversation_id, turn_id = create_approval_fixture()

    try:
        # Move the turn to waiting without creating an approval.
        with SessionLocal() as session:
            with session.begin():
                assert AgentTurnRepository.transition_status(
                    session,
                    turn_id,
                    "running",
                    "waiting_for_approval",
                )

        with pytest.raises(InvalidApprovalStateError):
            service.create_approval(
                turn_id,
                f"pytest-{uuid4().hex}",
                "notes:delete",
                {"note_id": str(uuid4())},
            )

    finally:
        cleanup_conversation(conversation_id)


@pytest.mark.parametrize(
    "key,tool_name,arguments",
    [
        (" ", "notes:delete", {"note_id": "123"}),
        ("pytest-key", " ", {"note_id": "123"}),
        ("pytest-key", "notes:delete", []),
        ("pytest-key", "notes:delete", {"bad": object()}),
        ("x" * 256, "notes:delete", {"note_id": "123"}),
        ("pytest-key", "x" * 256, {"note_id": "123"}),
    ],
)
def test_create_approval_rejects_invalid_arguments(
    key,
    tool_name,
    arguments,
):
    conversation_id, turn_id = create_approval_fixture()

    try:
        with pytest.raises(ValueError):
            service.create_approval(
                turn_id,
                key,
                tool_name,
                arguments,
            )

    finally:
        cleanup_conversation(conversation_id)


def test_create_approval_rolls_back_if_turn_transition_fails(
    monkeypatch,
):
    conversation_id, turn_id = create_approval_fixture()
    key = f"pytest-{uuid4().hex}"

    try:
        def fail_transition(
            session,
            turn_id,
            expected_status,
            new_status,
            **kwargs,
        ):
            return False

        monkeypatch.setattr(
            AgentTurnRepository,
            "transition_status",
            staticmethod(fail_transition),
        )

        with pytest.raises(InvalidApprovalStateError):
            service.create_approval(
                turn_id,
                key,
                "notes:delete",
                {"note_id": str(uuid4())},
            )

        # The approval insertion must have rolled back.
        approval = service.get_by_idempotency_key(key)

        assert approval is None

        # The agent turn must remain running.
        turn = turn_service.get_turn(turn_id)

        assert turn["status"] == "running"

    finally:
        cleanup_conversation(conversation_id)


# ---------------------------------------------------------
# Idempotency
# ---------------------------------------------------------


def test_repeated_creation_returns_existing_approval():
    conversation_id, turn_id = create_approval_fixture()

    try:
        key = f"pytest-{uuid4().hex}"
        arguments = {"note_id": str(uuid4())}

        first = service.create_approval(
            turn_id,
            key,
            "notes:delete",
            arguments,
        )

        second = service.create_approval(
            turn_id,
            key,
            "notes:delete",
            arguments,
        )

        assert first["id"] == second["id"]
        assert first["decision"] == second["decision"] == "pending"

    finally:
        cleanup_conversation(conversation_id)


def test_idempotency_key_conflict_is_rejected():
    conversation_id, turn_id = create_approval_fixture()

    try:
        key = f"pytest-{uuid4().hex}"

        service.create_approval(
            turn_id,
            key,
            "notes:delete",
            {"note_id": "note-1"},
        )

        with pytest.raises(ApprovalConflictError):
            service.create_approval(
                turn_id,
                key,
                "notes:delete",
                {"note_id": "note-2"},
            )

    finally:
        cleanup_conversation(conversation_id)


def test_idempotency_key_conflict_across_turns_is_rejected():
    conversation_id_1, turn_id_1 = create_approval_fixture()
    conversation_id_2, turn_id_2 = create_approval_fixture()

    try:
        key = f"pytest-{uuid4().hex}"
        arguments = {"note_id": "note-1"}

        service.create_approval(
            turn_id_1,
            key,
            "notes:delete",
            arguments,
        )

        with pytest.raises(ApprovalConflictError):
            service.create_approval(
                turn_id_2,
                key,
                "notes:delete",
                arguments,
            )

    finally:
        cleanup_conversation(conversation_id_1)
        cleanup_conversation(conversation_id_2)


def test_second_distinct_pending_approval_is_rejected():
    conversation_id, turn_id = create_approval_fixture()

    try:
        create_approval(conversation_id, turn_id)

        with pytest.raises(InvalidApprovalStateError):
            create_approval(conversation_id, turn_id)

    finally:
        cleanup_conversation(conversation_id)


# ---------------------------------------------------------
# Retrieval
# ---------------------------------------------------------


def test_get_approval():
    conversation_id, turn_id = create_approval_fixture()

    try:
        created = create_approval(conversation_id, turn_id)

        result = service.get_approval(UUID(created["id"]))

        assert result is not None
        assert result["id"] == created["id"]

    finally:
        cleanup_conversation(conversation_id)


def test_get_approval_returns_none_for_unknown_id():
    assert service.get_approval(uuid4()) is None


def test_get_by_idempotency_key():
    conversation_id, turn_id = create_approval_fixture()

    try:
        created = create_approval(conversation_id, turn_id)

        result = service.get_by_idempotency_key(
            created["idempotency_key"]
        )

        assert result is not None
        assert result["id"] == created["id"]

    finally:
        cleanup_conversation(conversation_id)


def test_list_pending():
    conversation_id, turn_id = create_approval_fixture()

    try:
        created = create_approval(conversation_id, turn_id)

        results = service.list_pending(turn_id)

        assert len(results) == 1
        assert results[0]["id"] == created["id"]

    finally:
        cleanup_conversation(conversation_id)


def test_list_pending_returns_empty_for_unknown_turn():
    assert service.list_pending(uuid4()) == []


# ---------------------------------------------------------
# Decisions
# ---------------------------------------------------------


@pytest.mark.parametrize("decision", ["approved", "rejected"])
def test_decide_approval(decision):
    conversation_id, turn_id = create_approval_fixture()

    try:
        created = create_approval(conversation_id, turn_id)
        approval_id = UUID(created["id"])

        result = service.decide_approval(
            approval_id,
            decision,
        )

        assert result["decision"] == decision
        assert result["decided_at"] is not None

        turn = turn_service.get_turn(turn_id)

        assert turn["status"] == "ready"

    finally:
        cleanup_conversation(conversation_id)


def test_decide_approval_rejects_second_decision():
    conversation_id, turn_id = create_approval_fixture()

    try:
        created = create_approval(conversation_id, turn_id)
        approval_id = UUID(created["id"])

        service.decide_approval(approval_id, "approved")

        with pytest.raises(ApprovalAlreadyDecidedError):
            service.decide_approval(approval_id, "rejected")

        result = service.get_approval(approval_id)

        assert result["decision"] == "approved"

    finally:
        cleanup_conversation(conversation_id)


def test_decide_approval_rejects_unknown_id():
    with pytest.raises(ApprovalNotFoundError):
        service.decide_approval(uuid4(), "approved")


def test_decide_approval_rejects_invalid_decision():
    with pytest.raises(ValueError):
        service.decide_approval(uuid4(), "cancelled")


def test_decide_approval_rolls_back_if_turn_transition_fails():
    conversation_id, turn_id = create_approval_fixture()

    try:
        created = create_approval(conversation_id, turn_id)
        approval_id = UUID(created["id"])

        # Simulate an invalid turn state.
        with SessionLocal() as session:
            with session.begin():
                session.execute(
                    update(AgentTurn)
                    .where(AgentTurn.id == turn_id)
                    .values(status="completed")
                )

        with pytest.raises(InvalidApprovalStateError):
            service.decide_approval(
                approval_id,
                "approved",
            )

        approval = service.get_approval(approval_id)

        assert approval["decision"] == "pending"
        assert approval["decided_at"] is None

    finally:
        cleanup_conversation(conversation_id)
