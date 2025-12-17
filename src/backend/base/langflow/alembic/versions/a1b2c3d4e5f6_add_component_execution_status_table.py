"""Add component execution status table

Revision ID: a1b2c3d4e5f6
Revises: 92b2bacff00d
Create Date: 2025-12-16 05:32:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

from langflow.utils import migration

# revision identifiers, used by Alembic.
revision: str = "a1b2c3d4e5f6"
down_revision: str | None = "92b2bacff00d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create component_execution_status table for tracking individual component execution status."""
    conn = op.get_bind()
    
    # Check if table already exists
    if migration.table_exists("component_execution_status", conn):
        # Table exists - check if we need to alter columns
        inspector = sa.inspect(conn)
        columns = {col['name']: col for col in inspector.get_columns("component_execution_status")}
        
        # Fix status column nullable (should be True, not False)
        if 'status' in columns and columns['status']['nullable'] is False:
            op.alter_column("component_execution_status", "status", nullable=True)
        
        return
    
    # Create the component_execution_status table
    op.create_table(
        "component_execution_status",
        sa.Column("id", sa.Uuid(), nullable=False, primary_key=True),
        sa.Column("execution_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("run_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("component_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("component_name", sa.String(255), nullable=True),
        sa.Column("component_type", sa.String(255), nullable=True),
        sa.Column("status", sa.String(20), nullable=True, server_default="PENDING"),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("error_message", sa.String(1000), nullable=True),
        sa.Column("output_data", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["execution_id"],
            ["workflow_execution.execution_id"],
            name="fk_component_execution_status_execution_id_workflow_execution",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_component_execution_status"),
    )
    
    # Create indexes
    op.create_index("ix_component_execution_status_execution_id", "component_execution_status", ["execution_id"])
    op.create_index("ix_component_execution_status_run_id", "component_execution_status", ["run_id"])
    op.create_index("ix_component_execution_status_component_id", "component_execution_status", ["component_id"])


def downgrade() -> None:
    """Drop component_execution_status table."""
    conn = op.get_bind()
    
    if migration.table_exists("component_execution_status", conn):
        # Drop indexes first
        op.drop_index("ix_component_execution_status_component_id", table_name="component_execution_status")
        op.drop_index("ix_component_execution_status_run_id", table_name="component_execution_status")
        op.drop_index("ix_component_execution_status_execution_id", table_name="component_execution_status")
        
        # Drop table
        op.drop_table("component_execution_status")
