
"""Redesign operation persistence for PostgreSQL.

Revision ID: acc4c1488c03
Revises: f37e7a03efff
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "acc4c1488c03"
down_revision: Union[str, Sequence[str], None] = "f37e7a03efff"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ---------------------------------------------------------
    # 1. Add the new operation UUID.
    # ---------------------------------------------------------

    op.add_column(
        "operations",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
    )

    # ---------------------------------------------------------
    # 2. Add the new reconciliation columns.
    #    operation_id is temporarily nullable until the old
    #    relationship has been removed.
    # ---------------------------------------------------------

    op.add_column(
        "operation_reconciliations",
        sa.Column(
            "id",
            sa.BigInteger(),
            sa.Identity(),
            nullable=False,
        ),
    )

    op.add_column(
        "operation_reconciliations",
        sa.Column(
            "operation_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
    )

    # ---------------------------------------------------------
    # 3. Remove the old foreign key.
    # ---------------------------------------------------------

    op.drop_constraint(
        "operation_reconciliations_idempotency_key_fkey",
        "operation_reconciliations",
        type_="foreignkey",
    )

    # ---------------------------------------------------------
    # 4. Replace the operations primary key.
    #    Preserve idempotency_key uniqueness separately.
    # ---------------------------------------------------------

    op.create_unique_constraint(
        "uq_operations_idempotency_key",
        "operations",
        ["idempotency_key"],
    )

    op.drop_constraint(
        "operations_pkey",
        "operations",
        type_="primary",
    )

    op.create_primary_key(
        "pk_operations",
        "operations",
        ["id"],
    )

    # ---------------------------------------------------------
    # 5. Update operations column types and defaults.
    # ---------------------------------------------------------

    op.alter_column(
        "operations",
        "status",
        existing_type=sa.String(length=50),
        type_=sa.String(length=32),
        existing_nullable=False,
    )

    op.alter_column(
        "operations",
        "result",
        existing_type=sa.Text(),
        type_=postgresql.JSONB(),
        existing_nullable=True,
        postgresql_using="result::jsonb",
    )

    op.alter_column(
        "operations",
        "lease_token",
        existing_type=sa.String(length=36),
        type_=postgresql.UUID(as_uuid=True),
        existing_nullable=True,
        postgresql_using="lease_token::uuid",
    )

    op.alter_column(
        "operations",
        "created_at",
        existing_type=sa.DateTime(timezone=True),
        server_default=sa.text("now()"),
        existing_nullable=False,
    )

    op.alter_column(
        "operations",
        "updated_at",
        existing_type=sa.DateTime(timezone=True),
        server_default=sa.text("now()"),
        existing_nullable=False,
    )

    # ---------------------------------------------------------
    # 6. Add operation constraints.
    # ---------------------------------------------------------

    op.create_check_constraint(
        "ck_operations_status",
        "operations",
        """
        status IN (
            'in_progress',
            'completed',
            'failed',
            'recovery_required',
            'cancelled'
        )
        """,
    )

    op.create_check_constraint(
        "ck_operations_attempt_count",
        "operations",
        "attempt_count >= 1",
    )

    op.create_check_constraint(
        "ck_operations_lease_consistency",
        "operations",
        """
        (
            status = 'in_progress'
            AND lease_token IS NOT NULL
            AND lease_expires_at IS NOT NULL
        )
        OR
        (
            status <> 'in_progress'
            AND lease_token IS NULL
            AND lease_expires_at IS NULL
        )
        """,
    )

    op.create_check_constraint(
        "ck_operations_idempotency_key_not_empty",
        "operations",
        "length(trim(idempotency_key)) > 0",
    )

    op.create_check_constraint(
        "ck_operations_tool_name_not_empty",
        "operations",
        "length(trim(tool_name)) > 0",
    )

    # ---------------------------------------------------------
    # 7. Create operation indexes.
    # ---------------------------------------------------------

    op.create_index(
        "ix_operations_expired_leases",
        "operations",
        ["lease_expires_at"],
        unique=False,
        postgresql_where=sa.text("status = 'in_progress'"),
    )

    op.create_index(
        "ix_operations_recovery_queue",
        "operations",
        ["updated_at"],
        unique=False,
        postgresql_where=sa.text("status = 'recovery_required'"),
    )

    # ---------------------------------------------------------
    # 8. Update reconciliation column types.
    # ---------------------------------------------------------

    op.alter_column(
        "operation_reconciliations",
        "decision",
        existing_type=sa.Text(),
        type_=sa.String(length=32),
        existing_nullable=False,
    )

    op.alter_column(
        "operation_reconciliations",
        "reconciled_by",
        existing_type=sa.Text(),
        type_=sa.String(length=255),
        existing_nullable=False,
    )

    op.alter_column(
        "operation_reconciliations",
        "previous_result",
        existing_type=sa.Text(),
        type_=postgresql.JSONB(),
        existing_nullable=True,
        postgresql_using="previous_result::jsonb",
    )

    op.alter_column(
        "operation_reconciliations",
        "reconciled_result",
        existing_type=sa.Text(),
        type_=postgresql.JSONB(),
        existing_nullable=True,
        postgresql_using="reconciled_result::jsonb",
    )

    op.alter_column(
        "operation_reconciliations",
        "reconciled_at",
        existing_type=sa.DateTime(timezone=True),
        server_default=sa.text("now()"),
        existing_nullable=False,
    )

    # ---------------------------------------------------------
    # 9. Replace reconciliation primary key and relationship.
    # ---------------------------------------------------------

    op.drop_index(
        "ix_operation_reconciliations_idempotency_key",
        table_name="operation_reconciliations",
    )

    op.drop_constraint(
        "operation_reconciliations_pkey",
        "operation_reconciliations",
        type_="primary",
    )

    op.drop_column(
        "operation_reconciliations",
        "reconciliation_id",
    )

    op.drop_column(
        "operation_reconciliations",
        "idempotency_key",
    )

    op.alter_column(
        "operation_reconciliations",
        "operation_id",
        existing_type=postgresql.UUID(as_uuid=True),
        nullable=False,
    )

    op.create_primary_key(
        "pk_operation_reconciliations",
        "operation_reconciliations",
        ["id"],
    )

    op.create_foreign_key(
        "fk_reconciliations_operation_id_operations",
        "operation_reconciliations",
        "operations",
        ["operation_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    # ---------------------------------------------------------
    # 10. Add reconciliation constraints and index.
    # ---------------------------------------------------------

    op.create_check_constraint(
        "ck_reconciliation_evidence_not_empty",
        "operation_reconciliations",
        "length(trim(evidence)) > 0",
    )

    op.create_check_constraint(
        "ck_reconciliation_reconciled_by_not_empty",
        "operation_reconciliations",
        "length(trim(reconciled_by)) > 0",
    )

    op.create_index(
        "ix_reconciliations_operation_history",
        "operation_reconciliations",
        ["operation_id", "reconciled_at", "id"],
        unique=False,
    )


def downgrade() -> None:
    # Remove new reconciliation indexes and constraints.
    op.drop_index(
        "ix_reconciliations_operation_history",
        table_name="operation_reconciliations",
    )

    op.drop_constraint(
        "ck_reconciliation_reconciled_by_not_empty",
        "operation_reconciliations",
        type_="check",
    )

    op.drop_constraint(
        "ck_reconciliation_evidence_not_empty",
        "operation_reconciliations",
        type_="check",
    )

    op.drop_constraint(
        "ck_reconciliation_decision",
        "operation_reconciliations",
        type_="check",
    )

    op.drop_constraint(
        "fk_reconciliations_operation_id_operations",
        "operation_reconciliations",
        type_="foreignkey",
    )

    op.drop_constraint(
        "pk_operation_reconciliations",
        "operation_reconciliations",
        type_="primary",
    )

    # Recreate the former reconciliation columns.
    op.add_column(
        "operation_reconciliations",
        sa.Column(
            "reconciliation_id",
            sa.Integer(),
            sa.Identity(),
            nullable=False,
        ),
    )

    op.add_column(
        "operation_reconciliations",
        sa.Column(
            "idempotency_key",
            sa.String(length=255),
            nullable=True,
        ),
    )

    op.execute(
        """
        UPDATE operation_reconciliations AS r
        SET idempotency_key = o.idempotency_key
        FROM operations AS o
        WHERE r.operation_id = o.id
        """
    )

    op.alter_column(
        "operation_reconciliations",
        "idempotency_key",
        existing_type=sa.String(length=255),
        nullable=False,
    )

    # Restore the old operations primary key.
    op.drop_index(
        "ix_operations_recovery_queue",
        table_name="operations",
    )

    op.drop_index(
        "ix_operations_expired_leases",
        table_name="operations",
    )

    op.drop_constraint(
        "ck_operations_tool_name_not_empty",
        "operations",
        type_="check",
    )

    op.drop_constraint(
        "ck_operations_idempotency_key_not_empty",
        "operations",
        type_="check",
    )

    op.drop_constraint(
        "ck_operations_lease_consistency",
        "operations",
        type_="check",
    )

    op.drop_constraint(
        "ck_operations_attempt_count",
        "operations",
        type_="check",
    )

    op.drop_constraint(
        "ck_operations_status",
        "operations",
        type_="check",
    )

    op.drop_constraint(
        "pk_operations",
        "operations",
        type_="primary",
    )

    op.create_primary_key(
        "operations_pkey",
        "operations",
        ["idempotency_key"],
    )

    op.drop_constraint(
        "uq_operations_idempotency_key",
        "operations",
        type_="unique",
    )

    # Restore old operation column types and defaults.
    op.alter_column(
        "operations",
        "created_at",
        existing_type=sa.DateTime(timezone=True),
        server_default=None,
        existing_nullable=False,
    )

    op.alter_column(
        "operations",
        "updated_at",
        existing_type=sa.DateTime(timezone=True),
        server_default=None,
        existing_nullable=False,
    )

    op.alter_column(
        "operations",
        "lease_token",
        existing_type=postgresql.UUID(as_uuid=True),
        type_=sa.String(length=36),
        existing_nullable=True,
        postgresql_using="lease_token::text",
    )

    op.alter_column(
        "operations",
        "result",
        existing_type=postgresql.JSONB(),
        type_=sa.Text(),
        existing_nullable=True,
        postgresql_using="result::text",
    )

    op.alter_column(
        "operations",
        "status",
        existing_type=sa.String(length=32),
        type_=sa.String(length=50),
        existing_nullable=False,
    )

    op.drop_column("operations", "id")

    # Restore old reconciliation types and relationship.
    op.drop_column("operation_reconciliations", "operation_id")
    op.drop_column("operation_reconciliations", "id")

    op.alter_column(
        "operation_reconciliations",
        "reconciled_at",
        existing_type=sa.DateTime(timezone=True),
        server_default=None,
        existing_nullable=False,
    )

    op.alter_column(
        "operation_reconciliations",
        "reconciled_result",
        existing_type=postgresql.JSONB(),
        type_=sa.Text(),
        existing_nullable=True,
        postgresql_using="reconciled_result::text",
    )

    op.alter_column(
        "operation_reconciliations",
        "previous_result",
        existing_type=postgresql.JSONB(),
        type_=sa.Text(),
        existing_nullable=True,
        postgresql_using="previous_result::text",
    )

    op.alter_column(
        "operation_reconciliations",
        "reconciled_by",
        existing_type=sa.String(length=255),
        type_=sa.Text(),
        existing_nullable=False,
    )

    op.alter_column(
        "operation_reconciliations",
        "decision",
        existing_type=sa.String(length=32),
        type_=sa.Text(),
        existing_nullable=False,
    )

    op.create_primary_key(
        "operation_reconciliations_pkey",
        "operation_reconciliations",
        ["reconciliation_id"],
    )

    op.create_foreign_key(
        "operation_reconciliations_idempotency_key_fkey",
        "operation_reconciliations",
        "operations",
        ["idempotency_key"],
        ["idempotency_key"],
    )

    op.create_index(
        "ix_operation_reconciliations_idempotency_key",
        "operation_reconciliations",
        ["idempotency_key"],
        unique=False,
    )
