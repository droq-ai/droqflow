"""Add workflow execution table

Revision ID: 92b2bacff00d
Revises: 13fe4831bb02
Create Date: 2025-01-15 12:00:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

from langflow.utils import migration

# revision identifiers, used by Alembic.
revision: str = "92b2bacff00d"
down_revision: str | None = "13fe4831bb02"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create workflow_execution table for tracking background workflow job executions."""
    conn = op.get_bind()
    
    # Check if table already exists
    if migration.table_exists("workflow_execution", conn):
        # Table exists - check if we need to alter columns
        inspector = sa.inspect(conn)
        columns = {col['name']: col for col in inspector.get_columns("workflow_execution")}
        
        # Fix status column nullable
        if 'status' in columns and columns['status']['nullable'] is False:
            op.alter_column("workflow_execution", "status", nullable=True)
        
        # Fix started_at and completed_at column types (remove timezone)
        if 'started_at' in columns:
            col_type = str(columns['started_at']['type'])
            if 'timezone=True' in col_type or 'TIMESTAMP' in col_type.upper():
                op.alter_column("workflow_execution", "started_at", type_=sa.DateTime(), existing_nullable=True)
        
        if 'completed_at' in columns:
            col_type = str(columns['completed_at']['type'])
            if 'timezone=True' in col_type or 'TIMESTAMP' in col_type.upper():
                op.alter_column("workflow_execution", "completed_at", type_=sa.DateTime(), existing_nullable=True)
        
        return
    
    # Create the workflow_execution table
    op.create_table(
        "workflow_execution",
        sa.Column("execution_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False, primary_key=True),
        sa.Column("task_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("run_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("flow_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(20), nullable=True, server_default="PENDING"),
        sa.Column("input_data", sa.JSON(), nullable=True),
        sa.Column("output_data", sa.JSON(), nullable=True),
        sa.Column("error_message", sa.String(1000), nullable=True),
        sa.Column("progress", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(
            ["flow_id"],
            ["flow.id"],
            name="fk_workflow_execution_flow_id_flow",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["user.id"],
            name="fk_workflow_execution_user_id_user",
        ),
        sa.PrimaryKeyConstraint("execution_id", name="pk_workflow_execution"),
    )
    
    # Create indexes
    op.create_index("ix_workflow_execution_task_id", "workflow_execution", ["task_id"])
    op.create_index("ix_workflow_execution_run_id", "workflow_execution", ["run_id"])
    op.create_index("ix_workflow_execution_flow_id", "workflow_execution", ["flow_id"])
    op.create_index("ix_workflow_execution_user_id", "workflow_execution", ["user_id"])


def downgrade() -> None:
    """Drop workflow_execution table."""
    conn = op.get_bind()
    
    if migration.table_exists("workflow_execution", conn):
        # Drop indexes first
        op.drop_index("ix_workflow_execution_user_id", table_name="workflow_execution")
        op.drop_index("ix_workflow_execution_flow_id", table_name="workflow_execution")
        op.drop_index("ix_workflow_execution_run_id", table_name="workflow_execution")
        op.drop_index("ix_workflow_execution_task_id", table_name="workflow_execution")
        
        # Drop table
        op.drop_table("workflow_execution")

