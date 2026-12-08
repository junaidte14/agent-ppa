
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID as PostgreSQLUUID
from sqlalchemy.orm import Mapped, mapped_column

from database.base import Base


class ConversationMessage(Base):
    __tablename__ = "conversation_messages"

    user_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    __table_args__ = (
        UniqueConstraint(
            "message_order",
            name="uq_conversation_messages_message_order",
        ),
        UniqueConstraint(
            "agent_turn_id",
            "message_key",
            name="uq_conversation_messages_turn_message_key",
        ),
        CheckConstraint(
            """
            (agent_turn_id IS NULL AND message_key IS NULL)
            OR
            (agent_turn_id IS NOT NULL AND message_key IS NOT NULL
             AND length(trim(message_key)) > 0)
            """,
            name="ck_conversation_messages_turn_message_key",
        ),
        Index(
            "ix_conversation_messages_conversation_order",
            "conversation_id",
            "message_order",
        ),
    )

    id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )

    message_order: Mapped[int] = mapped_column(
        BigInteger,
        Identity(always=False),
        nullable=False,
    )

    conversation_id: Mapped[UUID] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
    )

    agent_turn_id: Mapped[UUID | None] = mapped_column(
        PostgreSQLUUID(as_uuid=True),
        ForeignKey("agent_turns.id", ondelete="CASCADE"),
        nullable=True,
    )

    message_key: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    role: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    content: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    message_data: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
