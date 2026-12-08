
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

import api.main as app_module
import api.routes.chat as chat_api
import api.routes.approvals as approvals_api
from api.dependencies.auth import get_current_user

from api.dependencies.chat import get_agent_execution_service
from services.approval_service import ApprovalAlreadyDecidedError
from services.agent_turn_service import ActiveAgentTurnError


class FakeConversationService:
    def __init__(self):
        self.conversations = {}

    def create_conversation(self, title="New conversation", **kwargs):
        conversation_id = uuid4()

        conversation = {
            "id": str(conversation_id),
            "messages": [],
        }

        self.conversations[conversation_id] = conversation

        return conversation

    def get_conversation(self, conversation_id, **kwargs):
        return self.conversations.get(
            UUID(str(conversation_id))
        )


class FakeApprovalService:
    def __init__(self):
        self.approvals = {}

    def add(self, approval):
        self.approvals[UUID(approval["id"])] = approval
        return approval

    def get_approval(self, approval_id, **kwargs):
        return self.approvals.get(UUID(str(approval_id)))

    def list_pending(self, agent_turn_id=None, **kwargs):
        approvals = [
            approval
            for approval in self.approvals.values()
            if approval["decision"] == "pending"
        ]

        if agent_turn_id is not None:
            approvals = [
                approval
                for approval in approvals
                if approval["agent_turn_id"] == str(agent_turn_id)
            ]

        return approvals


class FakeTurnService:
    def __init__(self):
        self.turns = {}

    def get_turn(self, turn_id, **kwargs):
        return self.turns.get(UUID(str(turn_id)))


class FakeAgentExecutionService:
    def __init__(self, approval_service):
        self.approval_service = approval_service
        self.turn_service = FakeTurnService()

        self.next_status = "completed"
        self.start_result = None
        self.start_arguments = None

    def start_turn(
        self,
        conversation_id,
        user_message,
        prior_messages=None,
    ):
        self.start_arguments = {
            "conversation_id": conversation_id,
            "user_message": user_message,
            "prior_messages": prior_messages,
        }

        if self.next_status == "active_error":
            raise ActiveAgentTurnError(
                "An active turn already exists."
            )

        turn_id = uuid4()

        state = {
            "messages": [
                *(prior_messages or []),
                {
                    "role": "user",
                    "content": user_message,
                },
            ]
        }

        if self.next_status == "completed":
            state["messages"].append({
                "role": "assistant",
                "content": "Hello from the assistant.",
            })

            self.turn_service.turns[turn_id] = {
                "id": str(turn_id),
                "status": "completed",
                "execution_state": state,
            }

            result = {
                "status": "completed",
                "turn_id": str(turn_id),
                "reply": "Hello from the assistant.",
            }

        elif self.next_status == "approval_required":
            approval_id = uuid4()

            approval = {
                "id": str(approval_id),
                "agent_turn_id": str(turn_id),
                "idempotency_key": "tool-call-123",
                "tool_name": "notes:delete",
                "arguments": {"note_id": str(uuid4())},
                "decision": "pending",
                "created_at": "2026-11-28T10:00:00+00:00",
                "decided_at": None,
            }

            self.approval_service.add(approval)

            self.turn_service.turns[turn_id] = {
                "id": str(turn_id),
                "status": "waiting_for_approval",
                "execution_state": state,
            }

            result = {
                "status": "approval_required",
                "turn_id": str(turn_id),
                "approval": approval,
            }

        else:
            raise AssertionError("Unexpected fake execution status.")

        self.start_result = result
        return result

    def decide_approval(self, approval_id, decision):
        approval = self.approval_service.get_approval(
            approval_id
        )

        if approval is None:
            from services.approval_service import ApprovalNotFoundError
            raise ApprovalNotFoundError()

        if approval["decision"] != "pending":
            raise ApprovalAlreadyDecidedError()

        approval["decision"] = decision
        approval["decided_at"] = "2026-11-28T10:01:00+00:00"

        turn_id = UUID(approval["agent_turn_id"])
        self.turn_service.turns[turn_id]["status"] = "ready"

        return approval

    def resume_after_approval(self, approval_id):
        approval = self.approval_service.get_approval(
            approval_id
        )

        turn_id = UUID(approval["agent_turn_id"])
        turn = self.turn_service.turns[turn_id]

        turn["status"] = "completed"
        turn["execution_state"]["messages"].append({
            "role": "assistant",
            "content": "The approved operation was processed.",
        })

        return {
            "status": "completed",
            "turn_id": str(turn_id),
            "reply": "The approved operation was processed.",
        }


@pytest.fixture
def fake_conversation_service(monkeypatch):
    service = FakeConversationService()

    monkeypatch.setattr(
        chat_api,
        "conversation_service",
        service,
    )

    return service


@pytest.fixture
def fake_approval_service():
    return FakeApprovalService()


@pytest.fixture
def fake_execution_service(fake_approval_service):
    return FakeAgentExecutionService(
        fake_approval_service
    )


@pytest.fixture
def client(
    fake_conversation_service,
    fake_approval_service,
    fake_execution_service,
):
    app_module.app.dependency_overrides[
        get_agent_execution_service
    ] = lambda: fake_execution_service

    app_module.app.dependency_overrides[
        approvals_api.get_approval_service
    ] = lambda: fake_approval_service

    async def fake_current_user():
        return {"id": uuid4(), "email": "api-test@example.test",
                "full_name": "API Test", "role": "user"}
    app_module.app.dependency_overrides[get_current_user] = fake_current_user

    with TestClient(app_module.app) as test_client:
        yield test_client

    app_module.app.dependency_overrides.clear()


def test_chat_returns_completed_response(
    client,
    fake_conversation_service,
    fake_execution_service,
):
    conversation = fake_conversation_service.create_conversation()
    conversation_id = UUID(conversation["id"])

    conversation["messages"].append({
        "message_data": {
            "role": "user",
            "content": "Earlier question",
        }
    })

    response = client.post(
        "/api/chat",
        json={
            "message": "Hello, assistant!",
            "conversation_id": str(conversation_id),
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["conversation_id"] == str(conversation_id)
    assert data["status"] == "completed"
    assert data["reply"] == "Hello from the assistant."
    assert data["turn_id"]

    assert fake_execution_service.start_arguments[
        "prior_messages"
    ] == [
        {
            "role": "user",
            "content": "Earlier question",
        }
    ]


def test_chat_creates_new_conversation(
    client,
    fake_conversation_service,
):
    response = client.post(
        "/api/chat",
        json={
            "message": "Start a conversation.",
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["conversation_id"]
    assert data["status"] == "completed"

    conversation = fake_conversation_service.get_conversation(
        data["conversation_id"]
    )

    assert conversation is not None


def test_chat_returns_approval_required(
    client,
    fake_conversation_service,
    fake_execution_service,
):
    conversation = fake_conversation_service.create_conversation()

    fake_execution_service.next_status = "approval_required"

    response = client.post(
        "/api/chat",
        json={
            "message": "Delete my note.",
            "conversation_id": conversation["id"],
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert data["status"] == "approval_required"
    assert data["reply"] is None
    assert data["approval"]["tool_name"] == "notes:delete"
    assert data["approval"]["decision"] == "pending"


def test_chat_rejects_blank_message(client):
    response = client.post(
        "/api/chat",
        json={
            "message": "   ",
        },
    )

    assert response.status_code == 422


def test_chat_rejects_nonexistent_conversation(client):
    response = client.post(
        "/api/chat",
        json={
            "message": "Hello",
            "conversation_id": str(uuid4()),
        },
    )

    assert response.status_code == 404


def test_chat_rejects_second_active_turn(
    client,
    fake_conversation_service,
    fake_execution_service,
):
    conversation = fake_conversation_service.create_conversation()

    fake_execution_service.next_status = "active_error"

    response = client.post(
        "/api/chat",
        json={
            "message": "Another message",
            "conversation_id": conversation["id"],
        },
    )

    assert response.status_code == 409


def test_pending_approvals_endpoint(
    client,
    fake_conversation_service,
    fake_execution_service,
    fake_approval_service,
):
    conversation = fake_conversation_service.create_conversation()

    fake_execution_service.next_status = "approval_required"

    chat_response = client.post(
        "/api/chat",
        json={
            "message": "Delete a note",
            "conversation_id": conversation["id"],
        },
    )

    assert chat_response.status_code == 200

    response = client.get(
        "/api/approvals/pending"
    )

    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]["tool_name"] == "notes:delete"


def test_approval_decision_resumes_agent(
    client,
    fake_conversation_service,
    fake_execution_service,
):
    conversation = fake_conversation_service.create_conversation()

    fake_execution_service.next_status = "approval_required"

    chat_response = client.post(
        "/api/chat",
        json={
            "message": "Delete a note",
            "conversation_id": conversation["id"],
        },
    )

    approval_id = chat_response.json()["approval"]["id"]

    response = client.post(
        f"/api/approvals/{approval_id}/decision",
        json={"decision": "approved"},
    )

    assert response.status_code == 200

    data = response.json()

    assert data["approval"]["decision"] == "approved"
    assert data["status"] == "completed"
    assert data["reply"] == "The approved operation was processed."


def test_same_approval_decision_can_be_retried(
    client,
    fake_conversation_service,
    fake_execution_service,
):
    conversation = fake_conversation_service.create_conversation()

    fake_execution_service.next_status = "approval_required"

    chat_response = client.post(
        "/api/chat",
        json={
            "message": "Delete a note",
            "conversation_id": conversation["id"],
        },
    )

    approval_id = chat_response.json()["approval"]["id"]

    first_response = client.post(
        f"/api/approvals/{approval_id}/decision",
        json={"decision": "approved"},
    )

    second_response = client.post(
        f"/api/approvals/{approval_id}/decision",
        json={"decision": "approved"},
    )

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    assert second_response.json()["status"] == "completed"


def test_conflicting_approval_decision_is_rejected(
    client,
    fake_conversation_service,
    fake_execution_service,
):
    conversation = fake_conversation_service.create_conversation()

    fake_execution_service.next_status = "approval_required"

    chat_response = client.post(
        "/api/chat",
        json={
            "message": "Delete a note",
            "conversation_id": conversation["id"],
        },
    )

    approval_id = chat_response.json()["approval"]["id"]

    first_response = client.post(
        f"/api/approvals/{approval_id}/decision",
        json={"decision": "approved"},
    )

    second_response = client.post(
        f"/api/approvals/{approval_id}/decision",
        json={"decision": "rejected"},
    )

    assert first_response.status_code == 200
    assert second_response.status_code == 409


def test_approval_decision_rejects_client_arguments(
    client,
):
    response = client.post(
        f"/api/approvals/{uuid4()}/decision",
        json={
            "decision": "approved",
            "arguments": {"note_id": "attacker-controlled"},
        },
    )

    assert response.status_code == 422


def test_unknown_approval_returns_404(client):
    response = client.post(
        f"/api/approvals/{uuid4()}/decision",
        json={"decision": "approved"},
    )

    assert response.status_code == 404


def test_pending_approval_cannot_be_resumed(
    client,
    fake_conversation_service,
    fake_execution_service,
):
    conversation = fake_conversation_service.create_conversation()

    fake_execution_service.next_status = "approval_required"

    chat_response = client.post(
        "/api/chat",
        json={
            "message": "Delete a note",
            "conversation_id": conversation["id"],
        },
    )

    approval_id = chat_response.json()["approval"]["id"]

    response = client.post(
        f"/api/approvals/{approval_id}/resume"
    )

    assert response.status_code == 409
