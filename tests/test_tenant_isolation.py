"""Cross-account regression tests for every durable agent resource."""
from uuid import uuid4

from sqlalchemy import select

from database.connection import SessionLocal
from database.models import User
from database.tenant import set_current_user_id, reset_current_user_id
from services.notes_service import NotesService
from services.conversation_service import ConversationService
from services.agent_turn_service import AgentTurnService
from services.approval_service import ApprovalService
from services.agent_event_service import AgentEventService
from services.idempotency_service import IdempotencyService
from services.settings_service import SettingsService


def _new_user():
    user_id = uuid4()
    with SessionLocal() as session:
        with session.begin():
            session.add(User(
                id=user_id, email=f"tenant-{user_id.hex}@example.test",
                full_name="Tenant Test", password_hash="not-used",
                role="user", is_active=True,
            ))
    return user_id


def _as_user(user_id):
    return set_current_user_id(user_id)


def test_user_owned_agent_resources_are_isolated(isolated_test_tenant):
    user_a = isolated_test_tenant
    user_b = _new_user()
    token_b = None
    notes = NotesService()
    conversations = ConversationService()
    turns = AgentTurnService()
    approvals = ApprovalService()
    events = AgentEventService()
    operations = IdempotencyService()
    settings = SettingsService()

    try:
        settings.update(user_id=user_a, provider="openai", model="gpt-4o",
                        temperature=0.4, max_tokens=2048)
        note_a = notes.create_note("A note", "private to A", user_id=user_a)
        conversation_a = conversations.create_conversation("A conversation", user_id=user_a)
        turn_a = turns.create_turn(
            conversation_id=__import__("uuid").UUID(conversation_a["id"]),
            execution_state={"messages": []}, user_id=user_a,
        )
        approval_a = approvals.create_approval(
            agent_turn_id=__import__("uuid").UUID(turn_a["id"]),
            idempotency_key=f"approval-{uuid4().hex}",
            tool_name="notes:delete", arguments={"note_id": note_a["id"]},
            user_id=user_a,
        )
        event_a = events.record_event(
            event_type="turn_started", agent_turn_id=__import__("uuid").UUID(turn_a["id"]),
            conversation_id=__import__("uuid").UUID(conversation_a["id"]),
            event_data={"tenant": "A"}, user_id=user_a,
        )
        operation_key = f"shared-key-{uuid4().hex}"
        operation_a = operations.claim(
            idempotency_key=operation_key, tool_name="calculator",
            arguments={"expression": "1+1"}, user_id=user_a,
        )
        assert operation_a["status"] == "new"

        token_b = _as_user(user_b)
        # An authenticated request cannot override its own tenant by
        # supplying another user's UUID to a service method.
        import pytest
        with pytest.raises(PermissionError):
            notes.get_note(__import__("uuid").UUID(note_a["id"]), user_id=user_a)
        note_b = notes.create_note("B note", "private to B", user_id=user_b)
        assert settings.get(user_id=user_b)["model"] == "groq/openai/gpt-oss-20b"
        conversation_b = conversations.create_conversation("B conversation", user_id=user_b)

        assert [x["id"] for x in notes.list_notes(user_id=user_b)["notes"]] == [note_b["id"]]
        assert notes.get_note(__import__("uuid").UUID(note_a["id"]), user_id=user_b) is None
        assert conversations.get_conversation(
            __import__("uuid").UUID(conversation_a["id"]), user_id=user_b
        ) is None
        assert conversations.list_conversations(user_id=user_b)["total"] == 1
        assert turns.get_turn(__import__("uuid").UUID(turn_a["id"]), user_id=user_b) is None
        assert approvals.get_approval(__import__("uuid").UUID(approval_a["id"]), user_id=user_b) is None
        assert events.list_recent_events(user_id=user_b)["total"] == 0
        assert operations.lookup(operation_key, user_id=user_b) is None

        # A shared idempotency key is namespaced by tenant.
        operation_b = operations.claim(
            idempotency_key=operation_key, tool_name="calculator",
            arguments={"expression": "2+2"}, user_id=user_b,
        )
        assert operation_b["status"] == "new"

        reset_current_user_id(token_b)
        token_b = None
        assert notes.get_note(__import__("uuid").UUID(note_a["id"]), user_id=user_a) is not None
        assert conversations.get_conversation(
            __import__("uuid").UUID(conversation_a["id"]), user_id=user_a
        ) is not None
        assert turns.get_turn(__import__("uuid").UUID(turn_a["id"]), user_id=user_a) is not None
        assert approvals.get_approval(__import__("uuid").UUID(approval_a["id"]), user_id=user_a) is not None
        assert events.list_recent_events(user_id=user_a)["total"] == 1
        assert operations.lookup(operation_key, user_id=user_a)["status"] == "in_progress"
        assert settings.get(user_id=user_a)["model"] == "openai/gpt-4o"
        assert event_a["created"] is True
    finally:
        if token_b is not None:
            reset_current_user_id(token_b)
        cleanup_token = set_current_user_id(user_b)
        try:
            with SessionLocal() as session:
                with session.begin():
                    user = session.get(User, user_b)
                    if user is not None:
                        session.delete(user)
        finally:
            reset_current_user_id(cleanup_token)
