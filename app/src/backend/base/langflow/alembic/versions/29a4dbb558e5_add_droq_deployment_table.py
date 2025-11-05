"""Add Droq deployment table

Revision ID: 29a4dbb558e5
Revises: fd531f8868b1
Create Date: 2025-11-03 07:30:00.000000

"""
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
import sqlmodel
from alembic import op

from langflow.utils import migration

# revision identifiers, used by Alembic.
revision: str = "29a4dbb558e5"
down_revision: str | None = "182e5471b900"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    conn = op.get_bind()
    inspector = sa.inspect(conn)  # type: ignore
    
    # Create enum type in database FIRST if it doesn't exist (PostgreSQL)
    # Use op.execute() (Alembic's recommended way) to ensure it runs in the migration transaction
    # This MUST execute before SQLAlchemy processes any Enum objects
    if "postgresql" in conn.dialect.name:
        op.execute(sa.text(
            "DO $$ BEGIN "
            "CREATE TYPE deployment_status_enum AS ENUM ('CREATED', 'BUILDING', 'DEPLOYING', 'RUNNING', 'STOPPED', 'ERROR'); "
            "EXCEPTION WHEN duplicate_object THEN null; "
            "END $$;"
        ))
    
    # Use PostgreSQL's native ENUM type directly - it won't try to create it
    # postgresql.ENUM with create_type=False respects the flag properly
    deployment_status_enum = postgresql.ENUM(
        "CREATED",
        "BUILDING",
        "DEPLOYING",
        "RUNNING",
        "STOPPED",
        "ERROR",
        name="deployment_status_enum",
        create_type=False,  # Type already exists, don't create
    )
    
    # Check if table already exists with wrong schema - drop and recreate
    should_create = True
    if migration.table_exists("droq_deployment", conn):
        columns = inspector.get_columns("droq_deployment")
        status_col = next((col for col in columns if col["name"] == "status"), None)
        
        # If status column is VARCHAR (wrong type), drop table and recreate
        if status_col:
            type_name = str(status_col["type"])
            if "VARCHAR" in type_name.upper() or ("CHAR" in type_name.upper() and "ENUM" not in type_name.upper()):
                # Drop existing table with wrong schema
                op.drop_table("droq_deployment")
                # Will create it below with correct schema
            else:
                # Table exists and is correct - skip creation
                should_create = False
    
    # Create table if needed (either doesn't exist or was just dropped)
    if should_create:
        op.create_table(
            "droq_deployment",
            sa.Column("workflow_id", sa.Uuid(), nullable=False),
            sa.Column("workflow_name", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column("namespace", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
            sa.Column(
                "status",
                deployment_status_enum if "postgresql" in conn.dialect.name else sa.String(9),
                nullable=False,
            ),
            sa.Column("deployment_metadata", sa.JSON(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("user_id", sa.Uuid(), nullable=True),
            sa.ForeignKeyConstraint(["user_id"], ["user.id"], name="fk_droq_deployment_user_id_user"),
            sa.ForeignKeyConstraint(["workflow_id"], ["flow.id"], name="fk_droq_deployment_workflow_id_flow"),
            sa.PrimaryKeyConstraint("id", name="pk_droq_deployment"),
        )
        
        # Create indexes
        op.create_index("ix_droq_deployment_namespace", "droq_deployment", ["namespace"])
        op.create_index("ix_droq_deployment_user_id", "droq_deployment", ["user_id"])
        op.create_index("ix_droq_deployment_workflow_id", "droq_deployment", ["workflow_id"])
        op.create_index("ix_droq_deployment_workflow_name", "droq_deployment", ["workflow_name"])


def downgrade() -> None:
    conn = op.get_bind()
    
    # Drop indexes first
    if migration.table_exists("droq_deployment", conn):
        op.drop_index("ix_droq_deployment_workflow_name", table_name="droq_deployment")
        op.drop_index("ix_droq_deployment_workflow_id", table_name="droq_deployment")
        op.drop_index("ix_droq_deployment_user_id", table_name="droq_deployment")
        op.drop_index("ix_droq_deployment_namespace", table_name="droq_deployment")
    
    # Drop table
    if migration.table_exists("droq_deployment", conn):
        op.drop_table("droq_deployment")
    
    # Drop enum type for PostgreSQL
    if "postgresql" in conn.dialect.name:
        conn.execute(sa.text("DROP TYPE IF EXISTS deployment_status_enum"))

