
"""Add agent turn message deduplication

Revision ID: 622dea457647
Revises: 0e8a24124ec6
Create Date: 2026-11-28 17:49:33.930544
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "622dea457647"
down_revision: Union[str, Sequence[str], None] = "0e8a24124ec6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "conversation_messages",
        sa.Column("agent_turn_id", sa.UUID(), nullable=True),
    )

    op.add_column(
        "conversation_messages",
        sa.Column("message_key", sa.String(length=255), nullable=True),
    )

    op.create_foreign_key(
        "fk_conversation_messages_agent_turn_id_agent_turns",
        "conversation_messages",
        "agent_turns",
        ["agent_turn_id"],
        ["id"],
        ondelete="CASCADE",
    )

    op.create_unique_constraint(
        "uq_conversation_messages_turn_message_key",
        "conversation_messages",
        ["agent_turn_id", "message_key"],
    )

    op.create_check_constraint(
        "ck_conversation_messages_turn_message_key",
        "conversation_messages",
        """
        (agent_turn_id IS NULL AND message_key IS NULL)
        OR
        (agent_turn_id IS NOT NULL AND message_key IS NOT NULL
         AND length(trim(message_key)) > 0)
        """,
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_conversation_messages_turn_message_key",
        "conversation_messages",
        type_="check",
    )

    op.drop_constraint(
        "uq_conversation_messages_turn_message_key",
        "conversation_messages",
        type_="unique",
    )

    op.drop_constraint(
        "fk_conversation_messages_agent_turn_id_agent_turns",
        "conversation_messages",
        type_="foreignkey",
    )

    op.drop_column("conversation_messages", "message_key")
    op.drop_column("conversation_messages", "agent_turn_id")
