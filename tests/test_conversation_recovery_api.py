
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.dependencies.chat import get_agent_execution_service
from api.routes import conversations as conversations_route
from api.routes.conversations import router
from services.agent_execution_service import AgentExecutionService


class FakeTurnService:
    def __init__(self, active_turn=None):
        self.active_turn = active_turn
        self.get_active_calls = 0

    def get_active_turn(self, conversation_id):
        self.get_active_calls += 1
        return self.active_turn


class FakeExecutionService:
    def __init__(self, active_turn=None, recovery_result=None):
        self.turn_service = FakeTurnService(active_turn)
        self.recovery_result = recovery_result
        self.recovered_turn_ids = []

    def recover_turn(self, turn_id):
        self.recovered_turn_ids.append(turn_id)

        if isinstance(self.recovery_result, Exception):
            raise self.recovery_result

        return self.recovery_result


@pytest.fixture
def conversation_id():
    return uuid4()


@pytest.fixture
def app(monkeypatch, conversation_id):
    application = FastAPI()
    application.include_router(router)

    monkeypatch.setattr(
        conversations_route.conversation_service,
        "get_conversation",
        lambda requested_id: (
            {"id": str(conversation_id)}
            if requested_id == conversation_id
            else None
        ),
    )

    yield application

    application.dependency_overrides.clear()


@pytest.fixture
def client(app):
    return TestClient(app)


def install_execution_service(app, service):
    app.dependency_overrides[
        get_agent_execution_service
    ] = lambda: service


def make_active_turn(conversation_id):
    return {
        "id": str(uuid4()),
        "conversation_id": str(conversation_id),
        "status": "running",
        "execution_state": {},
    }


def test_recovery_returns_no_active_turn(
    app,
    client,
    conversation_id,
):
    service = FakeExecutionService(active_turn=None)
    install_execution_service(app, service)

    response = client.post(
        f"/api/conversations/{conversation_id}/recover"
    )

    assert response.status_code == 200
    assert response.json() == {
        "conversation_id": str(conversation_id),
        "turn_id": None,
        "status": "no_active_turn",
        "reply": None,
        "approval": None,
    }

    assert service.turn_service.get_active_calls == 1
    assert service.recovered_turn_ids == []


def test_recovery_returns_completed_turn(
    app,
    client,
    conversation_id,
):
    turn = make_active_turn(conversation_id)

    service = FakeExecutionService(
        active_turn=turn,
        recovery_result={
            "status": "completed",
            "turn_id": turn["id"],
            "reply": "Your notes have been updated.",
        },
    )
    install_execution_service(app, service)

    response = client.post(
        f"/api/conversations/{conversation_id}/recover"
    )

    assert response.status_code == 200
    assert response.json() == {
        "conversation_id": str(conversation_id),
        "turn_id": turn["id"],
        "status": "completed",
        "reply": "Your notes have been updated.",
        "approval": None,
    }

    assert service.recovered_turn_ids == [
        __import__("uuid").UUID(turn["id"])
    ]


def test_recovery_returns_pending_approval(
    app,
    client,
    conversation_id,
):
    turn = make_active_turn(conversation_id)

    approval_id = uuid4()
    now = datetime.now(timezone.utc)

    approval = {
        "id": approval_id,
        "agent_turn_id": turn["id"],
        "idempotency_key": "tool-call-123",
        "tool_name": "delete_note",
        "arguments": {"note_id": str(uuid4())},
        "decision": "pending",
        "created_at": now,
        "decided_at": None,
    }

    service = FakeExecutionService(
        active_turn=turn,
        recovery_result={
            "status": "approval_required",
            "turn_id": turn["id"],
            "approval": approval,
        },
    )
    install_execution_service(app, service)

    response = client.post(
        f"/api/conversations/{conversation_id}/recover"
    )

    assert response.status_code == 200

    body = response.json()

    assert body["status"] == "approval_required"
    assert body["turn_id"] == turn["id"]
    assert body["approval"]["id"] == str(approval_id)
    assert body["approval"]["decision"] == "pending"


def test_recovery_rejects_nonexistent_conversation(
    app,
    client,
):
    missing_id = uuid4()

    response = client.post(
        f"/api/conversations/{missing_id}/recover"
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Conversation not found."


def test_recovery_rejects_unsupported_result_status(
    app,
    client,
    conversation_id,
):
    turn = make_active_turn(conversation_id)

    service = FakeExecutionService(
        active_turn=turn,
        recovery_result={
            "status": "failed",
            "turn_id": turn["id"],
        },
    )
    install_execution_service(app, service)

    response = client.post(
        f"/api/conversations/{conversation_id}/recover"
    )

    assert response.status_code == 502
    assert response.json()["detail"] == (
        "Recovery returned an unsupported agent-turn state."
    )


def test_recovery_does_not_resume_if_active_turn_changes(
    app,
    client,
    conversation_id,
):
    first_turn = make_active_turn(conversation_id)
    second_turn = make_active_turn(conversation_id)

    service = FakeExecutionService(
        active_turn=first_turn,
        recovery_result={
            "status": "completed",
            "turn_id": first_turn["id"],
            "reply": "Completed",
        },
    )

    # First lookup returns the first turn; the second lookup returns
    # a different active turn, simulating a concurrent state change.
    turns = iter([first_turn, second_turn])

    service.turn_service.get_active_turn = (
        lambda requested_id: next(turns)
    )

    install_execution_service(app, service)

    response = client.post(
        f"/api/conversations/{conversation_id}/recover"
    )

    assert response.status_code == 409
    assert service.recovered_turn_ids == []
