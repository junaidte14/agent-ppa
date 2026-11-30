
"""Add durable agent retry state

Revision ID: c3831c178894
Revises: 622dea457647
Create Date: 2026-11-29 02:59:40.072980
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c3831c178894"
down_revision: Union[str, Sequence[str], None] = "622dea457647"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add a nullable retry deadline.
    # NULL means that no provider-specified retry deadline exists.
    op.add_column(
        "agent_turns",
        sa.Column(
            "retry_after_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )

    # Replace the existing status constraint.
    op.drop_constraint(
        "ck_agent_turns_status",
        "agent_turns",
        type_="check",
    )

    op.create_check_constraint(
        "ck_agent_turns_status",
        "agent_turns",
        """
        status IN (
            'running',
            'waiting_for_approval',
            'ready',
            'waiting_for_retry',
            'completed',
            'failed'
        )
        """,
    )


def downgrade() -> None:
    # Restore the original status constraint.
    op.drop_constraint(
        "ck_agent_turns_status",
        "agent_turns",
        type_="check",
    )

    op.create_check_constraint(
        "ck_agent_turns_status",
        "agent_turns",
        """
        status IN (
            'running',
            'waiting_for_approval',
            'ready',
            'completed',
            'failed'
        )
        """,
    )

    op.drop_column(
        "agent_turns",
        "retry_after_at",
    )
