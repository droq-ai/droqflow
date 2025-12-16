"""Fix component execution status status column nullable

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2025-12-16 05:37:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from langflow.utils import migration

# revision identifiers, used by Alembic.
revision: str = "b2c3d4e5f6a7"
down_revision: str | None = "a1b2c3d4e5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Fix status column nullable constraint in component_execution_status table."""
    conn = op.get_bind()
    
    # Check if table exists
    if not migration.table_exists("component_execution_status", conn):
        return
    
    # Inspect the table to check current column definition
    inspector = sa.inspect(conn)
    columns = {col['name']: col for col in inspector.get_columns("component_execution_status")}
    
    # Fix status column nullable (should be True, not False)
    if 'status' in columns and columns['status']['nullable'] is False:
        op.alter_column("component_execution_status", "status", nullable=True)


def downgrade() -> None:
    """Revert status column nullable constraint."""
    conn = op.get_bind()
    
    if not migration.table_exists("component_execution_status", conn):
        return
    
    # Revert to nullable=False (though this shouldn't be necessary)
    inspector = sa.inspect(conn)
    columns = {col['name']: col for col in inspector.get_columns("component_execution_status")}
    
    if 'status' in columns and columns['status']['nullable'] is True:
        op.alter_column("component_execution_status", "status", nullable=False)
