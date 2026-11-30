
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, select, func

from database.connection import SessionLocal
from database.models import AgentEvent
from services.agent_event_service import AgentEventService
from services.agent_turn_service import AgentTurnService
from services.conversation_service import ConversationService


@pytest.fixture
def activity_context():
    conversation_service = ConversationService()
    turn_service = AgentTurnService()
    event_service = AgentEventService(session_factory=SessionLocal)

    conversation = conversation_service.create_conversation(
        "Agent event tests"
    )
    conversation_id = UUID(conversation["id"])

    turn = turn_service.create_turn(
        conversation_id=conversation_id,
        execution_state={
            "round_number": 0,
            "current_tool_index": 0,
        },
    )
    turn_id = UUID(turn["id"])

    event_ids = []

    yield {
        "service": event_service,
        "conversation_id": conversation_id,
        "turn_id": turn_id,
        "event_ids": event_ids,
    }

    # Events survive conversation deletion because their foreign keys
    # use ON DELETE SET NULL. Explicitly remove test-created events.
    with SessionLocal() as session:
        with session.begin():
            if event_ids:
                session.execute(
                    delete(AgentEvent).where(
                        AgentEvent.event_id.in_(event_ids)
                    )
                )

    conversation_service.delete_conversation(conversation_id)


def record_test_event(context, **kwargs):
    """Record an event and track its ID for test cleanup."""

    result = context["service"].record_event(**kwargs)

    context["event_ids"].append(UUID(result["event_id"]))

    return result


# ---------------------------------------------------------
# Event recording and idempotency
# ---------------------------------------------------------


def test_record_event_persists_event(activity_context):
    context = activity_context

    result = record_test_event(
        context,
        event_type="tool_execution_completed",
        agent_turn_id=context["turn_id"],
        conversation_id=context["conversation_id"],
        event_status="success",
        tool_name="notes.create",
        tool_call_id="call_123",
        event_data={"note_id": "note-123"},
        duration_ms=125,
    )

    assert result["created"] is True
    assert result["event_type"] == "tool_execution_completed"
    assert result["event_status"] == "success"
    assert result["tool_name"] == "notes.create"
    assert result["tool_call_id"] == "call_123"
    assert result["event_data"] == {"note_id": "note-123"}
    assert result["duration_ms"] == 125
    assert result["agent_turn_id"] == str(context["turn_id"])
    assert result["conversation_id"] == str(
        context["conversation_id"]
    )
    assert result["created_at"]


def test_record_event_is_idempotent(activity_context):
    context = activity_context
    event_id = uuid4()

    first = record_test_event(
        context,
        event_id=event_id,
        event_type="tool_execution_started",
        agent_turn_id=context["turn_id"],
        conversation_id=context["conversation_id"],
        tool_name="notes.create",
        event_data={"attempt": 1},
    )

    second = context["service"].record_event(
        event_id=event_id,
        event_type="tool_execution_completed",
        agent_turn_id=context["turn_id"],
        conversation_id=context["conversation_id"],
        event_status="success",
        tool_name="notes.create",
        event_data={"attempt": 2},
    )

    assert first["created"] is True
    assert second["created"] is False

    # The original event must not be overwritten by a duplicate.
    assert second["event_id"] == first["event_id"]
    assert second["id"] == first["id"]
    assert second["event_type"] == "tool_execution_started"
    assert second["event_data"] == {"attempt": 1}

    with SessionLocal() as session:
        count = session.scalar(
            select(func.count())
            .select_from(AgentEvent)
            .where(AgentEvent.event_id == event_id)
        )

    assert count == 1


# ---------------------------------------------------------
# Validation
# ---------------------------------------------------------


def test_record_event_rejects_invalid_event_type(activity_context):
    with pytest.raises(ValueError, match="Unsupported event type"):
        activity_context["service"].record_event(
            event_type="unknown_event"
        )


def test_record_event_rejects_non_json_serializable_data(
    activity_context,
):
    with pytest.raises(
        ValueError,
        match="cannot be stored as JSON",
    ):
        activity_context["service"].record_event(
            event_type="turn_started",
            event_data={"unsupported": object()},
        )


# ---------------------------------------------------------
# Event retrieval and pagination
# ---------------------------------------------------------


def test_list_events_by_turn_and_conversation(activity_context):
    context = activity_context

    event_types = [
        "turn_started",
        "llm_request_started",
        "llm_response_received",
    ]

    for event_type in event_types:
        record_test_event(
            context,
            event_type=event_type,
            agent_turn_id=context["turn_id"],
            conversation_id=context["conversation_id"],
        )

    first_page = context["service"].list_turn_events(
        agent_turn_id=context["turn_id"],
        limit=2,
        offset=0,
    )

    second_page = context["service"].list_turn_events(
        agent_turn_id=context["turn_id"],
        limit=2,
        offset=2,
    )

    assert first_page["total"] == 3
    assert len(first_page["events"]) == 2
    assert first_page["limit"] == 2
    assert first_page["offset"] == 0

    assert second_page["total"] == 3
    assert len(second_page["events"]) == 1

    conversation_events = (
        context["service"].list_conversation_events(
            conversation_id=context["conversation_id"],
            limit=100,
            offset=0,
        )
    )

    assert conversation_events["total"] == 3

    retrieved_types = {
        event["event_type"]
        for event in conversation_events["events"]
    }

    assert retrieved_types == set(event_types)
