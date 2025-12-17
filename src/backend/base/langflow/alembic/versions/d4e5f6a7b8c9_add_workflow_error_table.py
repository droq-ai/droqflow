"""Add workflow error table for storing execution errors for analysis.

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2025-12-17 06:10:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

from langflow.utils import migration

# revision identifiers, used by Alembic.
revision: str = "d4e5f6a7b8c9"
down_revision: str | None = "c3d4e5f6a7b8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create workflow_error table for storing execution errors."""
    conn = op.get_bind()

    # Check if table already exists
    if migration.table_exists("workflow_error", conn):
        return

    # Create the workflow_error table
    op.create_table(
        "workflow_error",
        sa.Column("id", sa.Uuid(), nullable=False, primary_key=True),
        sa.Column("flow_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("run_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("component_id", sa.String(255), nullable=True),
        sa.Column("component_name", sa.String(255), nullable=True),
        sa.Column("component_type", sa.String(255), nullable=True),
        sa.Column("stream_topic", sa.String(500), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=False),
        sa.Column("error_type", sa.String(255), nullable=True),
        sa.Column("error_details", JSONB(), nullable=True),
        sa.Column("execution_id", sa.String(255), nullable=True),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    # Create indexes for efficient querying
    op.create_index("ix_workflow_error_flow_id", "workflow_error", ["flow_id"])
    op.create_index("ix_workflow_error_run_id", "workflow_error", ["run_id"])
    op.create_index("ix_workflow_error_component_id", "workflow_error", ["component_id"])
    op.create_index("ix_workflow_error_created_at", "workflow_error", ["created_at"])

    # Create index on execution_id (if column exists and is not null)
    # Note: execution_id can be nullable, so we create the index anyway
    op.create_index("ix_workflow_error_execution", "workflow_error", ["execution_id"])

    # Composite index for common queries (flow_id + run_id)
    op.create_index("ix_workflow_error_flow_run", "workflow_error", ["flow_id", "run_id"])


def downgrade() -> None:
    """Drop workflow_error table."""
    op.drop_index("ix_workflow_error_flow_run", table_name="workflow_error")
    op.drop_index("ix_workflow_error_created_at", table_name="workflow_error")
    op.drop_index("ix_workflow_error_execution", table_name="workflow_error")
    op.drop_index("ix_workflow_error_component_id", table_name="workflow_error")
    op.drop_index("ix_workflow_error_run_id", table_name="workflow_error")
    op.drop_index("ix_workflow_error_flow_id", table_name="workflow_error")
    op.drop_table("workflow_error")
