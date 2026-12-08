"""Add user authentication, roles, settings, and tenant isolation.

Revision ID: 9b72d1a4c601
Revises: 5fde8a731da5
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
revision = "9b72d1a4c601"
down_revision = "5fde8a731da5"
branch_labels = None
depends_on = None

TENANT_TABLES = ["notes","conversations","conversation_messages","agent_turns","approval_requests","agent_events","operations","operation_reconciliations"]

def upgrade():
    # Do not silently assign legacy records to an arbitrary account.
    conn=op.get_bind()
    for table in TENANT_TABLES:
        count=conn.execute(sa.text(f'SELECT count(*) FROM "{table}"')).scalar_one()
        if count:
            raise RuntimeError(f"Table {table} contains {count} existing rows. Back up and reset the development database before applying this tenant migration; ownership cannot be inferred safely.")

    op.create_table("users",
        sa.Column("id", postgresql.UUID(as_uuid=True), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("full_name", sa.String(120), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", sa.String(20), server_default="user", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("role IN ('user','admin')", name="ck_users_role"),
        sa.PrimaryKeyConstraint("id"), sa.UniqueConstraint("email"))
    op.create_index("ix_users_email","users",["email"],unique=True)
    op.create_table("auth_sessions",
        sa.Column("id",postgresql.UUID(as_uuid=True),server_default=sa.text("gen_random_uuid()"),nullable=False),
        sa.Column("user_id",postgresql.UUID(as_uuid=True),nullable=False),sa.Column("refresh_token_hash",sa.String(64),nullable=False),
        sa.Column("expires_at",sa.DateTime(timezone=True),nullable=False),sa.Column("revoked_at",sa.DateTime(timezone=True)),sa.Column("created_at",sa.DateTime(timezone=True),server_default=sa.func.now(),nullable=False),
        sa.ForeignKeyConstraint(["user_id"],["users.id"],ondelete="CASCADE"),sa.PrimaryKeyConstraint("id"),sa.UniqueConstraint("refresh_token_hash"))
    op.create_index("ix_auth_sessions_user_id","auth_sessions",["user_id"])
    op.create_table("password_reset_tokens",
        sa.Column("id",postgresql.UUID(as_uuid=True),server_default=sa.text("gen_random_uuid()"),nullable=False),sa.Column("user_id",postgresql.UUID(as_uuid=True),nullable=False),
        sa.Column("token_hash",sa.String(64),nullable=False),sa.Column("expires_at",sa.DateTime(timezone=True),nullable=False),sa.Column("used_at",sa.DateTime(timezone=True)),sa.Column("created_at",sa.DateTime(timezone=True),server_default=sa.func.now(),nullable=False),
        sa.ForeignKeyConstraint(["user_id"],["users.id"],ondelete="CASCADE"),sa.PrimaryKeyConstraint("id"),sa.UniqueConstraint("token_hash"))
    op.create_index("ix_password_reset_tokens_user_id","password_reset_tokens",["user_id"])
    op.create_table("user_settings",
        sa.Column("id",postgresql.UUID(as_uuid=True),server_default=sa.text("gen_random_uuid()"),nullable=False),sa.Column("user_id",postgresql.UUID(as_uuid=True),nullable=False),
        sa.Column("provider",sa.String(64),server_default="openai",nullable=False),sa.Column("model",sa.String(160),server_default="openai/gpt-4o-mini",nullable=False),
        sa.Column("temperature",sa.Float(),server_default="0.2",nullable=False),sa.Column("max_tokens",sa.Integer(),server_default="4096",nullable=False),sa.Column("updated_at",sa.DateTime(timezone=True),server_default=sa.func.now(),nullable=False),
        sa.ForeignKeyConstraint(["user_id"],["users.id"],ondelete="CASCADE"),sa.PrimaryKeyConstraint("id"),sa.UniqueConstraint("user_id",name="uq_user_settings_user_id"))
    op.create_index("ix_user_settings_user_id","user_settings",["user_id"])
    op.create_table("user_provider_credentials",
        sa.Column("id",postgresql.UUID(as_uuid=True),server_default=sa.text("gen_random_uuid()"),nullable=False),sa.Column("user_id",postgresql.UUID(as_uuid=True),nullable=False),
        sa.Column("provider",sa.String(64),nullable=False),sa.Column("encrypted_api_key",sa.String(4096),nullable=False),sa.Column("updated_at",sa.DateTime(timezone=True),server_default=sa.func.now(),nullable=False),
        sa.ForeignKeyConstraint(["user_id"],["users.id"],ondelete="CASCADE"),sa.PrimaryKeyConstraint("id"),sa.UniqueConstraint("user_id","provider",name="uq_user_provider_credentials_user_provider"))
    op.create_index("ix_user_provider_credentials_user_id","user_provider_credentials",["user_id"])

    for table in TENANT_TABLES:
        op.add_column(table,sa.Column("user_id",postgresql.UUID(as_uuid=True),nullable=False))
        op.create_foreign_key(f"fk_{table}_user_id_users",table,"users",["user_id"],["id"],ondelete="CASCADE")
        op.create_index(f"ix_{table}_user_id",table,["user_id"])

    # Account deletion must cascade through operation reconciliation history.
    op.drop_constraint("fk_reconciliations_operation_id_operations", "operation_reconciliations", type_="foreignkey")
    op.create_foreign_key("fk_reconciliations_operation_id_operations", "operation_reconciliations", "operations", ["operation_id"], ["id"], ondelete="CASCADE")

    # Idempotency keys are unique per account, not globally across all tenants.
    op.drop_constraint("uq_operations_idempotency_key", "operations", type_="unique")
    op.create_unique_constraint("uq_operations_user_id_idempotency_key", "operations", ["user_id", "idempotency_key"])
    op.drop_constraint("uq_approval_requests_idempotency_key", "approval_requests", type_="unique")
    op.create_unique_constraint("uq_approval_requests_user_id_idempotency_key", "approval_requests", ["user_id", "idempotency_key"])

    # Enforce user ownership at the database boundary. The application role must not be superuser/BYPASSRLS.
    for table in TENANT_TABLES + ["user_settings","user_provider_credentials"]:
        op.execute(sa.text(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY'))
        op.execute(sa.text(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY'))
        op.execute(sa.text(f"CREATE POLICY tenant_isolation_{table} ON {table} USING (user_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid) WITH CHECK (user_id = NULLIF(current_setting('app.current_user_id', true), '')::uuid)"))

def downgrade():
    for table in TENANT_TABLES + ["user_settings","user_provider_credentials"]:
        op.execute(sa.text(f'DROP POLICY IF EXISTS tenant_isolation_{table} ON "{table}"'))
        op.execute(sa.text(f'ALTER TABLE "{table}" NO FORCE ROW LEVEL SECURITY'))
        op.execute(sa.text(f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY'))
    op.drop_constraint("fk_reconciliations_operation_id_operations", "operation_reconciliations", type_="foreignkey")
    op.create_foreign_key("fk_reconciliations_operation_id_operations", "operation_reconciliations", "operations", ["operation_id"], ["id"], ondelete="RESTRICT")
    op.drop_constraint("uq_approval_requests_user_id_idempotency_key", "approval_requests", type_="unique")
    op.create_unique_constraint("uq_approval_requests_idempotency_key", "approval_requests", ["idempotency_key"])
    op.drop_constraint("uq_operations_user_id_idempotency_key", "operations", type_="unique")
    op.create_unique_constraint("uq_operations_idempotency_key", "operations", ["idempotency_key"])
    for table in reversed(TENANT_TABLES):
        op.drop_index(f"ix_{table}_user_id",table_name=table)
        op.drop_constraint(f"fk_{table}_user_id_users",table,type_="foreignkey")
        op.drop_column(table,"user_id")
    op.drop_index("ix_user_provider_credentials_user_id",table_name="user_provider_credentials")
    op.drop_table("user_provider_credentials")
    op.drop_index("ix_user_settings_user_id",table_name="user_settings"); op.drop_table("user_settings")
    op.drop_index("ix_password_reset_tokens_user_id",table_name="password_reset_tokens"); op.drop_table("password_reset_tokens")
    op.drop_index("ix_auth_sessions_user_id",table_name="auth_sessions"); op.drop_table("auth_sessions")
    op.drop_index("ix_users_email",table_name="users"); op.drop_table("users")
