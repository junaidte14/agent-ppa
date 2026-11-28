
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from database.connection import SessionLocal
from database.models import ConversationMessage
from services.conversation_service import ConversationService
from services.agent_turn_service import agent_turn_service
from repositories.conversation_repository import (
    MessagePersistenceConflictError,
)


@pytest.fixture
def conversation_service():
    return ConversationService(session_factory=SessionLocal)


@pytest.fixture
def tracked_conversation_ids(conversation_service):
    conversation_ids = []

    yield conversation_ids

    for conversation_id in conversation_ids:
        conversation_service.delete_conversation(
            UUID(conversation_id)
        )

def create_tracked_conversation(
    conversation_service,
    tracked_conversation_ids,
    title="New conversation",
):
    conversation = conversation_service.create_conversation(title)

    tracked_conversation_ids.append(conversation["id"])

    return conversation

def test_create_and_get_conversation(
    conversation_service,
    tracked_conversation_ids,
):
    created = create_tracked_conversation(
        conversation_service,
        tracked_conversation_ids,
        "Persistence test",
    )

    assert created["title"] == "Persistence test"
    assert created["id"]
    assert created["created_at"]
    assert created["updated_at"]

    retrieved = conversation_service.get_conversation(
        UUID(created["id"])
    )

    assert retrieved is not None
    assert retrieved["id"] == created["id"]
    assert retrieved["title"] == "Persistence test"
    assert retrieved["messages"] == []


def test_list_conversations(
    conversation_service,
    tracked_conversation_ids,
):
    first = create_tracked_conversation(
        conversation_service,
        tracked_conversation_ids,
        "First test conversation",
    )

    second = create_tracked_conversation(
        conversation_service,
        tracked_conversation_ids,
        "Second test conversation",
    )

    conversations = conversation_service.list_conversations(
        limit=100,
        offset=0,
    )

    conversation_ids = {
        conversation["id"] for conversation in conversations["items"]
    }

    assert first["id"] in conversation_ids
    assert second["id"] in conversation_ids
    assert conversations["total"] >= 2
    assert conversations["limit"] == 100
    assert conversations["offset"] == 0


def test_rename_conversation(
    conversation_service,
    tracked_conversation_ids,
):
    created = create_tracked_conversation(
        conversation_service,
        tracked_conversation_ids,
    )

    renamed = conversation_service.rename_conversation(
        UUID(created["id"]),
        "Updated conversation title",
    )

    assert renamed is not None
    assert renamed["title"] == "Updated conversation title"


def test_delete_conversation(
    conversation_service,
    tracked_conversation_ids,
):
    created = create_tracked_conversation(
        conversation_service,
        tracked_conversation_ids,
    )

    conversation_id = UUID(created["id"])

    deleted = conversation_service.delete_conversation(
        conversation_id
    )

    assert deleted is True

    retrieved = conversation_service.get_conversation(
        conversation_id
    )

    assert retrieved is None

    # Avoid attempting to delete the same conversation during cleanup.
    tracked_conversation_ids.remove(created["id"])


def test_append_and_retrieve_messages(
    conversation_service,
    tracked_conversation_ids,
):
    created = create_tracked_conversation(
        conversation_service,
        tracked_conversation_ids,
    )

    messages = [
        {
            "role": "user",
            "content": "Calculate 125 * 8",
        },
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_123",
                    "type": "function",
                    "function": {
                        "name": "calculate",
                        "arguments": '{"expression":"125 * 8"}',
                    },
                }
            ],
        },
        {
            "role": "tool",
            "tool_call_id": "call_123",
            "content": "1000",
        },
        {
            "role": "assistant",
            "content": "125 multiplied by 8 is 1000.",
        },
    ]

    saved = conversation_service.append_messages(
        UUID(created["id"]),
        messages,
    )

    assert len(saved) == 4

    retrieved = conversation_service.get_conversation(
        UUID(created["id"])
    )

    assert retrieved is not None
    assert len(retrieved["messages"]) == 4

    stored_messages = retrieved["messages"]

    assert [message["role"] for message in stored_messages] == [
        "user",
        "assistant",
        "tool",
        "assistant",
    ]

    assert stored_messages[0]["content"] == "Calculate 125 * 8"

    # Verify that the complete tool-call structure survives JSONB storage.
    assert stored_messages[1]["message_data"]["tool_calls"] == (
        messages[1]["tool_calls"]
    )

    assert stored_messages[2]["message_data"]["tool_call_id"] == "call_123"

    # Verify database-generated ordering values.
    order_values = [
        message["message_order"] for message in stored_messages
    ]

    assert order_values == sorted(order_values)
    assert len(set(order_values)) == len(order_values)


def test_message_order_is_preserved_across_multiple_appends(
    conversation_service,
    tracked_conversation_ids,
):
    created = create_tracked_conversation(
        conversation_service,
        tracked_conversation_ids,
    )

    conversation_id = UUID(created["id"])

    conversation_service.append_messages(
        conversation_id,
        [
            {"role": "user", "content": "First message"},
            {"role": "assistant", "content": "First response"},
        ],
    )

    conversation_service.append_messages(
        conversation_id,
        [
            {"role": "user", "content": "Second message"},
            {"role": "assistant", "content": "Second response"},
        ],
    )

    retrieved = conversation_service.get_conversation(
        conversation_id
    )

    assert retrieved is not None

    stored_messages = retrieved["messages"]

    assert [
        message["content"] for message in stored_messages
    ] == [
        "First message",
        "First response",
        "Second message",
        "Second response",
    ]


def test_delete_conversation_cascades_to_messages(
    conversation_service,
    tracked_conversation_ids,
):
    created = create_tracked_conversation(
        conversation_service,
        tracked_conversation_ids,
    )

    conversation_id = UUID(created["id"])

    conversation_service.append_messages(
        conversation_id,
        [
            {"role": "user", "content": "Message to delete"},
            {"role": "assistant", "content": "Response to delete"},
        ],
    )

    conversation_service.delete_conversation(conversation_id)
    tracked_conversation_ids.remove(created["id"])

    with SessionLocal() as session:
        remaining_messages = session.scalar(
            select(func.count())
            .select_from(ConversationMessage)
            .where(
                ConversationMessage.conversation_id == conversation_id
            )
        )

    assert remaining_messages == 0


def test_create_conversation_rejects_invalid_titles(
    conversation_service,
):
    with pytest.raises(ValueError):
        conversation_service.create_conversation("   ")

    with pytest.raises(ValueError):
        conversation_service.create_conversation("x" * 256)


def test_append_messages_rejects_invalid_input(
    conversation_service,
    tracked_conversation_ids,
):
    created = create_tracked_conversation(
        conversation_service,
        tracked_conversation_ids,
    )

    conversation_id = UUID(created["id"])

    with pytest.raises(ValueError):
        conversation_service.append_messages(
            conversation_id,
            [],
        )

    with pytest.raises(ValueError):
        conversation_service.append_messages(
            conversation_id,
            [{"content": "Missing role"}],
        )

    with pytest.raises(ValueError):
        conversation_service.append_messages(
            conversation_id,
            [{"role": "user", "content": 123}],
        )

    with pytest.raises(ValueError):
        conversation_service.append_messages(
            conversation_id,
            [{"role": "user", "content": object()}],
        )


def test_append_messages_rejects_nonexistent_conversation(
    conversation_service,
):
    with pytest.raises(LookupError, match="Conversation not found"):
        conversation_service.append_messages(
            uuid4(),
            [{"role": "user", "content": "Hello"}],
        )


def test_rename_nonexistent_conversation_returns_none(
    conversation_service,
):
    result = conversation_service.rename_conversation(
        uuid4(),
        "New title",
    )

    assert result is None


def test_delete_nonexistent_conversation_returns_false(
    conversation_service,
):
    result = conversation_service.delete_conversation(uuid4())

    assert result is False


def test_list_conversations_validates_pagination(
    conversation_service,
):
    with pytest.raises(ValueError):
        conversation_service.list_conversations(limit=0)

    with pytest.raises(ValueError):
        conversation_service.list_conversations(limit=101)

    with pytest.raises(ValueError):
        conversation_service.list_conversations(offset=-1)

def test_first_user_message_generates_conversation_title(
    conversation_service,
    tracked_conversation_ids,
):
    conversation = create_tracked_conversation(
        conversation_service,
        tracked_conversation_ids,
        title="New conversation",
    )

    conversation_id = UUID(conversation["id"])

    conversation_service.append_messages(
        conversation_id,
        [
            {
                "role": "user",
                "content": "Help me plan my research project",
            }
        ],
    )

    result = conversation_service.get_conversation(conversation_id)

    assert result["title"] == "Help me plan my research project"

def test_subsequent_messages_do_not_overwrite_generated_title(
    conversation_service,
    tracked_conversation_ids,
):
    conversation = create_tracked_conversation(
        conversation_service,
        tracked_conversation_ids,
        title="New conversation",
    )

    conversation_id = UUID(conversation["id"])

    conversation_service.append_messages(
        conversation_id,
        [
            {
                "role": "user",
                "content": "Help me plan my research project",
            }
        ],
    )

    conversation_service.append_messages(
        conversation_id,
        [
            {
                "role": "user",
                "content": "Now focus on LLM reliability",
            }
        ],
    )

    result = conversation_service.get_conversation(conversation_id)

    assert result["title"] == "Help me plan my research project"
    assert len(result["messages"]) == 2

def test_manual_conversation_title_is_preserved(
    conversation_service,
    tracked_conversation_ids,
):
    conversation = create_tracked_conversation(
        conversation_service,
        tracked_conversation_ids,
        title="New conversation",
    )

    conversation_id = UUID(conversation["id"])

    conversation_service.rename_conversation(
        conversation_id,
        "My Research Workspace",
    )

    conversation_service.append_messages(
        conversation_id,
        [
            {
                "role": "user",
                "content": "Help me plan my research project",
            }
        ],
    )

    result = conversation_service.get_conversation(conversation_id)

    assert result["title"] == "My Research Workspace"

def test_generated_title_normalizes_whitespace_and_truncates(
    conversation_service,
    tracked_conversation_ids,
):
    conversation = create_tracked_conversation(
        conversation_service,
        tracked_conversation_ids,
        title="New conversation",
    )

    conversation_id = UUID(conversation["id"])

    message = "  ".join(["research"] * 12)

    conversation_service.append_messages(
        conversation_id,
        [
            {
                "role": "user",
                "content": message,
            }
        ],
    )

    result = conversation_service.get_conversation(conversation_id)

    assert len(result["title"]) == 60
    assert result["title"].endswith("...")
    assert "\n" not in result["title"]
    assert "  " not in result["title"]

@pytest.fixture
def create_tracked_agent_turn(
    conversation_service,
    tracked_conversation_ids,
):
    def create_turn(conversation_id):
        turn = agent_turn_service.create_turn(
            conversation_id=UUID(conversation_id),
            execution_state={
                "round_number": 0,
                "current_tool_index": 0,
            },
        )

        return UUID(turn["id"])

    return create_turn

def test_append_messages_with_agent_turn_keys(
    conversation_service,
    tracked_conversation_ids,
    create_tracked_agent_turn,
):
    conversation = create_tracked_conversation(
        conversation_service,
        tracked_conversation_ids,
    )

    conversation_id = UUID(conversation["id"])
    turn_id = create_tracked_agent_turn(conversation["id"])

    messages = [
        {"role": "assistant", "content": "Processing"},
        {
            "role": "tool",
            "tool_call_id": "call_123",
            "content": '{"status": "completed"}',
        },
    ]

    saved = conversation_service.append_messages(
        conversation_id,
        messages,
        agent_turn_id=turn_id,
        message_keys=[
            "assistant:round_0",
            "tool_result:call_123",
        ],
    )

    assert len(saved) == 2

    with SessionLocal() as session:
        stored = list(
            session.scalars(
                select(ConversationMessage).where(
                    ConversationMessage.agent_turn_id == turn_id
                )
            ).all()
        )

    assert len(stored) == 2
    assert {message.message_key for message in stored} == {
        "assistant:round_0",
        "tool_result:call_123",
    }

def test_append_messages_is_idempotent(
    conversation_service,
    tracked_conversation_ids,
    create_tracked_agent_turn,
):
    conversation = create_tracked_conversation(
        conversation_service,
        tracked_conversation_ids,
    )

    conversation_id = UUID(conversation["id"])
    turn_id = create_tracked_agent_turn(conversation["id"])

    message = {
        "role": "tool",
        "tool_call_id": "call_123",
        "content": '{"status": "deleted"}',
    }

    first = conversation_service.append_messages(
        conversation_id,
        [message],
        agent_turn_id=turn_id,
        message_keys=["tool_result:call_123"],
    )

    second = conversation_service.append_messages(
        conversation_id,
        [message],
        agent_turn_id=turn_id,
        message_keys=["tool_result:call_123"],
    )

    assert first[0]["id"] == second[0]["id"]

    retrieved = conversation_service.get_conversation(
        conversation_id
    )

    assert len(retrieved["messages"]) == 1

def test_append_messages_rejects_conflicting_duplicate(
    conversation_service,
    tracked_conversation_ids,
    create_tracked_agent_turn,
):
    conversation = create_tracked_conversation(
        conversation_service,
        tracked_conversation_ids,
    )

    conversation_id = UUID(conversation["id"])
    turn_id = create_tracked_agent_turn(conversation["id"])

    conversation_service.append_messages(
        conversation_id,
        [{"role": "tool", "content": "First result"}],
        agent_turn_id=turn_id,
        message_keys=["tool_result:call_123"],
    )

    with pytest.raises(MessagePersistenceConflictError):
        conversation_service.append_messages(
            conversation_id,
            [{"role": "tool", "content": "Different result"}],
            agent_turn_id=turn_id,
            message_keys=["tool_result:call_123"],
        )

    retrieved = conversation_service.get_conversation(
        conversation_id
    )

    assert len(retrieved["messages"]) == 1
    assert retrieved["messages"][0]["content"] == "First result"

def test_append_messages_rejects_mismatched_persistence_keys(
    conversation_service,
    tracked_conversation_ids,
    create_tracked_agent_turn,
):
    conversation = create_tracked_conversation(
        conversation_service,
        tracked_conversation_ids,
    )

    turn_id = create_tracked_agent_turn(conversation["id"])

    with pytest.raises(ValueError):
        conversation_service.append_messages(
            UUID(conversation["id"]),
            [
                {"role": "assistant", "content": "First"},
                {"role": "assistant", "content": "Second"},
            ],
            agent_turn_id=turn_id,
            message_keys=["only_one_key"],
        )