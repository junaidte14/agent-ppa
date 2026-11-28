
from uuid import uuid4

from sqlalchemy import delete, select

from database.connection import SessionLocal
from database.models import AgentTurn, ApprovalRequest, Conversation
from repositories.agent_turn_repository import AgentTurnRepository


def create_conversation():
    with SessionLocal() as session:
        with session.begin():
            conversation = Conversation(title="pytest agent turn")
            session.add(conversation)
            session.flush()

            return conversation.id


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


def create_turn(conversation_id, execution_state=None):
    if execution_state is None:
        execution_state = {
            "messages": [],
            "tool_calls": [],
            "current_tool_index": 0,
        }

    with SessionLocal() as session:
        with session.begin():
            turn = AgentTurnRepository.create(
                session=session,
                conversation_id=conversation_id,
                execution_state=execution_state,
            )

            return turn.id


# ---------------------------------------------------------
# Creation and retrieval
# ---------------------------------------------------------


def test_create_agent_turn():
    conversation_id = create_conversation()

    try:
        execution_state = {
            "messages": [{"role": "user", "content": "Hello"}],
            "tool_calls": [],
            "current_tool_index": 0,
        }

        turn_id = create_turn(conversation_id, execution_state)

        with SessionLocal() as session:
            turn = AgentTurnRepository.get_by_id(session, turn_id)

            assert turn is not None
            assert turn.id == turn_id
            assert turn.conversation_id == conversation_id
            assert turn.status == "running"
            assert turn.execution_state == execution_state
            assert turn.created_at is not None
            assert turn.updated_at is not None

    finally:
        cleanup_conversation(conversation_id)


def test_get_agent_turn_returns_none_for_unknown_id():
    with SessionLocal() as session:
        result = AgentTurnRepository.get_by_id(session, uuid4())

        assert result is None


def test_get_agent_turn_for_update():
    conversation_id = create_conversation()

    try:
        turn_id = create_turn(conversation_id)

        with SessionLocal() as session:
            with session.begin():
                turn = AgentTurnRepository.get_by_id_for_update(
                    session,
                    turn_id,
                )

                assert turn is not None
                assert turn.id == turn_id

    finally:
        cleanup_conversation(conversation_id)


def test_get_agent_turn_for_update_returns_none_for_unknown_id():
    with SessionLocal() as session:
        with session.begin():
            result = AgentTurnRepository.get_by_id_for_update(
                session,
                uuid4(),
            )

            assert result is None


# ---------------------------------------------------------
# Active turn lookup
# ---------------------------------------------------------


def test_get_active_turn_for_conversation():
    conversation_id = create_conversation()

    try:
        turn_id = create_turn(conversation_id)

        with SessionLocal() as session:
            turn = AgentTurnRepository.get_active_by_conversation(
                session,
                conversation_id,
            )

            assert turn is not None
            assert turn.id == turn_id
            assert turn.status == "running"

    finally:
        cleanup_conversation(conversation_id)


def test_get_active_turn_returns_none_when_no_active_turn_exists():
    conversation_id = create_conversation()

    try:
        with SessionLocal() as session:
            turn = AgentTurnRepository.get_active_by_conversation(
                session,
                conversation_id,
            )

            assert turn is None

    finally:
        cleanup_conversation(conversation_id)


def test_get_active_turn_includes_waiting_for_approval():
    conversation_id = create_conversation()

    try:
        turn_id = create_turn(conversation_id)

        with SessionLocal() as session:
            with session.begin():
                transitioned = AgentTurnRepository.transition_status(
                    session,
                    turn_id,
                    expected_status="running",
                    new_status="waiting_for_approval",
                )

                assert transitioned is True

        with SessionLocal() as session:
            turn = AgentTurnRepository.get_active_by_conversation(
                session,
                conversation_id,
            )

            assert turn is not None
            assert turn.id == turn_id
            assert turn.status == "waiting_for_approval"

    finally:
        cleanup_conversation(conversation_id)


def test_get_active_turn_includes_ready_status():
    conversation_id = create_conversation()

    try:
        turn_id = create_turn(conversation_id)

        with SessionLocal() as session:
            with session.begin():
                assert AgentTurnRepository.transition_status(
                    session,
                    turn_id,
                    "running",
                    "waiting_for_approval",
                )

                assert AgentTurnRepository.transition_status(
                    session,
                    turn_id,
                    "waiting_for_approval",
                    "ready",
                )

        with SessionLocal() as session:
            turn = AgentTurnRepository.get_active_by_conversation(
                session,
                conversation_id,
            )

            assert turn is not None
            assert turn.status == "ready"

    finally:
        cleanup_conversation(conversation_id)


# ---------------------------------------------------------
# Execution state
# ---------------------------------------------------------


def test_update_execution_state():
    conversation_id = create_conversation()

    try:
        turn_id = create_turn(conversation_id)

        updated_state = {
            "messages": [
                {"role": "user", "content": "Create a note"}
            ],
            "tool_calls": [
                {"id": "call-123", "name": "create_note"}
            ],
            "current_tool_index": 1,
        }

        with SessionLocal() as session:
            with session.begin():
                updated = AgentTurnRepository.update_execution_state(
                    session,
                    turn_id,
                    updated_state,
                )

                assert updated is True

        with SessionLocal() as session:
            turn = AgentTurnRepository.get_by_id(session, turn_id)

            assert turn.execution_state == updated_state

    finally:
        cleanup_conversation(conversation_id)


def test_update_execution_state_returns_false_for_unknown_turn():
    with SessionLocal() as session:
        with session.begin():
            updated = AgentTurnRepository.update_execution_state(
                session,
                uuid4(),
                {"messages": []},
            )

            assert updated is False


# ---------------------------------------------------------
# Status transitions
# ---------------------------------------------------------


def test_transition_status_succeeds_with_expected_status():
    conversation_id = create_conversation()

    try:
        turn_id = create_turn(conversation_id)

        with SessionLocal() as session:
            with session.begin():
                transitioned = AgentTurnRepository.transition_status(
                    session,
                    turn_id,
                    expected_status="running",
                    new_status="waiting_for_approval",
                )

                assert transitioned is True

        with SessionLocal() as session:
            turn = AgentTurnRepository.get_by_id(session, turn_id)

            assert turn.status == "waiting_for_approval"

    finally:
        cleanup_conversation(conversation_id)


def test_transition_status_rejects_unexpected_current_status():
    conversation_id = create_conversation()

    try:
        turn_id = create_turn(conversation_id)

        with SessionLocal() as session:
            with session.begin():
                transitioned = AgentTurnRepository.transition_status(
                    session,
                    turn_id,
                    expected_status="waiting_for_approval",
                    new_status="ready",
                )

                assert transitioned is False

        with SessionLocal() as session:
            turn = AgentTurnRepository.get_by_id(session, turn_id)

            assert turn.status == "running"

    finally:
        cleanup_conversation(conversation_id)


def test_transition_status_returns_false_for_unknown_turn():
    with SessionLocal() as session:
        with session.begin():
            transitioned = AgentTurnRepository.transition_status(
                session,
                uuid4(),
                expected_status="running",
                new_status="completed",
            )

            assert transitioned is False


def test_completed_turn_is_not_returned_as_active():
    conversation_id = create_conversation()

    try:
        turn_id = create_turn(conversation_id)

        with SessionLocal() as session:
            with session.begin():
                assert AgentTurnRepository.transition_status(
                    session,
                    turn_id,
                    expected_status="running",
                    new_status="completed",
                )

        with SessionLocal() as session:
            turn = AgentTurnRepository.get_active_by_conversation(
                session,
                conversation_id,
            )

            assert turn is None

    finally:
        cleanup_conversation(conversation_id)
