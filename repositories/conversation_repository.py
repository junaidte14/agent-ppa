
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from database.models import Conversation, ConversationMessage


class MessagePersistenceConflictError(Exception):
    """Raised when a persistence key is reused for different message data."""


class ConversationRepository:
    """
    Handles database operations for conversations and their messages.

    The caller owns the session and transaction.
    This repository never commits, rolls back, or closes sessions.
    """

    @staticmethod
    def create(
        session: Session,
        title: str = "New conversation",
    ) -> Conversation:
        conversation = Conversation(title=title)

        session.add(conversation)
        session.flush()
        session.refresh(conversation)

        return conversation

    @staticmethod
    def get_by_id(
        session: Session,
        conversation_id: UUID,
    ) -> Conversation | None:
        statement = select(Conversation).where(
            Conversation.id == conversation_id
        )

        return session.scalar(statement)

    @staticmethod
    def list_conversations(
        session: Session,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Conversation]:
        statement = (
            select(Conversation)
            .order_by(
                Conversation.updated_at.desc(),
                Conversation.id.asc(),
            )
            .offset(offset)
            .limit(limit)
        )

        return list(session.scalars(statement).all())

    @staticmethod
    def update_title(
        session: Session,
        conversation: Conversation,
        title: str,
    ) -> Conversation:
        conversation.title = title
        conversation.updated_at = func.now()

        session.flush()
        session.refresh(conversation)

        return conversation

    @staticmethod
    def delete(
        session: Session,
        conversation: Conversation,
    ) -> None:
        session.delete(conversation)
        session.flush()

    @staticmethod
    def add_message(
        session: Session,
        conversation_id: UUID,
        message_data: dict[str, Any],
        agent_turn_id: UUID | None = None,
        message_key: str | None = None,
    ) -> ConversationMessage:
        role = message_data.get("role")

        if not isinstance(role, str) or not role:
            raise ValueError("Message must contain a valid role.")

        content = message_data.get("content")

        if content is not None and not isinstance(content, str):
            raise ValueError("Message content must be a string or None.")

        if (agent_turn_id is None) != (message_key is None):
            raise ValueError(
                "agent_turn_id and message_key must be provided together."
            )

        if message_key is not None:
            if not isinstance(message_key, str) or not message_key.strip():
                raise ValueError("Message key cannot be empty.")

            if len(message_key) > 255:
                raise ValueError("Message key cannot exceed 255 characters.")

        values = {
            "conversation_id": conversation_id,
            "role": role,
            "content": content,
            "message_data": dict(message_data),
            "agent_turn_id": agent_turn_id,
            "message_key": message_key,
        }

        if agent_turn_id is None:
            message = ConversationMessage(**values)
            session.add(message)
            session.flush()
            session.refresh(message)
            saved_message = message

        else:
            statement = (
                insert(ConversationMessage)
                .values(**values)
                .on_conflict_do_nothing(
                    constraint="uq_conversation_messages_turn_message_key"
                )
                .returning(ConversationMessage.id)
            )

            inserted_id = session.scalar(statement)

            if inserted_id is not None:
                saved_message = session.get(
                    ConversationMessage,
                    inserted_id,
                )
            else:
                existing_statement = select(
                    ConversationMessage
                ).where(
                    ConversationMessage.agent_turn_id == agent_turn_id,
                    ConversationMessage.message_key == message_key,
                )

                saved_message = session.scalar(existing_statement)

                if saved_message is None:
                    raise RuntimeError(
                        "Message conflict occurred, but the existing "
                        "message could not be retrieved."
                    )

                if (
                    saved_message.conversation_id != conversation_id
                    or saved_message.role != role
                    or saved_message.content != content
                    or saved_message.message_data != dict(message_data)
                ):
                    raise MessagePersistenceConflictError(
                        "The message persistence key already exists "
                        "with different message data."
                    )

        # Update conversation activity only when a new message is inserted.
        # A duplicate retry should not create unnecessary activity updates.
        if agent_turn_id is None or inserted_id is not None:
            session.execute(
                update(Conversation)
                .where(Conversation.id == conversation_id)
                .values(updated_at=func.now())
            )

        session.flush()

        return saved_message

    @staticmethod
    def list_messages(
        session: Session,
        conversation_id: UUID,
    ) -> list[ConversationMessage]:
        statement = (
            select(ConversationMessage)
            .where(
                ConversationMessage.conversation_id == conversation_id
            )
            .order_by(ConversationMessage.message_order.asc())
        )

        return list(session.scalars(statement).all())

    @staticmethod
    def count_conversations(session: Session) -> int:
        statement = select(func.count()).select_from(Conversation)

        return session.scalar(statement) or 0
