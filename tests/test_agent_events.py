
from uuid import UUID, uuid4

import pytest
from sqlalchemy import delete, select, func

from database.connection import SessionLocal
from database.models import AgentEvent
from services.agent_event_service import AgentEventService
from services.agent_turn_service import AgentTurnService
from services.conversation_service import ConversationService

from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.dependencies.chat import get_agent_execution_service
from api.dependencies.auth import get_current_user
from api.routes import activity as activity_route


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



# ---------------------------------------------------------
# Activity API tests
# ---------------------------------------------------------


class FakeActivityService:
    """Fake event service for testing the Activity API layer."""

    def __init__(self):
        self.calls = []

    @staticmethod
    def make_event(
        event_type="tool_execution_completed",
        conversation_id=None,
        agent_turn_id=None,
    ):
        return {
            "id": str(uuid4()),
            "event_id": str(uuid4()),
            "agent_turn_id": (
                str(agent_turn_id) if agent_turn_id else None
            ),
            "conversation_id": (
                str(conversation_id) if conversation_id else None
            ),
            "event_type": event_type,
            "event_status": "success",
            "tool_name": "notes.create",
            "tool_call_id": "call_123",
            "event_data": {"note_id": "note-123"},
            "duration_ms": 125,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

    def list_recent_events(self, limit=100, offset=0, **kwargs):
        self.calls.append(("recent", limit, offset))

        return {
            "events": [
                self.make_event("tool_execution_completed"),
                self.make_event("turn_completed"),
            ],
            "total": 2,
            "limit": limit,
            "offset": offset,
        }

    def list_conversation_events(
        self,
        conversation_id,
        limit=100,
        offset=0,
        **kwargs,
    ):
        self.calls.append(
            ("conversation", conversation_id, limit, offset)
        )

        return {
            "events": [
                self.make_event(
                    conversation_id=conversation_id
                )
            ],
            "total": 1,
            "limit": limit,
            "offset": offset,
        }

    def list_turn_events(
        self,
        agent_turn_id,
        limit=100,
        offset=0,
        **kwargs,
    ):
        self.calls.append(
            ("turn", agent_turn_id, limit, offset)
        )

        return {
            "events": [
                self.make_event(
                    agent_turn_id=agent_turn_id
                )
            ],
            "total": 1,
            "limit": limit,
            "offset": offset,
        }


class FakeActivityTurnService:
    def __init__(self, turn_id):
        self.turn_id = turn_id
        self.get_turn_calls = []

    def get_turn(self, requested_id=None, **kwargs):
        requested_id = kwargs.get("turn_id", requested_id)
        self.get_turn_calls.append(requested_id)

        if requested_id == self.turn_id:
            return {"id": str(self.turn_id)}

        return None


@pytest.fixture
def activity_api_context(monkeypatch):
    conversation_id = uuid4()
    turn_id = uuid4()

    event_service = FakeActivityService()
    turn_service = FakeActivityTurnService(turn_id)

    execution_service = SimpleNamespace(
        turn_service=turn_service
    )

    application = FastAPI()
    application.include_router(activity_route.router)

    async def fake_current_user():
        return {"id": uuid4(), "email": "activity@example.test",
                "full_name": "Activity Test", "role": "user"}
    application.dependency_overrides[get_current_user] = fake_current_user

    monkeypatch.setattr(
        activity_route,
        "agent_event_service",
        event_service,
    )

    monkeypatch.setattr(
        activity_route.conversation_service,
        "get_conversation",
        lambda requested_id=None, **kwargs: (
            {"id": str(conversation_id)}
            if kwargs.get("conversation_id", requested_id) == conversation_id
            else None
        ),
    )

    application.dependency_overrides[
        get_agent_execution_service
    ] = lambda: execution_service

    with TestClient(application) as client:
        yield {
            "client": client,
            "conversation_id": conversation_id,
            "turn_id": turn_id,
            "event_service": event_service,
            "turn_service": turn_service,
        }

    application.dependency_overrides.clear()


def test_global_activity_endpoint(activity_api_context):
    context = activity_api_context

    response = context["client"].get("/api/activity")

    assert response.status_code == 200

    body = response.json()

    assert body["total"] == 2
    assert body["limit"] == 50
    assert body["offset"] == 0
    assert len(body["events"]) == 2

    assert body["events"][0]["event_type"] == (
        "tool_execution_completed"
    )
    assert body["events"][1]["event_type"] == "turn_completed"

    assert context["event_service"].calls == [
        ("recent", 50, 0)
    ]


def test_global_activity_supports_pagination(activity_api_context):
    context = activity_api_context

    response = context["client"].get(
        "/api/activity?limit=10&offset=20"
    )

    assert response.status_code == 200

    body = response.json()

    assert body["limit"] == 10
    assert body["offset"] == 20

    assert context["event_service"].calls == [
        ("recent", 10, 20)
    ]


def test_conversation_activity_endpoint(activity_api_context):
    context = activity_api_context
    conversation_id = context["conversation_id"]

    response = context["client"].get(
        f"/api/conversations/{conversation_id}/activity"
    )

    assert response.status_code == 200

    body = response.json()

    assert body["total"] == 1
    assert body["limit"] == 50
    assert body["offset"] == 0
    assert body["events"][0]["conversation_id"] == str(
        conversation_id
    )

    assert context["event_service"].calls == [
        ("conversation", conversation_id, 50, 0)
    ]


def test_conversation_activity_supports_pagination(
    activity_api_context,
):
    context = activity_api_context
    conversation_id = context["conversation_id"]

    response = context["client"].get(
        f"/api/conversations/{conversation_id}/activity"
        "?limit=5&offset=10"
    )

    assert response.status_code == 200

    body = response.json()

    assert body["limit"] == 5
    assert body["offset"] == 10

    assert context["event_service"].calls == [
        ("conversation", conversation_id, 5, 10)
    ]


def test_conversation_activity_returns_404_for_missing_conversation(
    activity_api_context,
):
    context = activity_api_context
    missing_id = uuid4()

    response = context["client"].get(
        f"/api/conversations/{missing_id}/activity"
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Conversation not found."

    # Event retrieval must not happen for a missing conversation.
    assert context["event_service"].calls == []


def test_agent_turn_activity_endpoint(activity_api_context):
    context = activity_api_context
    turn_id = context["turn_id"]

    response = context["client"].get(
        f"/api/agent-turns/{turn_id}/activity"
    )

    assert response.status_code == 200

    body = response.json()

    assert body["total"] == 1
    assert body["limit"] == 50
    assert body["offset"] == 0
    assert body["events"][0]["agent_turn_id"] == str(turn_id)

    assert context["turn_service"].get_turn_calls == [turn_id]

    assert context["event_service"].calls == [
        ("turn", turn_id, 50, 0)
    ]


def test_agent_turn_activity_supports_pagination(
    activity_api_context,
):
    context = activity_api_context
    turn_id = context["turn_id"]

    response = context["client"].get(
        f"/api/agent-turns/{turn_id}/activity"
        "?limit=10&offset=15"
    )

    assert response.status_code == 200

    body = response.json()

    assert body["limit"] == 10
    assert body["offset"] == 15

    assert context["event_service"].calls == [
        ("turn", turn_id, 10, 15)
    ]


def test_agent_turn_activity_returns_404_for_missing_turn(
    activity_api_context,
):
    context = activity_api_context
    missing_id = uuid4()

    response = context["client"].get(
        f"/api/agent-turns/{missing_id}/activity"
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Agent turn not found."

    # Event retrieval must not happen for a missing turn.
    assert context["event_service"].calls == []


@pytest.mark.parametrize(
    "query",
    [
        "?limit=0",
        "?limit=101",
        "?offset=-1",
    ],
)
def test_global_activity_rejects_invalid_pagination(
    activity_api_context,
    query,
):
    response = activity_api_context["client"].get(
        f"/api/activity{query}"
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    "query",
    [
        "?limit=0",
        "?limit=101",
        "?offset=-1",
    ],
)
def test_conversation_activity_rejects_invalid_pagination(
    activity_api_context,
    query,
):
    conversation_id = activity_api_context["conversation_id"]

    response = activity_api_context["client"].get(
        f"/api/conversations/{conversation_id}/activity{query}"
    )

    assert response.status_code == 422


@pytest.mark.parametrize(
    "query",
    [
        "?limit=0",
        "?limit=101",
        "?offset=-1",
    ],
)
def test_agent_turn_activity_rejects_invalid_pagination(
    activity_api_context,
    query,
):
    turn_id = activity_api_context["turn_id"]

    response = activity_api_context["client"].get(
        f"/api/agent-turns/{turn_id}/activity{query}"
    )

    assert response.status_code == 422
