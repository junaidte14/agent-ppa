
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from datetime import datetime, timedelta, timezone
import pytest

from database.connection import SessionLocal
from database.models import AgentTurn, ApprovalRequest, Conversation
from uuid import UUID, uuid4

from sqlalchemy import delete, select

from services.agent_turn_service import (
    ActiveAgentTurnError,
    AgentTurnService,
    ConversationNotFoundError,
    InvalidAgentTurnStateError,
)

service = AgentTurnService()
from services.agent_turn_service import AgentTurnService
from services.conversation_service import ConversationService

@pytest.fixture
def agent_turn_service():
    return AgentTurnService()

@pytest.fixture
def conversation_service():
    return ConversationService(session_factory=SessionLocal)


@pytest.fixture
def create_tracked_conversation():
    conversation_service = ConversationService()
    created_ids = []

    def create():
        conversation = conversation_service.create_conversation()
        created_ids.append(UUID(conversation["id"]))
        return conversation["id"]

    yield create

    for conversation_id in created_ids:
        conversation_service.delete_conversation(conversation_id)

@pytest.fixture
def tracked_conversation_ids(conversation_service):
    conversation_ids = []

    yield conversation_ids

    for conversation_id in conversation_ids:
        conversation_service.delete_conversation(
            UUID(conversation_id)
        )

def create_conversation():
    with SessionLocal() as session:
        with session.begin():
            conversation = Conversation(title="pytest agent turn service")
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


def initial_state():
    return {
        "messages": [
            {"role": "user", "content": "Create a note"}
        ],
        "tool_calls": [],
        "current_tool_index": 0,
    }


def create_turn(conversation_id):
    return service.create_turn(
        conversation_id,
        initial_state(),
    )


# ---------------------------------------------------------
# Turn creation and retrieval
# ---------------------------------------------------------


def test_create_turn():
    conversation_id = create_conversation()

    try:
        result = create_turn(conversation_id)

        assert result["conversation_id"] == str(conversation_id)
        assert result["status"] == "running"
        assert result["execution_state"] == initial_state()
        assert result["id"]
        assert result["created_at"]
        assert result["updated_at"]

    finally:
        cleanup_conversation(conversation_id)


def test_create_turn_rejects_unknown_conversation():
    with pytest.raises(ConversationNotFoundError):
        service.create_turn(uuid4(), initial_state())


def test_create_turn_rejects_existing_active_turn():
    conversation_id = create_conversation()

    try:
        first_turn = create_turn(conversation_id)

        with pytest.raises(ActiveAgentTurnError):
            create_turn(conversation_id)

        active_turn = service.get_active_turn(conversation_id)

        assert active_turn["id"] == first_turn["id"]

    finally:
        cleanup_conversation(conversation_id)


def test_create_turn_rejects_non_dictionary_state():
    conversation_id = create_conversation()

    try:
        with pytest.raises(ValueError):
            service.create_turn(
                conversation_id,
                ["not", "a", "dictionary"],
            )

    finally:
        cleanup_conversation(conversation_id)


def test_create_turn_rejects_non_json_serializable_state():
    conversation_id = create_conversation()

    try:
        with pytest.raises(ValueError):
            service.create_turn(
                conversation_id,
                {"unsupported": object()},
            )

    finally:
        cleanup_conversation(conversation_id)


def test_get_turn_returns_existing_turn():
    conversation_id = create_conversation()

    try:
        created = create_turn(conversation_id)

        result = service.get_turn(
            __import__("uuid").UUID(created["id"])
        )

        assert result is not None
        assert result["id"] == created["id"]

    finally:
        cleanup_conversation(conversation_id)


def test_get_turn_returns_none_for_unknown_id():
    assert service.get_turn(uuid4()) is None


def test_get_active_turn_returns_none_when_no_turn_exists():
    conversation_id = create_conversation()

    try:
        assert service.get_active_turn(conversation_id) is None

    finally:
        cleanup_conversation(conversation_id)


# ---------------------------------------------------------
# Execution state
# ---------------------------------------------------------


def test_save_execution_state():
    conversation_id = create_conversation()

    try:
        created = create_turn(conversation_id)
        turn_id = UUID(created["id"])

        updated_state = {
            "messages": [
                {"role": "user", "content": "Create a note"},
                {"role": "assistant", "content": None},
            ],
            "tool_calls": [
                {"id": "call-123", "name": "create_note"}
            ],
            "current_tool_index": 1,
        }

        assert service.save_execution_state(
            turn_id,
            updated_state,
        )

        result = service.get_turn(turn_id)

        assert result["execution_state"] == updated_state

    finally:
        cleanup_conversation(conversation_id)


def test_save_execution_state_returns_false_for_unknown_turn():
    assert service.save_execution_state(
        uuid4(),
        initial_state(),
    ) is False


def test_save_execution_state_rejects_completed_turn():
    conversation_id = create_conversation()

    try:
        created = create_turn(conversation_id)
        turn_id = UUID(created["id"])

        assert service.complete_turn(turn_id)

        with pytest.raises(InvalidAgentTurnStateError):
            service.save_execution_state(
                turn_id,
                initial_state(),
            )

    finally:
        cleanup_conversation(conversation_id)


# ---------------------------------------------------------
# Resume, completion, and failure
# ---------------------------------------------------------


def test_resume_turn():
    conversation_id = create_conversation()

    try:
        created = create_turn(conversation_id)
        turn_id = UUID(created["id"])

        # Simulate the approval workflow moving the turn to ready.
        from repositories.agent_turn_repository import (
            AgentTurnRepository,
        )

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

        assert service.resume_turn(turn_id)

        result = service.get_turn(turn_id)

        assert result["status"] == "running"

    finally:
        cleanup_conversation(conversation_id)


def test_resume_turn_rejects_turn_not_ready():
    conversation_id = create_conversation()

    try:
        created = create_turn(conversation_id)
        turn_id = UUID(created["id"])

        with pytest.raises(InvalidAgentTurnStateError):
            service.resume_turn(turn_id)

    finally:
        cleanup_conversation(conversation_id)


def test_resume_turn_returns_false_for_unknown_turn():
    assert service.resume_turn(uuid4()) is False


def test_complete_turn():
    conversation_id = create_conversation()

    try:
        created = create_turn(conversation_id)
        turn_id = UUID(created["id"])

        assert service.complete_turn(turn_id)

        result = service.get_turn(turn_id)

        assert result["status"] == "completed"
        assert service.get_active_turn(conversation_id) is None

    finally:
        cleanup_conversation(conversation_id)


def test_fail_turn():
    conversation_id = create_conversation()

    try:
        created = create_turn(conversation_id)
        turn_id = UUID(created["id"])

        assert service.fail_turn(turn_id)

        result = service.get_turn(turn_id)

        assert result["status"] == "failed"
        assert service.get_active_turn(conversation_id) is None

    finally:
        cleanup_conversation(conversation_id)


def test_complete_turn_rejects_invalid_status():
    conversation_id = create_conversation()

    try:
        created = create_turn(conversation_id)
        turn_id = UUID(created["id"])

        assert service.complete_turn(turn_id)

        with pytest.raises(InvalidAgentTurnStateError):
            service.complete_turn(turn_id)

    finally:
        cleanup_conversation(conversation_id)


def test_fail_turn_returns_false_for_unknown_turn():
    assert service.fail_turn(uuid4()) is False


# ---------------------------------------------------------
# Concurrent turn creation
# ---------------------------------------------------------


def test_concurrent_turn_creation_allows_only_one_active_turn():
    conversation_id = create_conversation()
    worker_count = 2
    barrier = Barrier(worker_count)

    def attempt_create():
        barrier.wait()

        try:
            return service.create_turn(
                conversation_id,
                initial_state(),
            )
        except ActiveAgentTurnError:
            return None

    try:
        with ThreadPoolExecutor(
            max_workers=worker_count
        ) as executor:
            results = list(
                executor.map(
                    lambda _: attempt_create(),
                    range(worker_count),
                )
            )

        successful_turns = [
            result for result in results
            if result is not None
        ]

        rejected_attempts = [
            result for result in results
            if result is None
        ]

        assert len(successful_turns) == 1
        assert len(rejected_attempts) == 1

        active_turn = service.get_active_turn(conversation_id)

        assert active_turn is not None
        assert active_turn["id"] == successful_turns[0]["id"]

    finally:
        cleanup_conversation(conversation_id)



from uuid import UUID

import pytest

from database.connection import SessionLocal
from database.models import AgentTurn, ConversationMessage
from services.agent_turn_service import (
    AgentTurnService,
    InvalidAgentTurnStateError,
)


def test_save_checkpoint_persists_messages_and_state(
    agent_turn_service,
    tracked_conversation_ids,
    create_tracked_conversation,
):
    conversation_id = create_tracked_conversation()
    turn = agent_turn_service.create_turn(
        conversation_id=UUID(conversation_id),
        execution_state={"round_number": 0},
    )
    turn_id = UUID(turn["id"])

    result = agent_turn_service.save_checkpoint(
        turn_id=turn_id,
        messages=[
            {"role": "assistant", "content": "Working on your request."},
            {"role": "tool", "content": '{"status": "success"}'},
        ],
        message_keys=[
            "assistant:round_0",
            "tool_result:call_123",
        ],
        execution_state={
            "round_number": 1,
            "current_tool_index": 1,
        },
    )

    assert result is not None
    assert len(result["persisted_message_ids"]) == 2

    saved_turn = agent_turn_service.get_turn(turn_id)

    assert saved_turn["execution_state"] == {
        "round_number": 1,
        "current_tool_index": 1,
    }

    with SessionLocal() as session:
        messages = (
            session.query(ConversationMessage)
            .filter(
                ConversationMessage.agent_turn_id == turn_id
            )
            .all()
        )

    assert len(messages) == 2


def test_save_checkpoint_is_idempotent(
    agent_turn_service,
    create_tracked_conversation,
):
    conversation_id = create_tracked_conversation()

    turn = agent_turn_service.create_turn(
        conversation_id=UUID(conversation_id),
        execution_state={"round_number": 0},
    )
    turn_id = UUID(turn["id"])

    checkpoint_arguments = {
        "turn_id": turn_id,
        "messages": [
            {"role": "tool", "content": '{"status": "success"}'}
        ],
        "message_keys": ["tool_result:call_123"],
        "execution_state": {"round_number": 1},
    }

    first = agent_turn_service.save_checkpoint(
        **checkpoint_arguments
    )

    second = agent_turn_service.save_checkpoint(
        **checkpoint_arguments
    )

    assert first["persisted_message_ids"] == second["persisted_message_ids"]

    with SessionLocal() as session:
        count = (
            session.query(ConversationMessage)
            .filter(
                ConversationMessage.agent_turn_id == turn_id
            )
            .count()
        )

    assert count == 1


def test_save_checkpoint_rejects_non_running_turn(
    agent_turn_service,
    create_tracked_conversation,
):
    conversation_id = create_tracked_conversation()

    turn = agent_turn_service.create_turn(
        conversation_id=UUID(conversation_id),
        execution_state={"round_number": 0},
    )
    turn_id = UUID(turn["id"])

    with SessionLocal() as session:
        with session.begin():
            session.query(AgentTurn).filter(
                AgentTurn.id == turn_id
            ).update({"status": "waiting_for_approval"})

    with pytest.raises(InvalidAgentTurnStateError):
        agent_turn_service.save_checkpoint(
            turn_id=turn_id,
            messages=[
                {"role": "assistant", "content": "Should not be saved"}
            ],
            message_keys=["assistant:round_0"],
            execution_state={"round_number": 1},
        )

    with SessionLocal() as session:
        count = (
            session.query(ConversationMessage)
            .filter(
                ConversationMessage.agent_turn_id == turn_id
            )
            .count()
        )

    assert count == 0


def test_save_checkpoint_rejects_mismatched_keys(
    agent_turn_service,
    create_tracked_conversation,
):
    conversation_id = create_tracked_conversation()

    turn = agent_turn_service.create_turn(
        conversation_id=UUID(conversation_id),
        execution_state={"round_number": 0},
    )

    with pytest.raises(ValueError):
        agent_turn_service.save_checkpoint(
            turn_id=UUID(turn["id"]),
            messages=[
                {"role": "assistant", "content": "First"},
                {"role": "tool", "content": "Second"},
            ],
            message_keys=["assistant:round_0"],
            execution_state={"round_number": 1},
        )


def test_save_checkpoint_rolls_back_messages_if_state_update_fails(
    agent_turn_service,
    create_tracked_conversation,
    monkeypatch,
):
    from repositories.agent_turn_repository import AgentTurnRepository

    conversation_id = create_tracked_conversation()

    turn = agent_turn_service.create_turn(
        conversation_id=UUID(conversation_id),
        execution_state={"round_number": 0},
    )
    turn_id = UUID(turn["id"])

    # Simulate a failure when updating the execution state.
    # This happens AFTER the message insertion in save_checkpoint().
    def fail_state_update(*args, **kwargs):
        return False

    monkeypatch.setattr(
        AgentTurnRepository,
        "update_execution_state",
        staticmethod(fail_state_update),
    )

    with pytest.raises(InvalidAgentTurnStateError):
        agent_turn_service.save_checkpoint(
            turn_id=turn_id,
            messages=[
                {"role": "assistant", "content": "Checkpoint test"}
            ],
            message_keys=["assistant:round_0"],
            execution_state={"round_number": 1},
        )

    # The message insertion must have been rolled back.
    with SessionLocal() as session:
        message_count = (
            session.query(ConversationMessage)
            .filter(
                ConversationMessage.agent_turn_id == turn_id
            )
            .count()
        )

    assert message_count == 0

    # The original execution state must remain unchanged.
    saved_turn = agent_turn_service.get_turn(turn_id)

    assert saved_turn["execution_state"] == {
        "round_number": 0
    }

def test_pause_for_retry_persists_waiting_state(
    agent_turn_service,
    create_tracked_conversation,
):
    conversation_id = create_tracked_conversation()

    turn = agent_turn_service.create_turn(
        conversation_id=UUID(conversation_id),
        execution_state=initial_state(),
    )
    turn_id = UUID(turn["id"])

    deadline = datetime.now(timezone.utc) + timedelta(seconds=60)

    assert agent_turn_service.pause_for_retry(
        turn_id,
        deadline,
    )

    saved = agent_turn_service.get_turn(turn_id)

    assert saved["status"] == "waiting_for_retry"
    assert saved["retry_after_at"] == deadline


def test_pause_for_retry_without_deadline(
    agent_turn_service,
    create_tracked_conversation,
):
    conversation_id = create_tracked_conversation()

    turn = agent_turn_service.create_turn(
        conversation_id=UUID(conversation_id),
        execution_state=initial_state(),
    )
    turn_id = UUID(turn["id"])

    assert agent_turn_service.pause_for_retry(turn_id)

    saved = agent_turn_service.get_turn(turn_id)

    assert saved["status"] == "waiting_for_retry"
    assert saved["retry_after_at"] is None


def test_waiting_for_retry_counts_as_active(
    agent_turn_service,
    create_tracked_conversation,
):
    conversation_id = create_tracked_conversation()

    turn = agent_turn_service.create_turn(
        conversation_id=UUID(conversation_id),
        execution_state=initial_state(),
    )
    turn_id = UUID(turn["id"])

    assert agent_turn_service.pause_for_retry(turn_id)

    active = agent_turn_service.get_active_turn(
        UUID(conversation_id)
    )

    assert active is not None
    assert active["id"] == str(turn_id)

    with pytest.raises(ActiveAgentTurnError):
        agent_turn_service.create_turn(
            UUID(conversation_id),
            initial_state(),
        )


def test_resume_after_retry_rejects_early_retry(
    agent_turn_service,
    create_tracked_conversation,
):
    from services.agent_turn_service import (
        AgentTurnRetryNotReadyError,
    )

    conversation_id = create_tracked_conversation()

    turn = agent_turn_service.create_turn(
        conversation_id=UUID(conversation_id),
        execution_state=initial_state(),
    )
    turn_id = UUID(turn["id"])

    deadline = datetime.now(timezone.utc) + timedelta(minutes=5)

    assert agent_turn_service.pause_for_retry(
        turn_id,
        deadline,
    )

    with pytest.raises(AgentTurnRetryNotReadyError):
        agent_turn_service.resume_after_retry(turn_id)

    saved = agent_turn_service.get_turn(turn_id)

    assert saved["status"] == "waiting_for_retry"


def test_resume_after_retry_clears_retry_deadline(
    agent_turn_service,
    create_tracked_conversation,
):
    conversation_id = create_tracked_conversation()

    turn = agent_turn_service.create_turn(
        conversation_id=UUID(conversation_id),
        execution_state=initial_state(),
    )
    turn_id = UUID(turn["id"])

    deadline = datetime.now(timezone.utc) - timedelta(seconds=1)

    assert agent_turn_service.pause_for_retry(
        turn_id,
        deadline,
    )

    assert agent_turn_service.resume_after_retry(turn_id)

    saved = agent_turn_service.get_turn(turn_id)

    assert saved["status"] == "running"
    assert saved["retry_after_at"] is None


def test_resume_after_retry_without_deadline(
    agent_turn_service,
    create_tracked_conversation,
):
    conversation_id = create_tracked_conversation()

    turn = agent_turn_service.create_turn(
        conversation_id=UUID(conversation_id),
        execution_state=initial_state(),
    )
    turn_id = UUID(turn["id"])

    assert agent_turn_service.pause_for_retry(turn_id)
    assert agent_turn_service.resume_after_retry(turn_id)

    saved = agent_turn_service.get_turn(turn_id)

    assert saved["status"] == "running"
    assert saved["retry_after_at"] is None


def test_pause_for_retry_rejects_non_running_turn(
    agent_turn_service,
    create_tracked_conversation,
):
    conversation_id = create_tracked_conversation()

    turn = agent_turn_service.create_turn(
        conversation_id=UUID(conversation_id),
        execution_state=initial_state(),
    )
    turn_id = UUID(turn["id"])

    assert agent_turn_service.complete_turn(turn_id)

    with pytest.raises(InvalidAgentTurnStateError):
        agent_turn_service.pause_for_retry(turn_id)


def test_resume_after_retry_rejects_wrong_state(
    agent_turn_service,
    create_tracked_conversation,
):
    conversation_id = create_tracked_conversation()

    turn = agent_turn_service.create_turn(
        conversation_id=UUID(conversation_id),
        execution_state=initial_state(),
    )
    turn_id = UUID(turn["id"])

    with pytest.raises(InvalidAgentTurnStateError):
        agent_turn_service.resume_after_retry(turn_id)


def test_pause_for_retry_rejects_naive_datetime(
    agent_turn_service,
    create_tracked_conversation,
):
    conversation_id = create_tracked_conversation()

    turn = agent_turn_service.create_turn(
        conversation_id=UUID(conversation_id),
        execution_state=initial_state(),
    )
    turn_id = UUID(turn["id"])

    naive_deadline = datetime.now()

    with pytest.raises(ValueError):
        agent_turn_service.pause_for_retry(
            turn_id,
            naive_deadline,
        )


def test_pause_for_retry_returns_false_for_unknown_turn(
    agent_turn_service,
):
    assert agent_turn_service.pause_for_retry(uuid4()) is False


def test_resume_after_retry_returns_false_for_unknown_turn(
    agent_turn_service,
):
    assert agent_turn_service.resume_after_retry(uuid4()) is False