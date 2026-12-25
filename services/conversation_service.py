import json
from contextlib import contextmanager
from typing import Any
from uuid import UUID

from sqlalchemy import text, select
from sqlalchemy.orm import sessionmaker, Session

from database.connection import SessionLocal
from database.tenant_session import require_user_id
from database.models import Conversation, ConversationMessage
from repositories.conversation_repository import ConversationRepository


class ConversationService:
    """
    Application service for conversation persistence.

    Owns database sessions and transaction boundaries.
    Delegates database operations to ConversationRepository.
    """

    def __init__(
        self,
        session_factory: sessionmaker = SessionLocal,
    ):
        self.session_factory = session_factory

    @contextmanager
    def _user_session(self, user_id: UUID):
        user_id = require_user_id(user_id)
        with self.session_factory() as session:
            with session.begin():
                session.execute(
                    text("SELECT set_config('app.current_user_id', :user_id, true)"),
                    {"user_id": str(user_id)},
                )
                yield session

    @staticmethod
    def _serialize_conversation(
        conversation: Conversation,
    ) -> dict[str, Any]:
        return {
            "id": str(conversation.id),
            "title": conversation.title,
            "created_at": conversation.created_at.isoformat(),
            "updated_at": conversation.updated_at.isoformat(),
        }

    @staticmethod
    def _serialize_message(
        message: ConversationMessage,
    ) -> dict[str, Any]:
        return {
            "id": str(message.id),
            "conversation_id": str(message.conversation_id),
            "agent_turn_id": (
                str(message.agent_turn_id)
                if message.agent_turn_id is not None
                else None
            ),
            "message_order": message.message_order,
            "role": message.role,
            "content": message.content,
            "message_data": message.message_data,
            "created_at": message.created_at.isoformat(),
        }

    @staticmethod
    def _validate_title(title: str) -> str:
        if not isinstance(title, str):
            raise ValueError("Conversation title must be a string.")

        title = title.strip()

        if not title:
            raise ValueError("Conversation title cannot be empty.")

        if len(title) > 255:
            raise ValueError(
                "Conversation title cannot exceed 255 characters."
            )

        return title

    @staticmethod
    def _normalize_message(
        message: dict[str, Any],
    ) -> dict[str, Any]:
        if not isinstance(message, dict):
            raise ValueError("Each message must be a dictionary.")

        role = message.get("role")

        if not isinstance(role, str) or not role.strip():
            raise ValueError("Message must contain a valid role.")

        if len(role) > 30:
            raise ValueError("Message role cannot exceed 30 characters.")

        content = message.get("content")

        if content is not None and not isinstance(content, str):
            raise ValueError("Message content must be a string or None.")

        try:
            # Ensure the complete message can be stored as PostgreSQL JSONB.
            normalized = json.loads(json.dumps(message))
        except (TypeError, ValueError) as error:
            raise ValueError(
                "Message contains data that cannot be stored as JSON."
            ) from error

        return normalized

    @staticmethod
    def _generate_title(message: str) -> str:
        """Generate a concise conversation title from the first user message."""
        title = " ".join(message.split())

        if len(title) > 60:
            title = title[:57].rstrip() + "..."

        return title
    
    def create_conversation(
        self,
        title: str = "New conversation",
        user_id: UUID | None = None,
    ) -> dict[str, Any]:
        user_id = require_user_id(user_id)
        title = self._validate_title(title)

        with self._user_session(user_id) as session:
            conversation = ConversationRepository.create(
                session=session, user_id=user_id, title=title,
            )
            result = self._serialize_conversation(conversation)

        return result

    def get_conversation(
        self, conversation_id: UUID, user_id: UUID | None = None,
    ) -> dict[str, Any] | None:
        user_id = require_user_id(user_id)
        with self._user_session(user_id) as session:
            conversation = ConversationRepository.get_by_id(
                session=session, user_id=user_id, conversation_id=conversation_id,
            )
            if conversation is None:
                return None

            messages = ConversationRepository.list_messages(
                session=session, user_id=user_id, conversation_id=conversation_id,
            )
            return {
                **self._serialize_conversation(conversation),
                "messages": [self._serialize_message(message) for message in messages],
            }

    def list_conversations(
        self, limit: int = 20, offset: int = 0, user_id: UUID | None = None,
    ) -> dict[str, Any]:
        user_id = require_user_id(user_id)
        if not 1 <= limit <= 100:
            raise ValueError("Limit must be between 1 and 100.")
        if offset < 0:
            raise ValueError("Offset cannot be negative.")

        with self._user_session(user_id) as session:
            total = ConversationRepository.count_conversations(session, user_id)
            conversations = ConversationRepository.list_conversations(
                session=session, user_id=user_id, limit=limit, offset=offset,
            )
            return {
                "items": [self._serialize_conversation(item) for item in conversations],
                "total": total, "limit": limit, "offset": offset,
            }

    def rename_conversation(
        self, conversation_id: UUID, title: str, user_id: UUID | None = None,
    ) -> dict[str, Any] | None:
        user_id = require_user_id(user_id)
        title = self._validate_title(title)
        with self._user_session(user_id) as session:
            conversation = ConversationRepository.get_by_id(
                session=session, user_id=user_id, conversation_id=conversation_id,
            )
            if conversation is None:
                return None
            conversation = ConversationRepository.update_title(
                session=session, conversation=conversation, title=title,
            )
            return self._serialize_conversation(conversation)

    def delete_conversation(self, conversation_id: UUID, user_id: UUID | None = None) -> bool:
        user_id = require_user_id(user_id)
        with self._user_session(user_id) as session:
            conversation = ConversationRepository.get_by_id(
                session=session, user_id=user_id, conversation_id=conversation_id,
            )
            if conversation is None:
                return False
            ConversationRepository.delete(session=session, conversation=conversation)
        return True

    def append_messages(
        self,
        conversation_id: UUID,
        messages: list[dict[str, Any]],
        agent_turn_id: UUID | None = None,
        message_keys: list[str] | None = None,
        user_id: UUID | None = None,
    ) -> list[dict[str, Any]]:
        user_id = require_user_id(user_id)
        if not isinstance(messages, list) or not messages:
            raise ValueError("Messages must be a non-empty list.")

        normalized_messages = [
            self._normalize_message(message)
            for message in messages
        ]

        # Persistence identifiers are optional for backward compatibility.
        if agent_turn_id is None and message_keys is not None:
            raise ValueError(
                "agent_turn_id is required when message_keys are provided."
            )

        if agent_turn_id is not None:
            if not isinstance(agent_turn_id, UUID):
                raise ValueError("agent_turn_id must be a UUID.")

            if not isinstance(message_keys, list):
                raise ValueError(
                    "message_keys must be provided for agent-turn messages."
                )

            if len(message_keys) != len(normalized_messages):
                raise ValueError(
                    "There must be exactly one message key per message."
                )

            for message_key in message_keys:
                if not isinstance(message_key, str) or not message_key.strip():
                    raise ValueError(
                        "Every message key must be a non-empty string."
                    )

                if len(message_key) > 255:
                    raise ValueError(
                        "Message keys cannot exceed 255 characters."
                    )

            if len(set(message_keys)) != len(message_keys):
                raise ValueError(
                    "Message keys must be unique within a batch."
                )

        with self._user_session(user_id) as session:
            conversation = ConversationRepository.get_by_id(
                session=session,
                user_id=user_id,
                conversation_id=conversation_id,
            )

            if conversation is None:
                raise LookupError("Conversation not found.")

            existing_messages = ConversationRepository.list_messages(
                session=session,
                user_id=user_id,
                conversation_id=conversation_id,
            )

            saved_messages = []

            for index, message in enumerate(normalized_messages):
                message_key = (
                    message_keys[index]
                    if message_keys is not None
                    else None
                )

                saved_message = ConversationRepository.add_message(
                    session=session,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    message_data=message,
                    agent_turn_id=(
                        agent_turn_id if message_key is not None else None
                    ),
                    message_key=message_key,
                )

                saved_messages.append(
                    self._serialize_message(saved_message)
                )

            return saved_messages

    @staticmethod
    def update_title_from_first_message(
        session: Session,
        conversation_id: UUID,
        user_id: UUID,
        message: dict[str, Any],
    ) -> None:

        if message.get("role") != "user":
            return

        content = message.get("content")

        if not isinstance(content, str) or not content.strip():
            return

        statement = (
            select(Conversation)
            .where(
                Conversation.id == conversation_id,
                Conversation.user_id == user_id,
            )
            .with_for_update()
        )

        conversation = session.scalar(statement)

        if conversation is None:
            return

        if conversation.title != "New conversation":
            return

        existing_messages = ConversationRepository.list_messages(
            session=session,
            user_id=user_id,
            conversation_id=conversation_id,
        )

        if existing_messages:
            return

        title = " ".join(content.split())

        if len(title) > 60:
            title = title[:57].rstrip() + "..."

        ConversationRepository.update_title(
            session=session,
            conversation=conversation,
            title=title,
        )

conversation_service = ConversationService()
