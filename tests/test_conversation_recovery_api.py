
from datetime import datetime, timezone
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.dependencies.chat import get_agent_execution_service
from api.dependencies.auth import get_current_user
from api.routes import conversations as conversations_route
from api.routes.conversations import router
from services.agent_turn_service import InvalidAgentTurnStateError


class FakeTurnService:
    def __init__(self, active_turn=None):
        self.active_turn = active_turn
        self.get_active_calls = 0
        self.get_turn_calls = []

    def get_active_turn(self, conversation_id, **kwargs):
        self.get_active_calls += 1
        return self.active_turn

    def get_turn(self, turn_id, **kwargs):
        self.get_turn_calls.append(turn_id)

        if (
            self.active_turn is not None
            and self.active_turn["id"] == str(turn_id)
        ):
            return self.active_turn

        return None

class FakeExecutionService:
    def __init__(
        self,
        active_turn=None,
        recovery_result=None,
        retry_result=None,
    ):
        self.turn_service = FakeTurnService(active_turn)

        self.recovery_result = recovery_result
        self.retry_result = retry_result

        self.recovered_turn_ids = []
        self.retried_turn_ids = []

    def recover_turn(self, turn_id):
        self.recovered_turn_ids.append(turn_id)

        if isinstance(self.recovery_result, Exception):
            raise self.recovery_result

        return self.recovery_result

    def retry_turn(self, turn_id):
        self.retried_turn_ids.append(turn_id)

        if isinstance(self.retry_result, Exception):
            raise self.retry_result

        return self.retry_result


@pytest.fixture
def conversation_id():
    return uuid4()


@pytest.fixture
def app(monkeypatch, conversation_id, isolated_test_tenant):
    application = FastAPI()
    application.include_router(router)

    async def fake_current_user():
        return {"id": isolated_test_tenant, "email": "api-test@example.test",
                "full_name": "API Test", "role": "user"}
    application.dependency_overrides[get_current_user] = fake_current_user

    monkeypatch.setattr(
        conversations_route.conversation_service,
        "get_conversation",
        lambda requested_id=None, **kwargs: (
            {"id": str(conversation_id)}
            if kwargs.get("conversation_id", requested_id) == conversation_id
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


def make_active_turn(
    conversation_id,
    status="running",
):
    return {
        "id": str(uuid4()),
        "conversation_id": str(conversation_id),
        "status": status,
        "execution_state": {},
        "retry_after_at": None,
    }


# ---------------------------------------------------------
# Recovery endpoint tests
# ---------------------------------------------------------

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
        "retry_after_at": None,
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
        "retry_after_at": None,
    }

    assert service.recovered_turn_ids == [
        UUID(turn["id"])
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


def test_recovery_returns_waiting_for_retry(
    app,
    client,
    conversation_id,
):
    turn = make_active_turn(
        conversation_id,
        status="waiting_for_retry",
    )

    retry_after_at = datetime(
        2026, 11, 29, 23, 30, 0, tzinfo=timezone.utc
    )

    # Simulate the timestamp already persisted in PostgreSQL.
    turn["retry_after_at"] = retry_after_at

    service = FakeExecutionService(
        active_turn=turn,
        recovery_result={
            # Deliberately omit retry_after_at here.
            # The route must retrieve it from the persisted turn.
            "status": "waiting_for_retry",
            "turn_id": turn["id"],
        },
    )
    install_execution_service(app, service)

    response = client.post(
        f"/api/conversations/{conversation_id}/recover"
    )

    assert response.status_code == 200

    body = response.json()

    assert body["status"] == "waiting_for_retry"
    assert body["turn_id"] == turn["id"]

    assert body["retry_after_at"] == (
        retry_after_at.isoformat().replace("+00:00", "Z")
    ) or body["retry_after_at"] == retry_after_at.isoformat()

    # Confirm the route retrieved the persisted turn.
    assert service.turn_service.get_turn_calls == [
        UUID(turn["id"])
    ]

    # Recovery must not initiate an explicit retry.
    assert service.retried_turn_ids == []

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

    turns = iter([first_turn, second_turn])

    service.turn_service.get_active_turn = (
        lambda requested_id=None, **kwargs: next(turns)
    )

    install_execution_service(app, service)

    response = client.post(
        f"/api/conversations/{conversation_id}/recover"
    )

    assert response.status_code == 409
    assert service.recovered_turn_ids == []


# ---------------------------------------------------------
# Explicit retry endpoint tests
# ---------------------------------------------------------

def test_retry_returns_completed_turn(
    app,
    client,
    conversation_id,
):
    turn = make_active_turn(
        conversation_id,
        status="waiting_for_retry",
    )

    service = FakeExecutionService(
        active_turn=turn,
        retry_result={
            "status": "completed",
            "turn_id": turn["id"],
            "reply": "Your request has now been completed.",
        },
    )
    install_execution_service(app, service)

    response = client.post(
        f"/api/conversations/{conversation_id}/retry"
    )

    assert response.status_code == 200
    assert response.json() == {
        "conversation_id": str(conversation_id),
        "turn_id": turn["id"],
        "status": "completed",
        "reply": "Your request has now been completed.",
        "approval": None,
        "retry_after_at": None,
    }

    assert service.retried_turn_ids == [
        UUID(turn["id"])
    ]

    assert service.recovered_turn_ids == []


def test_retry_returns_approval_required(
    app,
    client,
    conversation_id,
):
    turn = make_active_turn(
        conversation_id,
        status="waiting_for_retry",
    )

    approval_id = uuid4()
    now = datetime.now(timezone.utc)

    approval = {
        "id": approval_id,
        "agent_turn_id": turn["id"],
        "idempotency_key": "tool-call-456",
        "tool_name": "delete_note",
        "arguments": {"note_id": str(uuid4())},
        "decision": "pending",
        "created_at": now,
        "decided_at": None,
    }

    service = FakeExecutionService(
        active_turn=turn,
        retry_result={
            "status": "approval_required",
            "turn_id": turn["id"],
            "approval": approval,
        },
    )
    install_execution_service(app, service)

    response = client.post(
        f"/api/conversations/{conversation_id}/retry"
    )

    assert response.status_code == 200

    body = response.json()

    assert body["status"] == "approval_required"
    assert body["turn_id"] == turn["id"]
    assert body["approval"]["id"] == str(approval_id)

    assert service.retried_turn_ids == [
        UUID(turn["id"])
    ]


def test_retry_returns_waiting_for_retry(
    app,
    client,
    conversation_id,
):
    turn = make_active_turn(
        conversation_id,
        status="waiting_for_retry",
    )

    retry_after_at = datetime.now(timezone.utc)

    service = FakeExecutionService(
        active_turn=turn,
        retry_result={
            "status": "waiting_for_retry",
            "turn_id": turn["id"],
            "retry_after_at": retry_after_at,
        },
    )
    install_execution_service(app, service)

    response = client.post(
        f"/api/conversations/{conversation_id}/retry"
    )

    assert response.status_code == 200

    body = response.json()

    assert body["status"] == "waiting_for_retry"
    assert body["turn_id"] == turn["id"]
    assert body["retry_after_at"] is not None


def test_retry_rejects_nonexistent_conversation(
    app,
    client,
):
    missing_id = uuid4()

    response = client.post(
        f"/api/conversations/{missing_id}/retry"
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Conversation not found."


def test_retry_rejects_when_no_active_turn_exists(
    app,
    client,
    conversation_id,
):
    service = FakeExecutionService(active_turn=None)
    install_execution_service(app, service)

    response = client.post(
        f"/api/conversations/{conversation_id}/retry"
    )

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "There is no active agent turn to retry."
    )

    assert service.retried_turn_ids == []


def test_retry_rejects_turn_not_waiting_for_retry(
    app,
    client,
    conversation_id,
):
    turn = make_active_turn(
        conversation_id,
        status="running",
    )

    service = FakeExecutionService(active_turn=turn)
    install_execution_service(app, service)

    response = client.post(
        f"/api/conversations/{conversation_id}/retry"
    )

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "The agent turn is not currently waiting for retry."
    )

    assert service.retried_turn_ids == []


def test_retry_rejects_if_active_turn_changes(
    app,
    client,
    conversation_id,
):
    first_turn = make_active_turn(
        conversation_id,
        status="waiting_for_retry",
    )

    second_turn = make_active_turn(
        conversation_id,
        status="waiting_for_retry",
    )

    service = FakeExecutionService(active_turn=first_turn)

    turns = iter([first_turn, second_turn])

    service.turn_service.get_active_turn = (
        lambda requested_id=None, **kwargs: next(turns)
    )

    install_execution_service(app, service)

    response = client.post(
        f"/api/conversations/{conversation_id}/retry"
    )

    assert response.status_code == 409
    assert service.retried_turn_ids == []


def test_retry_handles_invalid_agent_turn_state(
    app,
    client,
    conversation_id,
):
    turn = make_active_turn(
        conversation_id,
        status="waiting_for_retry",
    )

    service = FakeExecutionService(
        active_turn=turn,
        retry_result=InvalidAgentTurnStateError(
            "The retry deadline has not elapsed."
        ),
    )
    install_execution_service(app, service)

    response = client.post(
        f"/api/conversations/{conversation_id}/retry"
    )

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "The retry deadline has not elapsed."
    )

    assert service.retried_turn_ids == [
        UUID(turn["id"])
    ]
