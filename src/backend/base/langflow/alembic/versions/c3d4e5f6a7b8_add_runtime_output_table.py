"""Add runtime output table for storing NATS streamed component execution results

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2025-12-16 14:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

from langflow.utils import migration

# revision identifiers, used by Alembic.
revision: str = "c3d4e5f6a7b8"
down_revision: str | None = "b2c3d4e5f6a7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create runtime_output table for storing NATS streamed component execution results."""
    conn = op.get_bind()
    
    # Check if table already exists
    if migration.table_exists("runtime_output", conn):
        return
    
    # Create the runtime_output table
    op.create_table(
        "runtime_output",
        sa.Column("id", sa.Uuid(), nullable=False, primary_key=True),
        sa.Column("flow_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("run_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("component_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("component_name", sa.String(255), nullable=True),
        sa.Column("component_type", sa.String(255), nullable=True),
        sa.Column("message_id", sa.String(255), nullable=True),
        sa.Column("subject", sa.String(500), nullable=False),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("result_type", sa.String(255), nullable=True),
        sa.Column("execution_time", sa.Float(), nullable=True),
        sa.Column("success", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("raw_payload", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    
    # Create indexes for efficient querying
    op.create_index("ix_runtime_output_flow_id", "runtime_output", ["flow_id"])
    op.create_index("ix_runtime_output_run_id", "runtime_output", ["run_id"])
    op.create_index("ix_runtime_output_component_id", "runtime_output", ["component_id"])
    op.create_index("ix_runtime_output_message_id", "runtime_output", ["message_id"])
    op.create_index("ix_runtime_output_created_at", "runtime_output", ["created_at"])
    
    # Composite index for common queries (flow_id + run_id)
    op.create_index("ix_runtime_output_flow_run", "runtime_output", ["flow_id", "run_id"])


def downgrade() -> None:
    """Drop runtime_output table."""
    op.drop_index("ix_runtime_output_flow_run", table_name="runtime_output")
    op.drop_index("ix_runtime_output_created_at", table_name="runtime_output")
    op.drop_index("ix_runtime_output_message_id", table_name="runtime_output")
    op.drop_index("ix_runtime_output_component_id", table_name="runtime_output")
    op.drop_index("ix_runtime_output_run_id", table_name="runtime_output")
    op.drop_index("ix_runtime_output_flow_id", table_name="runtime_output")
    op.drop_table("runtime_output")
